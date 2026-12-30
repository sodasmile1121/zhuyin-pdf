"""Zhuyin PDF service: a single FastAPI app serving the page, upload/convert and download.

POST /api/convert?pages=1-5,8   body = the PDF bytes (Content-Type: application/pdf)
GET  /api/download/{id}          download the result (valid for 24 hours)
GET  /healthz                    health check
"""
import asyncio
import collections
import contextlib
import hashlib
import json
import os
import re
import secrets
import threading
import shutil
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import html as html_lib

import fitz
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.datastructures import MutableHeaders

from app.config import Settings
from app.limits import FirestoreLimiter, FirestoreMonthlyBudget, InMemoryLimiter, InMemoryMonthlyBudget, RateLimited
from app.log import log_event
from app.runner import REFUND_CODES, ConvertError, run_conversion
from app.storage import GcsStorage, LocalStorage
from zhuyin.layout import LayoutOptions
from zhuyin.pipeline import MODES

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"
PAGES_DIR = Path(__file__).resolve().parent / "pages"


class NoCacheStaticFiles(StaticFiles):
    """Make browsers revalidate static files every time, so an old cached CSS/JS never pairs with new HTML (which breaks the page)."""

    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = "no-cache"
        return response


def _static_version() -> str:
    """Latest modification time of the static files; appended to URLs (?v=) so any change forces a re-download."""
    return str(int(max(p.stat().st_mtime for p in STATIC_DIR.rglob("*") if p.is_file())))
MAX_PAGES_PARAM_LEN = 200
FEEDBACK_MAX_BODY = 20000                         # 5000 CJK characters are up to 15000 bytes in UTF-8
FEEDBACK_KINDS = {"zhuyin", "problem", "feature", "other", "copyright", "contact"}
LONG_KINDS = {"copyright", "contact"}            # sent from the contact page; may be longer
LONG_MSG_MIN, LONG_MSG_MAX, LINK_MAX = 10, 5000, 300
_EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,200}\.[^@\s]{2,30}$")
FEEDBACK_WORD_MAX, FEEDBACK_READING_MAX = 300, 100      # the word field now holds a whole sentence with the wrong character marked
_UUID = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
_REQ_ID = re.compile(r"^[A-Za-z0-9_-]{0,20}$")
FEEDBACK_MSG_MIN, FEEDBACK_MSG_MAX, FEEDBACK_CONTACT_MAX = 5, 2000, 200
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
THUMB_DPI = 90
PREVIEW_DPI = 150     # sharp enough to read the zhuyin when the user enlarges the preview (2026-12-28)
PREVIEW_PAGE_TTL = 600                           # a page sent for preview is kept in memory this long (seconds), so new numbers need no new upload
PREVIEW_PAGE_CACHE_BYTES = 200 * 1024 * 1024     # at most this much in all; the oldest pages go first (author's decision 2026-12-25)


CSP = ("default-src 'self'; script-src 'self' https://cloud.umami.is; connect-src 'self' https://cloud.umami.is "
       "https://gateway.umami.is; img-src 'self' data: blob:; style-src 'self'; frame-ancestors 'none'")


class SecurityHeaders:
    """Adds the security headers to every answer. A plain ASGI middleware, not @app.middleware("http"): that kind hides the
    client's disconnect from the endpoint, and a preview nobody waits for any more must be stopped."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers.setdefault("X-Content-Type-Options", "nosniff")
                headers.setdefault("Referrer-Policy", "no-referrer")
                headers.setdefault("Content-Security-Policy", CSP)
            await send(message)

        await self.app(scope, receive, send_with_headers)


class PageCache:
    """Pages sent for preview, kept in this instance's memory only (never on disk or in storage) for a few minutes, found
    by the SHA-256 of their bytes, so trying other numbers on the same page doesn't upload it again."""

    def __init__(self, ttl: float = PREVIEW_PAGE_TTL, max_bytes: int = PREVIEW_PAGE_CACHE_BYTES):
        self.ttl, self.max_bytes = ttl, max_bytes
        self.items: "collections.OrderedDict[str, tuple]" = collections.OrderedDict()
        self.size = 0

    def _drop_old(self) -> None:
        now = time.monotonic()
        while self.items:
            key, (data, until) = next(iter(self.items.items()))
            if until > now and self.size <= self.max_bytes:
                break
            self.items.pop(key)
            self.size -= len(data)

    def put(self, data: bytes) -> str:
        key = hashlib.sha256(data).hexdigest()
        old = self.items.pop(key, None)
        if old:
            self.size -= len(old[0])
        self.items[key] = (data, time.monotonic() + self.ttl)
        self.size += len(data)
        self._drop_old()
        return key

    def get(self, key: str) -> Optional[bytes]:
        self._drop_old()
        hit = self.items.get(key)
        if not hit:
            return None
        self.items.move_to_end(key)
        self.items[key] = (hit[0], time.monotonic() + self.ttl)
        return hit[0]
