"""Convert the PDF in a separate subprocess, so a malicious or corrupt file that crashes or hangs cannot take the service down.

Child flow: validate (opens, not encrypted, valid page selection) -> report to the parent -> parent decides whether to let it proceed (e.g. spend daily quota) -> convert.
"""
import multiprocessing as mp
import os
import time
from typing import Callable, Optional

from zhuyin.document_extractor import ScannedPdfError
from zhuyin.page_selection import PageSelectionError, parse_page_selection
from zhuyin.layout import LayoutOptions
from zhuyin.pipeline import convert_pdf


RESTRICTED_MESSAGE = "這份 PDF 的出版者設定了禁止修改或複製，所以沒辦法加注音"
SCAN_ERRORS = {
    # what a file whose text would have come from scanned pages ends with, when no text was found to write back
    "scan_needs_keep": ("掃描檔目前只能用「原頁大字」、「字旁注音」或「純文字」加注音，請換一種版面再試", 422),
    "ocr_quota": ("這個月的掃描檔辨識額度已經用完了，下個月 1 號會恢復；有文字的 PDF 還是可以轉換", 429),
    "ocr_failed": ("掃描檔的文字辨識暫時失敗了，請稍後再試", 503),
    "scan_no_plain_text": ("這份掃描檔裡的字都在圖片上或已經有注音，目前沒辦法加注音", 422),
    "scanned_pdf": ("這份 PDF 沒有找到可以加注音的文字（可能是純圖片）", 422),
    # text on the selected pages, but not one Chinese character (English, numbers): nothing to add zhuyin to; it was told
    # 「可能是純圖片」 and the user tried again and again (2026-12-29)
    "no_chinese": ("這份 PDF 沒有中文字，不需要加注音", 422),
    # 字旁注音 found text but every paragraph was set too tight for zhuyin beside its characters
    "inline_too_tight": ("這份 PDF 的字排得太密，字旁放不下注音，請改用「原頁大字」", 422),
}
REFUND_CODES = {"scanned_pdf"} | set(SCAN_ERRORS)       # not a real conversion: the daily quota is given back


class ConvertError(Exception):
    def __init__(self, code: str, message: str, status: int = 400, details: Optional[dict] = None):
        super().__init__(message)
        self.code, self.message, self.status, self.details = code, message, status, details or {}


