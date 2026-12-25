"""Convert the PDF in a separate subprocess, so a malicious or corrupt file that crashes or hangs cannot take the service down.

Child flow: validate (opens, not encrypted, valid page selection) -> report to the parent -> parent decides whether to let it proceed (e.g. spend daily quota) -> convert.
"""
import multiprocessing as mp
import time
from typing import Callable, Optional

from zhuyin.document_extractor import ScannedPdfError
from zhuyin.page_selection import PageSelectionError, parse_page_selection
from zhuyin.layout import LayoutOptions
from zhuyin.pipeline import convert_pdf


RESTRICTED_MESSAGE = "這份 PDF 的出版者設定了禁止修改或複製，所以沒辦法加注音"


class ConvertError(Exception):
    def __init__(self, code: str, message: str, status: int = 400, details: Optional[dict] = None):
        super().__init__(message)
        self.code, self.message, self.status, self.details = code, message, status, details or {}


def _child(conn, in_path: str, out_path: str, pages: Optional[str], options: Optional[LayoutOptions] = None, mode: str = "keep") -> None:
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
        doc.close()
        selected = parse_page_selection(pages, total)
        conn.send(("validated", {"total_pages": total, "selected": len(selected)}))
        if conn.recv() != "go":
            return
        last = [0.0]

        def progress(stage, done, total):              # at most a few messages a second: the parent passes them on to the page
            now = time.monotonic()
            if done >= total or now - last[0] >= 0.15:
                last[0] = now
                conn.send(("progress", stage, done, total))

        conn.send(("ok", convert_pdf(in_path, out_path, pages, options, mode, progress)))
    except PageSelectionError as e:
        conn.send(("error", e.code, str(e), e.details))
    except ScannedPdfError as e:
        conn.send(("error", "scanned_pdf", str(e), {}))
    except BaseException:
        conn.send(("error", "server_error", "轉換時發生了預期之外的錯誤，請稍後再試", {}))
    finally:
        conn.close()


_STATUS = {"corrupt_pdf": 400, "encrypted": 400, "restricted": 400, "page_selection_invalid": 422, "too_many_pages": 422,
           "scanned_pdf": 422, "server_error": 500}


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


def run_conversion(in_path: str, out_path: str, pages: Optional[str], *, timeout: float, validate_timeout: float,
                   start_method: str, on_validated: Callable[[dict], None], options: Optional[LayoutOptions] = None,
                   mode: str = "keep", on_progress: Optional[Callable[[str, int, int], None]] = None, cancel=None) -> dict:
    """cancel: a threading.Event; once set (the page that asked went away) the child is stopped and ConvertError("cancelled") raised."""
    ctx = mp.get_context(start_method)
    parent, child = ctx.Pipe()
    proc = ctx.Process(target=_child, args=(child, in_path, out_path, pages, options, mode), daemon=True)
    proc.start()
    child.close()
    start = time.monotonic()
    try:
        msg = _recv(parent, proc, start + validate_timeout, cancel)
        on_validated(msg[1])                          # e.g. spend daily quota; raises if over the limit
        parent.send("go")
        while True:
            msg = _recv(parent, proc, start + timeout, cancel)
            if msg[0] != "progress":
                return msg[1]
            if on_progress:
                on_progress(msg[1], msg[2], msg[3])
    finally:
        parent.close()
        if proc.is_alive():
            proc.terminate()
            proc.join(5)
            if proc.is_alive():
                proc.kill()
        proc.join(1)
