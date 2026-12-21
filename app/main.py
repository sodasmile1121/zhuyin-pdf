"""注音 PDF 服務：單一 FastAPI 應用，同時提供頁面、上傳轉換與下載。

POST /api/convert?pages=1-5,8   body = PDF 檔案內容（Content-Type: application/pdf）
GET  /api/download/{id}          下載結果（24 小時內有效）
GET  /healthz                    健康檢查
"""
import asyncio
import contextlib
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

import fitz
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.config import Settings
from app.limits import InMemoryLimiter, RateLimited
from app.log import log_event
from app.runner import ConvertError, run_conversion
from app.storage import LocalStorage

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"


class NoCacheStaticFiles(StaticFiles):
    """靜態檔每次都向伺服器確認有沒有更新，避免瀏覽器拿舊的 CSS／JS 配新的 HTML，畫面就會壞掉。"""

    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = "no-cache"
        return response


def _static_version() -> str:
    """靜態檔最後修改時間；放在網址後面（?v=），檔案一改，瀏覽器就一定會重新下載。"""
    return str(int(max(p.stat().st_mtime for p in STATIC_DIR.rglob("*") if p.is_file())))
MAX_PAGES_PARAM_LEN = 200
FEEDBACK_MAX_BODY = 8192
FEEDBACK_KINDS = {"zhuyin", "problem", "feature", "other"}
FEEDBACK_WORD_MAX, FEEDBACK_READING_MAX = 200, 100
_REQ_ID = re.compile(r"^[A-Za-z0-9_-]{0,20}$")
FEEDBACK_MSG_MIN, FEEDBACK_MSG_MAX, FEEDBACK_CONTACT_MAX = 5, 2000, 200
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
THUMB_DPI = 90
PURGE_INTERVAL_SEC = 3600


def _error(code: str, message: str, status: int, details: Optional[dict] = None, request_id: Optional[str] = None) -> JSONResponse:
    err = {"code": code, "message": message, "details": details or {}}
    if request_id:
        err["request_id"] = request_id            # 使用者回報問題時附上，我們就能在日誌裡找到那次轉換
    return JSONResponse({"error": err}, status_code=status,
                        headers={"Cache-Control": "no-store"})


def _client_ip(request: Request, trust_proxy: bool) -> str:
    # 部署在 Cloud Run 時要取代理加上的那一段；取哪一段需要在 staging 實測（第 4 階段），這裡預設不信任標頭
    if trust_proxy:
        xff = request.headers.get("x-forwarded-for", "")
        if xff:
            return xff.split(",")[-1].strip()
    return request.client.host if request.client else "unknown"