def _child(conn, in_path: str, out_path: str, pages: Optional[str], options: Optional[LayoutOptions] = None, mode: str = "keep",
           ocr: Optional[dict] = None) -> None:
    """ocr: {"project": ...} when scanned pages may be recognised (Cloud Vision); None: scans are refused as before."""
    try:
        import fitz
        try:
            doc = fitz.open(in_path)
        except Exception:
            conn.send(("error", "corrupt_pdf", "這個檔案打不開，可能不是 PDF 或已經損壞", {}))
            return
        if doc.is_encrypted or doc.needs_pass:
            conn.send(("error", "encrypted", "這份 PDF 有密碼保護，請先解除密碼再上傳", {}))
            return
        # Opens without a password but the publisher forbade modifying or copying it: respect that (author's decision 2026-12-25)
        if doc.metadata.get("encryption") and not (doc.permissions & fitz.PDF_PERM_MODIFY and doc.permissions & fitz.PDF_PERM_COPY):
            conn.send(("error", "restricted", RESTRICTED_MESSAGE, {}))
            return
        if not doc.is_pdf or len(doc) == 0:
            conn.send(("error", "corrupt_pdf", "這個檔案打不開，可能不是 PDF 或已經損壞", {}))
            return
        total = len(doc)
        selected = parse_page_selection(pages, total)
        scan_pages = []
        if ocr is not None:
            from zhuyin.scan_ocr import needs_ocr
            scan_pages = [no for no in selected if needs_ocr(doc[no - 1])]
        doc.close()
        # pages to recognise, and as many again at most for a second look at table cells left unread
        conn.send(("validated", {"total_pages": total, "selected": len(selected),
                                 "scan_pages": 2 * len(scan_pages) if mode != "reflow" else 0}))
        go = conn.recv()
        if not (isinstance(go, tuple) and go[0] == "go"):
            return
        budget = go[1]
        last = [0.0]
        # pages that carry a rotation (a scan saved sideways and turned by /Rotate): the turn is baked into the page first,
        # so the recognised boxes, the text and what we draw all share the upright page (2026-12-31: two scanned tests
        # came out sideways, their zhuyin scattered over the page)
        with fitz.open(in_path) as d:
            rotated = [p.number for p in d if p.rotation]
            if rotated:
                for n in rotated:
                    d[n].remove_rotation()
                upright = os.path.join(os.path.dirname(out_path), "upright.pdf")
                d.save(upright)
        if rotated:
            in_path = upright

        def progress(stage, done, total):              # at most a few messages a second: the parent passes them on to the page
            now = time.monotonic()
            if done >= total or now - last[0] >= 0.15:
                last[0] = now
                conn.send(("progress", stage, done, total))

        scans, ocr_info = None, {"sent": 0, "over_budget": [], "failed": [], "found": 0}
        if scan_pages and mode != "reflow":
            from zhuyin.scan_ocr import VisionClient, fit_pages, oversized, recognise_pages
            with fitz.open(in_path) as d:
                big = [no for no in scan_pages if oversized(d[no - 1])]
            if big:                                    # a phone's photo made into a PDF: a page over a metre tall, made A4
                fitted = os.path.join(os.path.dirname(out_path), "fitted.pdf")
                fit_pages(in_path, fitted, big)
                in_path = fitted

            def lookup(key):                           # the parent keeps what was recognised (in memory, for a few minutes)
                conn.send(("ocr_get", key))
                return conn.recv()

            def store(key, data):
                conn.send(("ocr_put", key, data))
            with fitz.open(in_path) as d:
                r = recognise_pages(d, scan_pages, VisionClient(ocr.get("project", ""), ocr.get("token_cmd", "")),
                                    lookup, store, budget, progress)
            scans = {no: lines for no, lines in r["lines"].items() if lines}
            ocr_info = {"sent": 0, "over_budget": r["over_budget"], "failed": r["failed"], "found": len(scans)}
            turned = {no: t for no, t in r["turns"].items() if t and no in scans}
            if turned:                                 # text running sideways or upside down: the page is turned upright first
                from zhuyin.scan_ocr import turn_pages
                upright = os.path.join(os.path.dirname(out_path), "turned.pdf")
                turn_pages(in_path, upright, turned)
                in_path = upright
            tilted = {no: a for no, a in r["angles"].items() if a and no in scans}
            if tilted:                                 # tilted scans are turned straight first (the text was read off them that way)
                from zhuyin.scan_ocr import straighten_pages
                straight = os.path.join(os.path.dirname(out_path), "straight.pdf")
                straighten_pages(in_path, straight, tilted)
                in_path = straight
            # a second look at table cells with print in them but nothing read (a character alone in a cell is often missed)
            left = budget - r["sent"]
            if scans and left > 0:
                from zhuyin.scan_ocr import analyse_scan, reread_cells
                client = VisionClient(ocr.get("project", ""), ocr.get("token_cmd", ""))
                with fitz.open(in_path) as d:
                    for no in sorted(scans):
                        if left <= 0:
                            break
                        cells = analyse_scan(d[no - 1], scans[no]).unread_cells
                        if cells:
                            more, sent = reread_cells(d[no - 1], cells, client, lookup, store)
                            scans[no] = scans[no] + more
                            left -= sent
                            r["sent"] += sent
            conn.send(("ocr_used", r["sent"]))
            ocr_info["sent"] = r["sent"]
        elif ocr is not None:
            conn.send(("ocr_used", 0))
        if not scans and _no_chinese(in_path, selected):
            # (checked first: 保留原頁 "converted" an English page into a copy of itself, at the cost of a conversion)
            conn.send(("error", "no_chinese", "選的頁面沒有中文字，不需要加注音" if pages and len(selected) < total
                       else SCAN_ERRORS["no_chinese"][0], {}))
            return
        try:
            result = convert_pdf(in_path, out_path, pages, options, mode, progress, scans)
        except ScannedPdfError as e:
            skipped = getattr(e, "skipped", None)
            if skipped and any(v for k, v in skipped.items() if k != "pages_without_text"):
                _log_inline_nothing(skipped, len(selected))
            code = ("inline_too_tight" if skipped and skipped["tight"] else
                    "scan_needs_keep" if mode == "reflow" and ocr is not None and _has_scans(in_path, selected) else
                    "scan_no_plain_text" if ocr_info["found"] else
                    "ocr_quota" if ocr_info["over_budget"] else
                    "ocr_failed" if ocr_info["failed"] else
                    "no_chinese" if _no_chinese(in_path, selected) else
                    "scanned_pdf")
            message = (SCAN_ERRORS[code][0] if ocr is not None or code in ("inline_too_tight", "no_chinese")
                       else "這份 PDF 沒有可辨識的文字（可能是掃描檔或純圖片），目前不支援掃描檔")
            if code == "no_chinese" and pages and len(selected) < total:
                message = "選的頁面沒有中文字，不需要加注音"
            conn.send(("error", code, message, {}))
            return
        result["notes"]["ocr_over_budget"] = ocr_info["over_budget"]
        result["notes"]["ocr_failed"] = ocr_info["failed"]
        conn.send(("ok", result))
    except PageSelectionError as e:
        conn.send(("error", e.code, str(e), e.details))
    except ScannedPdfError as e:
        conn.send(("error", "scanned_pdf", str(e), {}))
    except BaseException as e:
        _log_crash(e, mode)
        conn.send(("error", "server_error", "轉換時發生了預期之外的錯誤，請稍後再試", {}))
    finally:
        conn.close()


