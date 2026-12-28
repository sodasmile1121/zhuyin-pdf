from zhuyin.nlp_service import get_pinyin
from zhuyin.document_extractor import TextBlock, extract_document
from zhuyin.layout import LayoutOptions, Typesetter
from zhuyin.overlay_layout import render_keep_page
from zhuyin.inline_layout import render_inline_page
from typing import Optional
from zhuyin.zhuyin_painter import StackedZhuyinPainter


PREVIEW_CHARS = 10
MODES = ("keep", "reflow", "text", "inline")   # keep: the original page with zhuyin written back in place (default); reflow: picture on top, text below; text: the text only, no pictures; inline: every character stays in its place, smaller, its zhuyin beside it (prototype)


def convert_pdf(input_path: str, output_path: str, pages: Optional[str] = None, options: Optional[LayoutOptions] = None,
                mode: str = "keep", progress=None, scans: Optional[dict] = None) -> dict:
    """Uploaded PDF -> PDF with zhuyin (re-laid-out, images kept).
    pages: page numbers of the source PDF to convert, e.g. "1-5, 8, 10-12"; None means all (at most 30 selected pages, otherwise PageSelectionError is raised).
    progress(stage, done, total), if given, hears how far the work is: "read" pages, then "write" pages.
    scans: {page number: recognised lines} for scanned pages (zhuyin.scan_ocr.recognise_pages); not used by "reflow".
    Returns: preview, source pages, output page count, and notes for the user (tables / fallback regions kept as images, skipped blank pages, pages that are only a picture)."""
    annotate = lambda text: get_pinyin([text])[0]
    if mode in ("keep", "inline"):
        render = render_keep_page if mode == "keep" else render_inline_page
        r = render(input_path, pages, StackedZhuyinPainter(), annotate, output_path, options, progress, scans)
        return {
            "status": "success",
            "preview": r["first_text"][:PREVIEW_CHARS],
            "char_zy": annotate(r["first_text"])[:PREVIEW_CHARS],
            "total_pages": r["total_pages"],
            "source_pages": r["selected"],
            "output_pages": sum(r["counts"]),
            "notes": {
                "tables_kept_as_image": r["tables"],
                "regions_kept_as_image": r["regions"],
                "blank_pages_skipped": r["blank"],
                "image_only_pages": r["image_only"],
                "scanned_pages": sorted(p for p in (scans or {}) if p in r["selected"] and p not in r["image_only"] and p not in r["blank"]),
            },
        }
    info, log = {}, []
    content = extract_document(input_path, log=log, pages=pages, info=info, progress=progress,
                               scans=scans if mode == "text" else None)   # scanned files raise ScannedPdfError
    if progress:
        progress("read", len(info["selected_pages"]), len(info["selected_pages"]))
    with_text = {pc.src_no for pc in content if pc.texts}
    # source pages that carry a picture but no text (scans, pure images): copied as pictures without zhuyin (left out in the text-only mode)
    image_only = sorted({pc.src_no for pc in content if pc.images and not pc.texts and pc.flow is None} - with_text)
    with_content = sorted({pc.src_no for pc in content})
    if mode == "text":                     # text only: pictures are left out (bordered tables stay, they hold content); picture-only pages disappear
        for pc in content:
            pc.images = []
        content = [pc for pc in content if pc.texts or pc.flow]
    counts = Typesetter(StackedZhuyinPainter(), annotate, options).render(content, output_path, progress)
    first = next(t for p in content for t in p.texts)
    return {
        "status": "success",
        "preview": first.text[:PREVIEW_CHARS],
        "char_zy": annotate(first.text)[:PREVIEW_CHARS],
        "total_pages": info["total_pages"],
        "source_pages": info["selected_pages"],
        "output_pages": sum(counts),
        "notes": {
            "tables_kept_as_image": sum(1 for r in log if r["reason"] == "有框線表格"),
            # in the text-only mode those regions are pictures like any other and are left out
            "regions_kept_as_image": 0 if mode == "text" else sum(1 for r in log if r["reason"] != "有框線表格"),
            "blank_pages_skipped": [p for p in info["selected_pages"] if p not in with_content],
            "image_only_pages": image_only,
            "scanned_pages": sorted(p for p in (scans or {}) if mode == "text" and p in with_text),
        },
    }