class OcrCache:
    """What the recognition service read on a scanned page, found by the SHA-256 of the page picture sent, kept in this
    instance's memory for a few minutes (never on disk or in storage), so changing the numbers in the preview, or converting
    after previewing, doesn't send the same page again (author's decision 2026-12-26)."""

    def __init__(self, ttl: float = 600, max_items: int = 400):
        self.ttl, self.max_items = ttl, max_items
        self.items = collections.OrderedDict()
        self.lock = threading.Lock()

    def get(self, key: str):
        with self.lock:
            now = time.monotonic()
            for k in [k for k, (_, exp) in self.items.items() if exp < now]:
                del self.items[k]
            hit = self.items.get(key)
            return hit[0] if hit else None

    def put(self, key: str, data) -> None:
        with self.lock:
            self.items[key] = (data, time.monotonic() + self.ttl)
            self.items.move_to_end(key)
            while len(self.items) > self.max_items:
                self.items.popitem(last=False)


PREVIEW_PER_HOUR = 200                           # a wide safety cap per IP and instance, only to stop scripts hammering the preview (previews don't use the daily conversion quota)


def _parse_options(font_pt, line_height, char_gap, backing=None) -> Optional[LayoutOptions]:
    """Layout numbers (and the keep-page backing switch, "0" or "1") from the query string; None when none was given (defaults).
    Raises ValueError with a user-facing message."""
    if font_pt is None and line_height is None and char_gap is None and backing is None:
        return None
    if backing not in (None, "", "0", "1"):
        raise ValueError("白底的設定看不懂")
    try:
        opts = LayoutOptions(body_pt=float(font_pt) if font_pt not in (None, "") else None,
                             line_height=float(line_height) if line_height not in (None, "") else None,
                             char_gap=float(char_gap) if char_gap not in (None, "") else 0.0,
                             backing=backing != "0")
    except (TypeError, ValueError):
        raise ValueError("字體大小、行距和字間要填數字")
    opts.validate()
    return opts
PURGE_INTERVAL_SEC = 3600


def _error(code: str, message: str, status: int, details: Optional[dict] = None, request_id: Optional[str] = None) -> JSONResponse:
    err = {"code": code, "message": message, "details": details or {}}
    if request_id:
        err["request_id"] = request_id            # Users attach it when reporting a problem, so we can find that conversion in the logs
    return JSONResponse({"error": err}, status_code=status,
                        headers={"Cache-Control": "no-store"})


def _client_ip(request: Request, trust_proxy: bool) -> str:
    # On Cloud Run we must take the segment added by the proxy; which one needs checking on staging (phase 4), so the header is untrusted by default
    if trust_proxy:
        xff = request.headers.get("x-forwarded-for", "")
        if xff:
            return xff.split(",")[-1].strip()
    return request.client.host if request.client else "unknown"