def create_app(settings: Optional[Settings] = None) -> FastAPI:
    cfg = settings or Settings()
    storage = LocalStorage(cfg.storage_dir, cfg.result_ttl_hours)
    limiter = InMemoryLimiter(cfg.daily_limit_per_ip, cfg.daily_limit_global, cfg.ip_secret)
    slots = asyncio.Semaphore(cfg.concurrency)
    feedback_limiter = InMemoryLimiter(cfg.feedback_daily_limit_per_ip, cfg.feedback_daily_limit_global, cfg.ip_secret)
    feedback_lock = threading.Lock()

    @contextlib.asynccontextmanager
    async def lifespan(_app):
        async def purge_loop():                      # 每小時清掉過期的結果與縮圖
            while True:
                await asyncio.to_thread(storage.purge)
                await asyncio.sleep(PURGE_INTERVAL_SEC)
        task = asyncio.create_task(purge_loop())
        yield
        task.cancel()

    app = FastAPI(title="注音 PDF", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self' https://cloud.umami.is; connect-src 'self' https://cloud.umami.is "
            "https://api-gateway.umami.dev; img-src 'self' data:; style-src 'self'; frame-ancestors 'none'")
        return response

    @app.get("/healthz")
    async def healthz():
        return {"status": "ok"}

    @app.get("/")
    async def index():
        html = (STATIC_DIR / "index.html").read_text(encoding="utf-8").replace("__V__", _static_version())
        return HTMLResponse(html, headers={"Cache-Control": "no-cache"})

    @app.post("/api/convert")
    async def convert(request: Request, pages: Optional[str] = None):
        started = time.monotonic()
        trace = (request.headers.get("x-cloud-trace-context") or "").split("/")[0] or None
        request_id = secrets.token_hex(4)                       # 8 個隨機字元，與檔案內容、使用者都無關
        fields = {"event": "conversion", "trace": trace, "request_id": request_id}

        def fail(code, message, status, details=None, severity="WARNING"):
            fields.update(result="failure", error_code=code, duration_ms=int((time.monotonic() - started) * 1000))
            log_event("ERROR" if code in ("server_error", "timeout") else severity, **fields)
            return _error(code, message, status, details, request_id)

        if pages is not None and len(pages) > MAX_PAGES_PARAM_LEN:
            return fail("page_selection_invalid", "頁碼的格式看不懂，內容太長了。", 422)
        declared = request.headers.get("content-length")
        if declared and declared.isdigit() and int(declared) > cfg.max_file_bytes:
            return fail("file_too_large", f"整個檔案超過 {cfg.max_file_mb} MB 的上限。請勾選「只轉換部分頁面」（只會上傳你選的頁面），或先壓縮 PDF。", 413)

        tmp = tempfile.mkdtemp(prefix="zhuyin_")
        try:
            in_path, out_path = os.path.join(tmp, "in.pdf"), os.path.join(tmp, "out.pdf")
            size, head = 0, b""
            with open(in_path, "wb") as f:
                async for chunk in request.stream():          # 邊讀邊檢查大小，不信任 Content-Length
                    size += len(chunk)
                    if size > cfg.max_file_bytes:
                        return fail("file_too_large", f"整個檔案超過 {cfg.max_file_mb} MB 的上限。請勾選「只轉換部分頁面」（只會上傳你選的頁面），或先壓縮 PDF。", 413)
                    if len(head) < 1024:
                        head += chunk[:1024 - len(head)]
                    f.write(chunk)
            fields["input_bytes"] = size
            if b"%PDF-" not in head:
                return fail("not_pdf", "這不是 PDF 檔案。請選擇副檔名為 .pdf 的檔案。", 400)

            try:
                await asyncio.wait_for(slots.acquire(), timeout=cfg.busy_wait_sec)
            except asyncio.TimeoutError:
                return fail("busy", "目前使用的人比較多，請過一分鐘再試一次。", 503)
            try:
                ip = _client_ip(request, cfg.trust_proxy_header)

                def on_validated(info: dict) -> None:
                    fields.update(total_pages=info["total_pages"], pages_selected=info["selected"])
                    limiter.consume(ip)                         # 通過驗證才扣額度

                result = await asyncio.to_thread(
                    run_conversion, in_path, out_path, pages, timeout=cfg.convert_timeout_sec,
                    validate_timeout=cfg.validate_timeout_sec, start_method=cfg.mp_start, on_validated=on_validated)
            except RateLimited as e:
                resets = e.resets_at.isoformat()
                msg = ("今天的免費次數用完了，請明天再來（台北時間午夜重置）。" if e.scope == "ip"
                       else "今天的服務量已經到上限，請明天再來（台北時間午夜重置）。")
                return fail("rate_limited", msg, 429, {"resets_at": resets, "scope": e.scope})
            except ConvertError as e:
                return fail(e.code, e.message, e.status, e.details)
            finally:
                slots.release()

            with open(out_path, "rb") as f:
                data = f.read()
            thumb = None
            try:                                           # 輸出第一頁的縮圖（由後端轉成圖片，網頁不重新排注音）
                with fitz.open(out_path) as out_doc:
                    thumb = out_doc[0].get_pixmap(dpi=THUMB_DPI, alpha=False).tobytes("jpeg", jpg_quality=80)
            except Exception:
                thumb = None                               # 縮圖失敗不影響轉換結果
            rid = storage.save(data, thumb)
            notes = result["notes"]
            fields.update(result="success", output_pages=result["output_pages"], output_bytes=len(data),
                          tables=notes["tables_kept_as_image"], kept_as_image=notes["regions_kept_as_image"],
                          duration_ms=int((time.monotonic() - started) * 1000))
            log_event("INFO", **fields)
            return JSONResponse({
                "request_id": request_id,
                "id": rid,
                "download_url": f"/api/download/{rid}",
                "thumbnail_url": f"/api/thumbnail/{rid}" if thumb else None,
                "expires_at": datetime.fromtimestamp(storage.expires_at(rid), timezone.utc).isoformat(),
                "total_pages": result["total_pages"],
                "source_pages": result["source_pages"],
                "output_pages": result["output_pages"],
                "notes": notes,
            }, headers={"Cache-Control": "no-store"})
        except Exception:
            return fail("server_error", "轉換時發生了預期之外的錯誤，請稍後再試。", 500)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    @app.get("/api/download/{rid}")
    async def download(rid: str):
        p = storage.path(rid)
        if p is None:
            return _error("not_found", "找不到這個檔案，可能已經超過 24 小時被刪除了。", 404)
        return FileResponse(p, media_type="application/pdf", filename="zhuyin.pdf",
                            headers={"Cache-Control": "no-store",
                                     "Content-Disposition": "attachment; filename=\"zhuyin.pdf\"; filename*=UTF-8''%E6%B3%A8%E9%9F%B3%E7%89%88.pdf"})

    @app.post("/api/feedback")
    async def feedback(request: Request):
        """使用者回報問題或建議。只收：類型、內容、選填聯絡方式、選填的錯誤代碼與瀏覽器資訊；不收檔案、檔名、IP。"""
        declared = request.headers.get("content-length")
        if declared and declared.isdigit() and int(declared) > FEEDBACK_MAX_BODY:
            return _error("invalid_feedback", "內容太長了，請精簡一點再送出。", 413)
        raw = await request.body()
        if len(raw) > FEEDBACK_MAX_BODY:
            return _error("invalid_feedback", "內容太長了，請精簡一點再送出。", 413)
        try:
            data = json.loads(raw)
            assert isinstance(data, dict)
        except Exception:
            return _error("invalid_feedback", "送出的內容格式不對，請重新整理頁面再試一次。", 400)

        def clean(v, limit):
            return _CONTROL.sub("", v).strip()[:limit] if isinstance(v, str) else ""

        if clean(data.get("website"), 100):                         # 蜜罐欄位：真人看不到也不會填，機器人才會填
            return JSONResponse({"ok": True})                       # 假裝成功，什麼都不存
        kind = data.get("kind") if data.get("kind") in FEEDBACK_KINDS else "other"
        message = clean(data.get("message"), FEEDBACK_MSG_MAX + 1)
        word, reading = clean(data.get("word"), FEEDBACK_WORD_MAX), clean(data.get("reading"), FEEDBACK_READING_MAX)
        if kind == "zhuyin":                                        # 「注音有錯」：一定要說是哪個字／詞，補充說明選填
            if not word:
                return _error("invalid_feedback", "請告訴我們是哪個字或哪個詞的注音不對。", 400)
        else:
            word = reading = ""
            if len(message) < FEEDBACK_MSG_MIN:
                return _error("invalid_feedback", f"請至少寫 {FEEDBACK_MSG_MIN} 個字，讓我們知道發生了什麼事。", 400)
        if len(message) > FEEDBACK_MSG_MAX:
            return _error("invalid_feedback", f"內容太長了（上限 {FEEDBACK_MSG_MAX} 字），請精簡一點。", 400)
        try:
            feedback_limiter.consume(_client_ip(request, cfg.trust_proxy_header))
        except RateLimited as e:
            return _error("rate_limited", "今天送出的回饋次數太多了，請明天再來。", 429, {"resets_at": e.resets_at.isoformat()})

        record = {"time": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "kind": kind, "message": message,
                  "contact": clean(data.get("contact"), FEEDBACK_CONTACT_MAX),
                  "word": word, "reading": reading,
                  "error_code": clean(data.get("error_code"), 60), "ua": clean(data.get("ua"), 200),
                  "request_id": data.get("request_id") if isinstance(data.get("request_id"), str) and _REQ_ID.match(data["request_id"]) else ""}
        try:
            os.makedirs(os.path.dirname(cfg.feedback_file), exist_ok=True)
            with feedback_lock, open(cfg.feedback_file, "a", encoding="utf-8") as f:
                f.write(json.dumps(record, ensure_ascii=False) + "\n")
        except OSError:
            pass                                                    # 存檔失敗不影響使用者；日誌仍然會有一份
        log_event("INFO", event="feedback", **{k: v for k, v in record.items() if k != "time"})
        return JSONResponse({"ok": True}, headers={"Cache-Control": "no-store"})

    @app.get("/api/thumbnail/{rid}")
    async def thumbnail(rid: str):
        p = storage.path(rid, "thumb")
        if p is None:
            return _error("not_found", "找不到縮圖，可能已經超過 24 小時被刪除了。", 404)
        return FileResponse(p, media_type="image/jpeg", headers={"Cache-Control": "no-store"})

    app.mount("/static", NoCacheStaticFiles(directory=STATIC_DIR), name="static")
    return app


app = create_app()
