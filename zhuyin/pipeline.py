from zhuyin.nlp_service import get_pinyin
from zhuyin.document_extractor import TextBlock, extract_document
from zhuyin.layout import LayoutOptions, Typesetter
from typing import Optional
from zhuyin.zhuyin_painter import StackedZhuyinPainter


PREVIEW_CHARS = 10


def convert_pdf(input_path: str, output_path: str, pages: Optional[str] = None, options: Optional[LayoutOptions] = None) -> dict:
    """Uploaded PDF -> PDF with zhuyin (re-laid-out, images kept).
    pages: page numbers of the source PDF to convert, e.g. "1-5, 8, 10-12"; None means all (at most 30 selected pages, otherwise PageSelectionError is raised).
    Returns: preview, source pages, output page count, and notes for the user (tables / fallback regions kept as images, skipped blank pages, pages that are only a picture)."""
    info, log = {}, []
    content = extract_document(input_path, log=log, pages=pages, info=info)   # scanned files raise ScannedPdfError
    annotate = lambda text: get_pinyin([text])[0]
    counts = Typesetter(StackedZhuyinPainter(), annotate, options).render(content, output_path)
    first = next(t for p in content for t in p.texts)
    with_content = sorted({pc.src_no for pc in content})
    with_text = {pc.src_no for pc in content if pc.texts}
    # source pages that carry a picture but no text (scans, pure images): they are copied into the output as pictures, without zhuyin
    image_only = sorted({pc.src_no for pc in content if pc.images and not pc.texts and pc.flow is None} - with_text)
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
            "image_only_pages": image_only,
        },
    }
