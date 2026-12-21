"""使用者指定要轉換的頁碼：「1-5, 8, 10-12」。頁碼指原 PDF 的頁碼（從 1 起算）。"""
import re
import unicodedata
from typing import List, Optional

MAX_PAGES = 30   # 上限算的是「選到的頁數」，不是原 PDF 的總頁數


class PageSelectionError(ValueError):
    """頁數選擇有誤；訊息可直接顯示給使用者。
    code：page_selection_invalid（格式／範圍有誤）或 too_many_pages（超過上限，details 帶 total_pages 與 max_pages）。"""

    def __init__(self, message, code="page_selection_invalid", details=None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def _normalize(spec: str) -> str:
    s = unicodedata.normalize("NFKC", spec)          # 全形數字、逗號、連字號 → 半形
    s = re.sub(r"[、，;；]", ",", s)                  # 頓號、分號也當逗號
    s = re.sub(r"[–—－‐‑‒―~～ー]", "-", s)            # 各種連字號、破折號
    return re.sub(r"\s+", "", s)


def parse_page_selection(spec: Optional[str], total_pages: int) -> List[int]:
    """回傳要轉換的頁碼（原 PDF 頁碼，由小到大、不重複）。
    spec 為 None 或空白：原 PDF 在 MAX_PAGES 頁以內就全部轉換，否則要求使用者選擇頁數。"""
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
        if len(pages) > MAX_PAGES:                  # 提早停，避免「1-99999999」建立巨大的集合
            break
    if len(pages) > MAX_PAGES:
        raise PageSelectionError(f"你選了超過 {MAX_PAGES} 頁，一次最多轉換 {MAX_PAGES} 頁。請減少頁數。",
                                 code="too_many_pages", details={"total_pages": total_pages, "max_pages": MAX_PAGES})
    return sorted(pages)
