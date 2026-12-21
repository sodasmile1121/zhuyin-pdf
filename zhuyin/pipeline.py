from zhuyin.nlp_service import get_pinyin
from zhuyin.document_extractor import TextBlock, extract_document
from zhuyin.layout import Typesetter
from typing import Optional
from zhuyin.zhuyin_painter import StackedZhuyinPainter


PREVIEW_CHARS = 10


def convert_pdf(input_path: str, output_path: str, pages: Optional[str] = None) -> dict:
    """上傳的 PDF → 加注音的 PDF（重新排版、保留圖片）。
    pages：要轉換的原 PDF 頁碼，例如 "1-5, 8, 10-12"；None 表示全部（選到的頁數上限 30，超過會丟出 PageSelectionError）。
    回傳：預覽、來源頁、輸出頁數，以及給使用者的注記（表格／保底區域保留成圖片、略過的空白頁）。"""
    info, log = {}, []
    content = extract_document(input_path, log=log, pages=pages, info=info)   # 掃描檔會丟出 ScannedPdfError
    annotate = lambda text: get_pinyin([text])[0]
    counts = Typesetter(StackedZhuyinPainter(), annotate).render(content, output_path)
    first = next(t for p in content for t in p.texts)
    with_content = sorted({pc.src_no for pc in content})
    return {
        "status": "success",
        "preview": first.text[:PREVIEW_CHARS],
        "char_zy": annotate(first.text)[:PREVIEW_CHARS],
        "total_pages": info["total_pages"],
        "source_pages": info["selected_pages"],
        "output_pages": sum(counts),
        "notes": {
            "tables_kept_as_image": sum(1 for r in log if r["reason"] == "有框線表格"),
            "regions_kept_as_image": sum(1 for r in log if r["reason"] != "有框線表格"),
            "blank_pages_skipped": [p for p in info["selected_pages"] if p not in with_content],
        },
    }
