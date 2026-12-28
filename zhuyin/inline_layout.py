"""Layout 字旁注音 (prototype, 2026-12-28): every character stays where it is on the page.

Each Chinese character is made smaller inside its own place on the line, and its zhuyin goes into the room that frees up
on its right. Nothing moves: brackets, blanks, answer lines, tables, numbers and pictures stay exactly where they were, so a
worksheet or a test cannot come apart. The cost is size: a character keeps about 60% of its height.
Only the Chinese characters are covered and drawn again; punctuation, digits and Latin letters are left as they are.
"""
import io
from typing import Callable, Dict, List

import fitz
from reportlab.lib import colors
from reportlab.pdfgen import canvas

from zhuyin.document_extractor import ScannedPdfError
from zhuyin.overlay_layout import _cover, _looks_blank
from zhuyin.page_selection import parse_page_selection
from zhuyin.zhuyin_painter import MEDIUM, REGULAR, register_fonts

import re

HAN = re.compile(r"[㐀-鿿\U00020000-\U0002ffff]")
ZY = re.compile(r"[ㄅ-ㄩ]")
EM_CENTRE = 0.38      # the centre of a character's box above its baseline, in font sizes (Noto; most CJK fonts are close)
MIN_SCALE = 0.45      # a character is never made smaller than this share of its size


STYLE: Dict[int, tuple] = {}   # id of a character's tuple -> (its colour 0-1 RGB, bold); filled while a page is read


def _pdf_groups(page) -> List[List[list]]:
    """Paragraphs of the page's horizontal text: [[line, ...], ...], a line being [(char, rect, size, baseline y), ...]."""
    groups = []
    for b in page.get_text("rawdict")["blocks"]:
        if b.get("type") != 0:
            continue
        lines = []
        for ln in b["lines"]:
            if abs(ln["dir"][0] - 1) > 0.01 or abs(ln["dir"][1]) > 0.01:
                continue                                  # rotated text stays as it is
            chars = []
            for s in ln["spans"]:
                rgb = fitz.sRGB_to_rgb(s.get("color", 0))
                bold = bool(s.get("flags", 0) & 16) or "bold" in s.get("font", "").lower()
                for ch in s["chars"]:
                    t = (ch["c"], fitz.Rect(ch["bbox"]), s["size"], ch["origin"][1])
                    STYLE[id(t)] = (tuple(v / 255 for v in rgb), bold)
                    chars.append(t)
            if chars:
                lines.append(chars)
        text = "".join(c for ln in lines for c, *_ in ln)
        han = [i for i, c in enumerate(text) if HAN.match(c)]
        if lines and not (han and sum(1 for i in han if i + 1 < len(text) and ZY.match(text[i + 1])) >= 0.5 * len(han)):
            groups.append(lines)                          # (text that already carries zhuyin is left as it is)
    return groups


