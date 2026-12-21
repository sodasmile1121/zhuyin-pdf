"""Page numbers the user wants converted: "1-5, 8, 10-12". They are page numbers of the original PDF (1-based)."""
import re
import unicodedata
from typing import List, Optional

MAX_PAGES = 30   # The limit counts the selected pages, not the total pages of the original PDF


class PageSelectionError(ValueError):
    """Invalid page selection; the message can be shown to the user as is.
    code: page_selection_invalid (bad format/range) or too_many_pages (over the limit; details carry total_pages and max_pages)."""

    def __init__(self, message, code="page_selection_invalid", details=None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def _normalize(spec: str) -> str:
    s = unicodedata.normalize("NFKC", spec)          # full-width digits, commas, hyphens -> half-width
    s = re.sub(r"[、，;；]", ",", s)                  # enumeration commas and semicolons count as commas too
    s = re.sub(r"[–—－‐‑‒―~～ー]", "-", s)            # assorted hyphens and dashes
    return re.sub(r"\s+", "", s)


def parse_page_selection(spec: Optional[str], total_pages: int) -> List[int]:
    """Return the pages to convert (original PDF page numbers, ascending, no duplicates).
    spec None or blank: convert everything if the PDF has at most MAX_PAGES pages, otherwise ask the user to pick pages."""
    if spec is None or not spec.strip():
        if total_pages > MAX_PAGES:
            raise PageSelectionError(
                f"這份 PDF 有 {total_pages} 頁，超過一次最多 {MAX_PAGES} 頁的上限。"
                f"請指定要轉換的頁碼，例如「1-{MAX_PAGES}」。",
                code="too_many_pages", details={"total_pages": total_pages, "max_pages": MAX_PAGES})
        return list(range(1, total_pages + 1))

    s = _normalize(spec)
    pages = set()
    for token in s.split(","):
        if not re.fullmatch(r"\d+(-\d+)?", token):
            shown = token if token else "（空白）"
            raise PageSelectionError(
                f"頁碼格式看不懂：「{shown}」。請用像「1-5, 8, 10-12」的格式（只能有數字、逗號和連字號）。")
        if "-" in token:
            a, b = (int(x) for x in token.split("-"))
            if a > b:
                raise PageSelectionError(f"頁碼範圍顛倒：「{token}」。請寫成「{b}-{a}」。")
        else:
            a = b = int(token)
        for p in (a, b):
            if p < 1:
                raise PageSelectionError("頁碼要從 1 開始。")
            if p > total_pages:
                raise PageSelectionError(f"頁碼超出範圍：這份 PDF 只有 {total_pages} 頁，但你選了第 {p} 頁。")
        pages.update(range(a, b + 1))
        if len(pages) > MAX_PAGES:                  # stop early so "1-99999999" can't build a huge set
            break
    if len(pages) > MAX_PAGES:
        raise PageSelectionError(f"你選了超過 {MAX_PAGES} 頁，一次最多轉換 {MAX_PAGES} 頁。請減少頁數。",
                                 code="too_many_pages", details={"total_pages": total_pages, "max_pages": MAX_PAGES})
    return sorted(pages)