def create_app(settings: Optional[Settings] = None) -> FastAPI:
    cfg = settings or Settings()
    cfg.check_production()
    if cfg.storage_backend == "gcs":
        storage = GcsStorage(cfg.gcs_bucket, cfg.result_ttl_hours)
    else:
        storage = LocalStorage(cfg.storage_dir, cfg.result_ttl_hours)

    def make_limiter(per_ip: int, global_limit: int, scope: str):
        if cfg.limiter_backend == "firestore":
            return FirestoreLimiter(per_ip, global_limit, cfg.ip_secret, scope)
        return InMemoryLimiter(per_ip, global_limit, cfg.ip_secret)

    limiter = make_limiter(cfg.daily_limit_per_ip, cfg.daily_limit_global, "convert")
    # Scanned pages: recognised by Cloud Vision within a site-wide number of pages a month
    ocr = {"project": cfg.gcp_project, "token_cmd": cfg.ocr_token_cmd} if cfg.ocr_backend == "vision" else None
    ocr_budget = None
    if ocr is not None:
        ocr_budget = (FirestoreMonthlyBudget(cfg.ocr_monthly_pages, "ocr") if cfg.limiter_backend == "firestore"
                      else InMemoryMonthlyBudget(cfg.ocr_monthly_pages))
    ocr_cache = OcrCache()
    slots = asyncio.Semaphore(cfg.concurrency)
    feedback_limiter = make_limiter(cfg.feedback_daily_limit_per_ip, cfg.feedback_daily_limit_global, "feedback")
    feedback_lock = threading.Lock()

    @contextlib.asynccontextmanager
    async def lifespan(_app):
        async def purge_loop():                      # purge expired results and thumbnails every hour
            while True:
                await asyncio.to_thread(storage.purge)
                await asyncio.sleep(PURGE_INTERVAL_SEC)
        task = asyncio.create_task(purge_loop())
        yield
        task.cancel()

    umami_tag = ""
    if _UUID.match(cfg.umami_website_id):         # validated, so it is safe to place inside HTML
        umami_tag = (f'  <script defer src="https://cloud.umami.is/script.js" data-website-id="{cfg.umami_website_id}" '
                     'data-do-not-track="true"></script>')

    app = FastAPI(title="注音 PDF", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)

    app.add_middleware(SecurityHeaders)

    @app.get("/healthz")
    async def healthz():
        return {"status": "ok"}

    @app.get("/")
    async def index():
        html = (STATIC_DIR / "index.html").read_text(encoding="utf-8").replace("__V__", _static_version()).replace("__SOURCE__", cfg.source_url).replace("__UMAMI__", umami_tag)
        return HTMLResponse(html, headers={"Cache-Control": "no-cache"})

    @app.post("/api/convert")
    async def convert(request: Request, pages: Optional[str] = None, font_pt: Optional[str] = None,
                      line_height: Optional[str] = None, char_gap: Optional[str] = None, mode: Optional[str] = None,
                      backing: Optional[str] = None, progress: Optional[str] = None):
        """progress=1: once the file has passed the checks, the answer is a stream of JSON lines ({"progress": {...}} while the
        pages are worked on, then {"status": ..., "body": ...} with what the plain answer would have been). Anything refused
        before that (size, not a PDF, a bad page selection, the daily limit ...) is answered the plain way, with its status."""
        started = time.monotonic()
        trace = (request.headers.get("x-cloud-trace-context") or "").split("/")[0] or None
        request_id = secrets.token_hex(4)                       # 8 random characters, unrelated to the file contents or the user
        fields = {"event": "conversion", "trace": trace, "request_id": request_id}

        def fail(code, message, status, details=None, severity="WARNING"):
            fields.update(result="failure", error_code=code, duration_ms=int((time.monotonic() - started) * 1000))
            log_event("ERROR" if code in ("server_error", "timeout") else severity, **fields)
            return _error(code, message, status, details, request_id)

        if pages is not None and len(pages) > MAX_PAGES_PARAM_LEN:
            return fail("page_selection_invalid", "頁碼的格式看不懂，內容太長了", 422)
        try:
            layout_opts = _parse_options(font_pt, line_height, char_gap, backing)
        except ValueError as e:
            return fail("invalid_options", str(e), 422)
        mode = mode or "keep"
        if mode not in MODES:
            return fail("invalid_options", "版面只能選「原頁大字」、「字旁注音」、「圖上文下」或「純文字」", 422)
        fields["mode"] = mode
        declared = request.headers.get("content-length")
        if declared and declared.isdigit() and int(declared) > cfg.max_file_bytes:
            return fail("file_too_large", f"檔案超過 {cfg.max_file_mb} MB，請勾選「只轉換部分頁面」或先壓縮 PDF", 413)

        tmp = tempfile.mkdtemp(prefix="zhuyin_")
        streaming = False                                       # once streaming, the stream cleans up after itself
        try:
            in_path, out_path = os.path.join(tmp, "in.pdf"), os.path.join(tmp, "out.pdf")
            size, head = 0, b""
            with open(in_path, "wb") as f:
                async for chunk in request.stream():          # check the size while reading; don't trust Content-Length
                    size += len(chunk)
                    if size > cfg.max_file_bytes:
                        return fail("file_too_large", f"檔案超過 {cfg.max_file_mb} MB，請勾選「只轉換部分頁面」或先壓縮 PDF", 413)
                    if len(head) < 1024:
                        head += chunk[:1024 - len(head)]
                    f.write(chunk)
            fields["input_bytes"] = size
            if b"%PDF-" not in head:
                return fail("not_pdf", "這不是 PDF 檔案，請選擇 .pdf 檔", 400)

            try:
                await asyncio.wait_for(slots.acquire(), timeout=cfg.busy_wait_sec)
            except asyncio.TimeoutError:
                return fail("busy", "目前使用的人比較多，請過一分鐘再試一次", 503)
            ip = _client_ip(request, cfg.trust_proxy_header)
            loop = asyncio.get_running_loop()
            events: asyncio.Queue = asyncio.Queue()

            def on_validated(info: dict) -> None:
                fields.update(total_pages=info["total_pages"], pages_selected=info["selected"])
                limiter.consume(ip)                             # spend quota only after validation passes
                loop.call_soon_threadsafe(events.put_nowait, ("validated",))

            def on_progress(stage: str, done: int, total: int) -> None:
                loop.call_soon_threadsafe(events.put_nowait, ("progress", stage, done, total))

            try:
                task = asyncio.ensure_future(asyncio.to_thread(
                    run_conversion, in_path, out_path, pages, timeout=cfg.convert_timeout_sec,
                    validate_timeout=cfg.validate_timeout_sec, start_method=cfg.mp_start, on_validated=on_validated,
                    options=layout_opts, mode=mode, on_progress=on_progress if progress == "1" else None,
                    ocr=ocr, ocr_budget=ocr_budget, ocr_cache=ocr_cache))
            except BaseException:
                slots.release()
                raise
            task.add_done_callback(lambda _t: slots.release())  # the slot is freed when the work ends, even if the page went away

            async def finish():
                """The answer once the work has ended: the result, or the error it ended with."""
                try:
                    result = await task
                except RateLimited as e:
                    resets = e.resets_at.isoformat()
                    msg = ("今天的免費次數用完了，請明天再來" if e.scope == "ip"
                           else "今天的服務量已經到上限，請明天再來")
                    return fail("rate_limited", msg, 429, {"resets_at": resets, "scope": e.scope})
                except ConvertError as e:
                    if e.code in REFUND_CODES:                  # not a real conversion: don't charge the daily quota
                        try:
                            await asyncio.to_thread(limiter.refund, ip)
                        except Exception:
                            pass                                # a failed refund must not hide the real error
                    return fail(e.code, e.message, e.status, e.details)
                except Exception:
                    return fail("server_error", "轉換時發生了預期之外的錯誤，請稍後再試", 500)
                try:
                    with open(out_path, "rb") as f:
                        data = f.read()
                    thumb = None
                    try:                                   # thumbnail of the first output page (rendered by the backend; the web page never re-lays-out zhuyin)
                        with fitz.open(out_path) as out_doc:
                            thumb = out_doc[0].get_pixmap(dpi=THUMB_DPI, alpha=False).tobytes("jpeg", jpg_quality=80)
                    except Exception:
                        thumb = None                       # a failed thumbnail doesn't affect the conversion result
                    rid = await asyncio.to_thread(storage.save, data, thumb)
                    expires_at = await asyncio.to_thread(storage.expires_at, rid)
                except Exception:
                    return fail("server_error", "轉換時發生了預期之外的錯誤，請稍後再試", 500)
                notes = result["notes"]
                fields.update(result="success", output_pages=result["output_pages"], output_bytes=len(data),
                              tables=notes["tables_kept_as_image"], kept_as_image=notes["regions_kept_as_image"],
                              scanned_pages=len(notes.get("scanned_pages", [])),
                              duration_ms=int((time.monotonic() - started) * 1000))
                log_event("INFO", **fields)
                return JSONResponse({
                    "request_id": request_id,
                    "id": rid,
                    "download_url": f"/api/download/{rid}",
                    "thumbnail_url": f"/api/thumbnail/{rid}" if thumb else None,
                    "expires_at": datetime.fromtimestamp(expires_at, timezone.utc).isoformat(),
                    "total_pages": result["total_pages"],
                    "source_pages": result["source_pages"],
                    "output_pages": result["output_pages"],
                    "notes": notes,
                }, headers={"Cache-Control": "no-store"})

            async def next_event():
                """The next event, or None once the work has ended and nothing is waiting."""
                while True:
                    if not events.empty():
                        return events.get_nowait()
                    if task.done():
                        return None
                    getter = asyncio.ensure_future(events.get())
                    await asyncio.wait({task, getter}, return_when=asyncio.FIRST_COMPLETED)
                    if getter.done():
                        return getter.result()
                    getter.cancel()

            if progress != "1":
                return await finish()
            # wait until the file has passed the checks (or the work ended early): anything refused so far keeps its plain answer
            while True:
                ev = await next_event()
                if ev is None:
                    return await finish()
                if ev[0] == "validated":
                    break

            async def stream():
                done_ok = False
                try:
                    yield json.dumps({"progress": {"stage": "start", "done": 0, "total": fields.get("pages_selected", 0)}}) + "\n"
                    while True:
                        ev = await next_event()
                        if ev is None:
                            break
                        if ev[0] == "progress":
                            yield json.dumps({"progress": {"stage": ev[1], "done": ev[2], "total": ev[3]}}) + "\n"
                    resp = await finish()
                    done_ok = True
                    yield json.dumps({"status": resp.status_code, "body": json.loads(resp.body)}, ensure_ascii=False) + "\n"
                finally:
                    if done_ok or task.done():
                        shutil.rmtree(tmp, ignore_errors=True)
                    else:                                   # the page went away mid-way: clean up when the work ends
                        task.add_done_callback(lambda _t: shutil.rmtree(tmp, ignore_errors=True))

            streaming = True
            return StreamingResponse(stream(), media_type="application/x-ndjson",
                                     headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})
        except Exception:
            return fail("server_error", "轉換時發生了預期之外的錯誤，請稍後再試", 500)
        finally:
            if not streaming:
                shutil.rmtree(tmp, ignore_errors=True)

    preview_hits: dict = {}
    page_cache = PageCache()

    @app.post("/api/preview")
    async def preview(request: Request, pages: Optional[str] = "1", font_pt: Optional[str] = None,
                      line_height: Optional[str] = None, char_gap: Optional[str] = None, mode: Optional[str] = None,
                      backing: Optional[str] = None, out: Optional[str] = "1", page: Optional[str] = None):
        """Render output page `out` (1-based, clamped to the last) of the (already sliced, usually one-page) PDF as a JPEG so the user can see
        the layout numbers at work; a source page that needs several output pages can be looked at page by page.
        The page sent is kept in memory for a few minutes (PageCache) and its id comes back in X-Page-Id: asking again with
        ?page=<id> and no body uses it without a new upload (409 page_needed when this instance no longer has it: send it again).
        Nothing goes to disk or storage and the daily conversion quota is not used."""
        if pages is not None and len(pages) > MAX_PAGES_PARAM_LEN:
            return _error("page_selection_invalid", "頁碼的格式看不懂，內容太長了", 422)
        try:
            layout_opts = _parse_options(font_pt, line_height, char_gap, backing)
        except ValueError as e:
            return _error("invalid_options", str(e), 422)
        mode = mode or "keep"
        if mode not in MODES:
            return _error("invalid_options", "版面只能選「原頁大字」、「字旁注音」、「圖上文下」或「純文字」", 422)
        cached = None
        if page:
            cached = page_cache.get(page) if re.fullmatch(r"[0-9a-f]{64}", page) else None
            if cached is None:
                return _error("page_needed", "請重新送出這一頁", 409)
        ip = _client_ip(request, cfg.trust_proxy_header)
        now = time.monotonic()
        hits = [t for t in preview_hits.get(ip, []) if now - t < 3600]
        if len(hits) >= PREVIEW_PER_HOUR:
            return _error("rate_limited", "預覽太頻繁了，請稍後再試", 429)
        hits.append(now)
        preview_hits[ip] = hits
        if len(preview_hits) > 5000:                     # keep the table small
            for k in [k for k, v in preview_hits.items() if not v or now - v[-1] >= 3600]:
                preview_hits.pop(k, None)
        declared = request.headers.get("content-length")
        if declared and declared.isdigit() and int(declared) > cfg.max_file_bytes:
            return _error("file_too_large", f"檔案超過 {cfg.max_file_mb} MB 的上限", 413)
        tmp = tempfile.mkdtemp(prefix="zhuyin_pv_")
        try:
            in_path, out_path = os.path.join(tmp, "in.pdf"), os.path.join(tmp, "out.pdf")
            if cached is None:
                body, size = [], 0
                async for chunk in request.stream():
                    size += len(chunk)
                    if size > cfg.max_file_bytes:
                        return _error("file_too_large", f"檔案超過 {cfg.max_file_mb} MB 的上限", 413)
                    body.append(chunk)
                cached = b"".join(body)
                if b"%PDF-" not in cached[:1024]:
                    return _error("not_pdf", "這不是 PDF 檔案，請選擇 .pdf 檔", 400)
                page = page_cache.put(cached)
            with open(in_path, "wb") as f:
                f.write(cached)
            keep = {"X-Page-Id": page}
            # A preview nobody waits for any more (the page moved on to other numbers or another page) must not hold the
            # conversion slot: give up waiting for it, and stop the work, as soon as the page goes away
            waited = time.monotonic()
            while True:
                try:
                    await asyncio.wait_for(slots.acquire(), timeout=0.25)
                    break
                except asyncio.TimeoutError:
                    if await request.is_disconnected():
                        return Response(status_code=499)
                    if time.monotonic() - waited > cfg.busy_wait_sec:
                        return _error("busy", "目前使用的人比較多，請過一分鐘再試一次", 503)
            cancel = threading.Event()
            try:
                work = asyncio.ensure_future(asyncio.to_thread(
                    run_conversion, in_path, out_path, pages, timeout=cfg.convert_timeout_sec,
                    validate_timeout=cfg.validate_timeout_sec, start_method=cfg.mp_start, on_validated=lambda info: None,
                    options=layout_opts, mode=mode, cancel=cancel, ocr=ocr, ocr_budget=ocr_budget, ocr_cache=ocr_cache))
                while not work.done():
                    await asyncio.wait({work}, timeout=0.25)
                    if not work.done() and await request.is_disconnected():
                        cancel.set()
                result = await work
                if result["notes"].get("scanned_pages"):
                    keep["X-Scanned"] = "1"             # the page says its text was read by the computer and may have mistakes
            except ConvertError as e:
                if e.code == "cancelled":
                    return Response(status_code=499)
                if e.code not in REFUND_CODES:
                    return _error(e.code, e.message, e.status, e.details)
                keep["X-Scan"] = e.code                 # why a scanned page is shown as it is (the page explains it)
                # A page that is only a picture: in a real conversion it is copied into the output as it is, so show it as it is
                # (a page with neither text nor pictures is skipped by a real conversion: say so instead of showing a blank sheet)
                with fitz.open(in_path) as src:
                    if not src[0].get_images() and e.code not in ("inline_too_tight", "no_chinese"):
                        return _error("blank_page", "這一頁沒有內容，轉換時會略過", 422)
                    jpg = src[0].get_pixmap(dpi=PREVIEW_DPI, alpha=False).tobytes("jpeg", jpg_quality=82)
                return Response(jpg, media_type="image/jpeg", headers={"Cache-Control": "no-store", "X-Output-Pages": "1", "X-Image-Only": "1", **keep})
            finally:
                slots.release()
            with fitz.open(out_path) as out_doc:
                n = len(out_doc)
                k = min(n, max(1, int(out))) if (out or "").isdigit() else 1
                jpg = out_doc[k - 1].get_pixmap(dpi=PREVIEW_DPI, alpha=False).tobytes("jpeg", jpg_quality=82)
            return Response(jpg, media_type="image/jpeg",
                            headers={"Cache-Control": "no-store", "X-Output-Pages": str(n), "X-Output-Page": str(k), **keep})
        except Exception:
            return _error("server_error", "預覽時發生了預期之外的錯誤，請稍後再試", 500)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    @app.get("/api/download/{rid}")
    async def download(rid: str):
        data = await asyncio.to_thread(storage.read, rid)
        if data is None:
            return _error("not_found", "找不到這個檔案，可能已經超過 24 小時被刪除了", 404)
        return Response(data, media_type="application/pdf",
                        headers={"Cache-Control": "no-store",
                                 "Content-Disposition": "attachment; filename=\"zhuyin.pdf\"; filename*=UTF-8''%E6%B3%A8%E9%9F%B3%E7%89%88.pdf"})

    @app.post("/internal/purge")
    async def purge(request: Request):
        """Delete expired results. Called hourly by Cloud Scheduler (scale-to-zero means the in-process loop may not be running)."""
        token = request.headers.get("authorization", "")
        if not cfg.purge_token or not secrets.compare_digest(token, f"Bearer {cfg.purge_token}"):
            return _error("not_found", "Not found", 404)
        n = await asyncio.to_thread(storage.purge)
        log_event("INFO", event="purge", deleted=n)
        return {"deleted": n}

    @app.get("/legal")
    async def legal():
        esc = html_lib.escape
        pad = " " if cfg.operator_name.isascii() else ""          # "由 Mary Wang 個人經營" reads better with spaces around a Latin name
        who = f"本網站由{pad}{esc(cfg.operator_name)}{pad}個人經營" if cfg.operator_name else "本網站為個人經營"
        mail = f'<a href="mailto:{esc(cfg.contact_email)}">{esc(cfg.contact_email)}</a>' if cfg.contact_email else ""
        about = who + (f"，聯絡信箱：{mail}" if mail else "")
        html = (PAGES_DIR / "legal.html").read_text(encoding="utf-8")
        html = (html.replace("__ABOUT__", about).replace("__SOURCE__", esc(cfg.source_url))
                .replace("__MAIL_OR__", f"寄信到 {mail}，或" if mail else "")
                .replace("__MAIL_TO__", f"寄信到 {mail}" if mail else "透過<a href=\"/contact\">聯絡我們</a>告訴我們"))
        return HTMLResponse(html.replace("__V__", _static_version()), headers={"Cache-Control": "no-cache"})

    @app.get("/contact")
    async def contact():
        """Contact page with a form (posts to /api/feedback). An e-mail address is shown only if the operator configured one."""
        email = (f'<p class="note">也可以寄信到 <a href="mailto:{html_lib.escape(cfg.contact_email)}">{html_lib.escape(cfg.contact_email)}</a></p>'
                 if cfg.contact_email else "")
        html = (PAGES_DIR / "contact.html").read_text(encoding="utf-8").replace("__EMAIL__", email)
        return HTMLResponse(html.replace("__V__", _static_version()), headers={"Cache-Control": "no-cache"})

    @app.post("/api/feedback")
    async def feedback(request: Request):
        """User problem reports and suggestions. Collected: kind, content, optional contact, optional error code and browser info. Never files, filenames or IPs."""
        declared = request.headers.get("content-length")
        if declared and declared.isdigit() and int(declared) > FEEDBACK_MAX_BODY:
            return _error("invalid_feedback", "內容太長了，請精簡一點再送出", 413)
        raw = await request.body()
        if len(raw) > FEEDBACK_MAX_BODY:
            return _error("invalid_feedback", "內容太長了，請精簡一點再送出", 413)
        try:
            data = json.loads(raw)
            assert isinstance(data, dict)
        except Exception:
            return _error("invalid_feedback", "送出的內容格式不對，請重新整理頁面再試一次", 400)

        def clean(v, limit):
            return _CONTROL.sub("", v).strip()[:limit] if isinstance(v, str) else ""

        if clean(data.get("website"), 100):                         # Honeypot field: humans can't see it, bots fill it in
            return JSONResponse({"ok": True})                       # pretend success, store nothing
        kind = data.get("kind") if data.get("kind") in FEEDBACK_KINDS else "other"
        long_kind = kind in LONG_KINDS
        msg_min, msg_max = (LONG_MSG_MIN, LONG_MSG_MAX) if long_kind else (FEEDBACK_MSG_MIN, FEEDBACK_MSG_MAX)
        message = clean(data.get("message"), msg_max + 1)
        contact = clean(data.get("contact"), FEEDBACK_CONTACT_MAX)
        link = clean(data.get("link"), LINK_MAX) if long_kind else ""
        word, reading = clean(data.get("word"), FEEDBACK_WORD_MAX), clean(data.get("reading"), FEEDBACK_READING_MAX)
        if kind == "zhuyin":                                        # "zhuyin is wrong": must name the character/word; extra detail is optional
            if not word:
                return _error("invalid_feedback", "請貼上那一句，並用「」框出有問題的字", 400)
        else:
            word = reading = ""
            if len(message) < msg_min:
                return _error("invalid_feedback", f"請至少寫 {msg_min} 個字，讓我們知道發生了什麼事", 400)
        if kind == "copyright" and not _EMAIL.match(contact):
            return _error("invalid_feedback", "請留下你的電子郵件，我們才能回覆你", 400)
        if len(message) > msg_max:
            return _error("invalid_feedback", f"內容太長了（上限 {msg_max} 字），請精簡一點", 400)
        try:
            feedback_limiter.consume(_client_ip(request, cfg.trust_proxy_header))
        except RateLimited as e:
            return _error("rate_limited", "今天送出的回饋次數太多了，請明天再來", 429, {"resets_at": e.resets_at.isoformat()})

        record = {"time": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "kind": kind, "message": message,
                  "contact": contact, "link": link,
                  "word": word, "reading": reading,
                  "error_code": clean(data.get("error_code"), 60), "ua": clean(data.get("ua"), 200),
                  "request_id": data.get("request_id") if isinstance(data.get("request_id"), str) and _REQ_ID.match(data["request_id"]) else ""}
        try:
            os.makedirs(os.path.dirname(cfg.feedback_file), exist_ok=True)
            with feedback_lock, open(cfg.feedback_file, "a", encoding="utf-8") as f:
                f.write(json.dumps(record, ensure_ascii=False) + "\n")
        except OSError:
            pass                                                    # a failed write doesn't affect the user; the log still has a copy
        log_event("INFO", event="feedback", **{k: v for k, v in record.items() if k != "time"})
        return JSONResponse({"ok": True}, headers={"Cache-Control": "no-store"})

    @app.get("/api/thumbnail/{rid}")
    async def thumbnail(rid: str):
        data = await asyncio.to_thread(storage.read, rid, "thumb")
        if data is None:
            return _error("not_found", "找不到縮圖，可能已經超過 24 小時被刪除了", 404)
        return Response(data, media_type="image/jpeg", headers={"Cache-Control": "no-store"})

    app.mount("/static", NoCacheStaticFiles(directory=STATIC_DIR), name="static")
    return app


app = create_app()