def _ground(sample: fitz.Pixmap, rect: fitz.Rect) -> float:
    """The median grey (0-1) of a thin ring just outside rect on a small grey rendering of the page: what the text sits on."""
    z = 36 / 72.0
    x0, y0 = max(0, int((rect.x0 - 5) * z)), max(0, int((rect.y0 - 5) * z))
    x1, y1 = min(sample.width - 1, int((rect.x1 + 5) * z)), min(sample.height - 1, int((rect.y1 + 5) * z))
    vals = [sample.pixel(x, y)[0] for x in range(x0, x1 + 1) for y in (y0, y1)] + \
           [sample.pixel(x, y)[0] for y in range(y0, y1 + 1) for x in (x0, x1)]
    return sorted(vals)[len(vals) // 2] / 255 if vals else 1.0


def _scan_groups(scan, page=None) -> tuple:
    """The same from a scan's recognised lines: paragraphs, and the paper colour of each character to cover."""
    from zhuyin.scan_ocr import GLYPH_HEIGHT, _traditional
    lines = [(ln, scan.paper.get(i)) for i, ln in enumerate(scan.lines)] + list(scan.table_lines)
    lines += [(ln, None) for ln in scan.templates]
    paras: Dict[tuple, list] = {}
    paper_of = {}
    sample = page.get_pixmap(dpi=36, colorspace=fitz.csGRAY, alpha=False) if page is not None else None
    for ln, paper in lines:
        # light text on a dark band stays light (the paper read around the text can't tell: there the text is the light part)
        dark = sample is not None and _ground(sample, fitz.Rect(ln["bbox"])) < 0.45
        chars = []
        for c, b in ln["chars"]:
            if not b or not c.strip():
                continue
            r = fitz.Rect(b)
            size = ln["char_h"] / GLYPH_HEIGHT
            t = (_traditional(c), r, size, (r.y0 + r.y1) / 2 + EM_CENTRE * size)
            STYLE[id(t)] = ((1, 1, 1) if dark else (0, 0, 0), False)
            chars.append(t)
        if chars:
            paras.setdefault((ln["block"], ln["para"], id(ln) if paper is None else 0), []).append(chars)
            for ch in chars:
                paper_of[id(ch)] = paper
    return list(paras.values()), paper_of


def _pitch(ln: list, k: int) -> float:
    """The room a character has on its line: the distance from its centre to the next character's (to the previous one's
    for the last character). Centres, not edges: a scan's boxes hug the strokes, so a narrow 子 has a narrow box."""
    cx = lambda i: (ln[i][1].x0 + ln[i][1].x1) / 2
    if k + 1 < len(ln):
        return cx(k + 1) - cx(k)
    if k > 0:
        return cx(k) - cx(k - 1)
    return ln[k][2]


def _scale(lines: List[list], cell_ratio: float) -> float:
    """The share of its size every character of the paragraph keeps: the tightest character decides, so the paragraph
    stays one size."""
    best = 1.0
    for ln in lines:
        for k, (c, r, size, _base) in enumerate(ln):
            if HAN.match(c):
                best = min(best, _pitch(ln, k) / (cell_ratio * size))
    return max(MIN_SCALE, min(1.0, best))


def render_inline_page(path: str, pages: str, painter, annotate: Callable[[str], List[dict]], out_path: str,
                       options=None, progress: Callable = None, scans: dict = None) -> dict:
    tick = progress or (lambda *a: None)
    register_fonts()
    ratio = 1 + painter.GAP_AFTER_CHAR + painter.GROUP_WIDTH        # a character and its zhuyin, in character sizes
    out = fitz.open()
    info = {"tables": 0, "regions": 0, "image_only": [], "blank": [], "first_text": "", "counts": []}
    with fitz.open(path) as doc:
        selected = parse_page_selection(pages, len(doc))
        info.update(selected=selected, total_pages=len(doc))
        found_text = False
        for k, no in enumerate(selected):
            tick("write", k, len(selected))
            page = doc[no - 1]
            scan = None
            STYLE.clear()
            if scans and no in scans:
                from zhuyin.scan_ocr import analyse_scan
                scan = analyse_scan(page, scans[no])
                groups, paper_of = _scan_groups(scan, page)
                info["regions"] += scan.kept_regions
            else:
                groups, paper_of = _pdf_groups(page), {}
            jobs = []                                      # (char tuple, new size, zhuyin)
            for lines in groups:
                text = "".join(c for ln in lines for c, *_ in ln)
                readings = annotate(text)
                if len(readings) != len(text):
                    continue
                f = _scale(lines, ratio)
                i = 0
                for ln in lines:
                    for ch in ln:
                        c, r, size, base = ch
                        zy = readings[i].get("zy") if HAN.match(c) else ""
                        i += 1
                        if zy:
                            jobs.append((ch, f * size, zy))
                if not info["first_text"] and text.strip():
                    info["first_text"] = text.strip()
            if not jobs:
                if _looks_blank(page):
                    info["blank"].append(no); info["counts"].append(0)
                else:
                    out.insert_pdf(doc, from_page=no - 1, to_page=no - 1)
                    info["image_only"].append(no); info["counts"].append(1)
                continue
            found_text = True
            W, H = page.rect.width, page.rect.height
            # the background: the page with the characters to rewrite taken away (each one alone: what is beside it stays)
            bg = fitz.open()
            bg.insert_pdf(doc, from_page=no - 1, to_page=no - 1)
            p = bg[0]
            if scan is None:
                for (c, r, size, base), _s, _z in jobs:
                    cx, cy = (r.x0 + r.x1) / 2, (r.y0 + r.y1) / 2
                    p.add_redact_annot(fitz.Rect(cx - 0.5, cy - 0.5, cx + 0.5, cy + 0.5), fill=False)
                p.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE, graphics=fitz.PDF_REDACT_LINE_ART_NONE)
            else:
                erase = [(fitz.Rect(ch[1]) + (-1, -1, 1, 1), paper_of.get(id(ch)) or scan.paper.get(0) or (1, 1, 1))
                         for ch, _s, _z in jobs]
                _cover(p, erase)
            buf = io.BytesIO()
            cv = canvas.Canvas(buf, pagesize=(W, H))
            cv.setFillColor(colors.black)
            ink = painter.COLOR
            for ch, new, zy in jobs:
                c, r, size, base = ch
                centre = base - EM_CENTRE * size            # the character's centre stays where it was
                y = H - (centre + EM_CENTRE * new)          # reportlab: y grows upwards
                # the character and its zhuyin together sit where the character sat: centred on its old centre
                x = (r.x0 + r.x1) / 2 - ratio * new / 2
                rgb, bold = STYLE.get(id(ch), ((0, 0, 0), False))
                colour = colors.Color(*rgb)
                cv.setFont(MEDIUM if bold else REGULAR, new)
                cv.setFillColor(colour)
                cv.drawString(x, y, c)
                painter.COLOR = colour if rgb != (0, 0, 0) else ink   # the zhuyin in the character's colour
                painter.draw(cv, x, y, new, zy)
            painter.COLOR = ink
            cv.showPage()
            cv.save()
            overlay = fitz.open("pdf", buf.getvalue())
            q = out.new_page(width=W, height=H)
            q.show_pdf_page(q.rect, bg, 0)
            q.show_pdf_page(q.rect, overlay, 0)
            info["counts"].append(1)
        if not found_text:
            raise ScannedPdfError("這份 PDF 沒有可辨識的文字（可能是掃描檔或純圖片），目前不支援掃描檔")
    out.save(out_path, garbage=3, deflate=True)
    tick("write", len(selected), len(selected))
    return info