def _no_chinese(path: str, selected) -> bool:
    """The selected pages carry text (not scans), and none of it is Chinese."""
    import fitz
    from zhuyin.pdf_service import page_text
    from zhuyin.scan_ocr import needs_ocr
    with fitz.open(path) as d:
        if any(needs_ocr(d[no - 1]) for no in selected):
            return False
        text = "".join(sp.get("text", "") for no in selected for b in page_text(d[no - 1])["blocks"]
                       for l in b.get("lines", []) for sp in l.get("spans", []))
    return bool(text.strip()) and not any("\u4e00" <= c <= "\u9fff" or "\u3400" <= c <= "\u4dbf" for c in text)


def _has_scans(path: str, selected) -> bool:
    import fitz
    from zhuyin.scan_ocr import needs_ocr
    with fitz.open(path) as d:
        return any(needs_ocr(d[no - 1]) for no in selected)


_STATUS = {"corrupt_pdf": 400, "encrypted": 400, "restricted": 400, "page_selection_invalid": 422, "too_many_pages": 422,
           "scanned_pdf": 422, "server_error": 500, **{k: v[1] for k, v in SCAN_ERRORS.items()}}


def _recv(parent, proc, deadline: float, cancel=None):
    while True:                                       # wait in short steps, so a cancelled request stops the work at once
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise ConvertError("timeout", "這份檔案處理太久了，請試著只轉換部分頁面", 504)
        if cancel is not None and cancel.is_set():
            raise ConvertError("cancelled", "已取消", 499)
        if parent.poll(min(remaining, 0.2)):
            break
    try:
        msg = parent.recv()
    except EOFError:                                  # The child exited unexpectedly (e.g. killed by the OS)
        raise ConvertError("corrupt_pdf", "這個檔案無法處理，可能已經損壞", 400)
    if msg[0] == "error":
        raise ConvertError(msg[1], msg[2], _STATUS.get(msg[1], 400), msg[3])
    return msg


def _log_inline_nothing(skipped: dict, pages: int) -> None:
    """Why 字旁注音 put zhuyin nowhere in a file: how many paragraphs were skipped for each reason. Counts only."""
    try:
        from app.log import log_event
        log_event("WARNING", event="inline_nothing", pages=pages, **{f"skipped_{k}": v for k, v in skipped.items()})
    except Exception:
        pass


def _log_crash(e: BaseException, mode: str) -> None:
    """Where an unexpected error happened: its type and the lines of our own code it went through. Never its message
    (it may quote the file's text) and nothing of the file."""
    import traceback
    try:
        from app.log import log_event
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        frames = [f"{os.path.relpath(f.filename, here)}:{f.lineno}:{f.name}" for f in traceback.extract_tb(e.__traceback__)
                  if f.filename.startswith(here) and "/.venv/" not in f.filename and "site-packages" not in f.filename]
        log_event("ERROR", event="conversion_crash", error_type=type(e).__name__, mode=mode, where=frames[-6:])
    except Exception:
        pass


def run_conversion(in_path: str, out_path: str, pages: Optional[str], *, timeout: float, validate_timeout: float,
                   start_method: str, on_validated: Callable[[dict], None], options: Optional[LayoutOptions] = None,
                   mode: str = "keep", on_progress: Optional[Callable[[str, int, int], None]] = None, cancel=None,
                   ocr: Optional[dict] = None, ocr_budget=None, ocr_cache=None) -> dict:
    """cancel: a threading.Event; once set (the page that asked went away) the child is stopped and ConvertError("cancelled") raised.
    ocr: {"project": ...} to recognise scanned pages; ocr_budget (take/give_back) caps the pages sent a month;
    ocr_cache (get/put) keeps what was recognised, so the same page is not sent twice."""
    ctx = mp.get_context(start_method)
    parent, child = ctx.Pipe()
    proc = ctx.Process(target=_child, args=(child, in_path, out_path, pages, options, mode, ocr), daemon=True)
    proc.start()
    child.close()
    start = time.monotonic()
    granted, used = 0, None
    try:
        msg = _recv(parent, proc, start + validate_timeout, cancel)
        on_validated(msg[1])                          # e.g. spend daily quota; raises if over the limit
        wanted = msg[1].get("scan_pages", 0) if ocr is not None else 0
        granted = ocr_budget.take(wanted) if (wanted and ocr_budget is not None) else wanted
        parent.send(("go", granted))
        while True:
            msg = _recv(parent, proc, start + timeout, cancel)
            if msg[0] == "progress":
                if on_progress:
                    on_progress(msg[1], msg[2], msg[3])
            elif msg[0] == "ocr_get":
                parent.send(ocr_cache.get(msg[1]) if ocr_cache is not None else None)
            elif msg[0] == "ocr_put":
                if ocr_cache is not None:
                    ocr_cache.put(msg[1], msg[2])
            elif msg[0] == "ocr_used":
                used = msg[1]
            else:
                return msg[1]
    finally:
        if granted and ocr_budget is not None and used is not None and granted > used:
            try:
                ocr_budget.give_back(granted - used)  # what was set aside but not sent (pages found in the cache, a failure)
            except Exception:
                pass
        parent.close()
        if proc.is_alive():
            proc.terminate()
            proc.join(5)
            if proc.is_alive():
                proc.kill()
        proc.join(1)
