"""Keep-the-page layout ("保留原頁"): every output page shows the original page as the background with its text removed,
and the text is written back with zhuyin where it used to be.

Annotated text is much bigger than the original (zhuyin makes every character about 1.76 times as wide and lines taller),
so each text block gets a region grown from its original box into the free space to its right and below it.
When a block still doesn't fit, the rest continues on an extra page that shows the same background, in the same region.
Text that the extractor doesn't understand (rotated text, arcs, bordered tables...) is left untouched on the background.
"""
import io
from collections import Counter
from dataclasses import dataclass
from typing import Callable, List

import fitz
from reportlab.lib import colors
from reportlab.pdfgen import canvas

from zhuyin.document_extractor import (ScannedPdfError, TextBlock, _align, _bordered_table_cells, _merge_char_blocks, _ordered_paragraphs,
                                       _text_blocks)
from zhuyin.pdf_service import clean_text, is_zhuyin_font, page_text
from zhuyin.layout import LINE_HEIGHT_ANNOTATED, LINE_HEIGHT_PLAIN, SIZE_RATIO_MAX, SIZE_RATIO_MIN, HEADING_MAX_PT, LayoutOptions, Typesetter
from zhuyin.page_selection import parse_page_selection
from zhuyin.zhuyin_painter import REGULAR, register_fonts

EDGE = 18.0           # keep text this far from the page edge (pt)
GAP = 6.0             # between a grown region and the next block
PAD = 4.0             # space kept around the written text inside its region
BACKING_ALPHA = 0.82  # white backing, only where the text lands on a dark or busy part of the picture
BUSY_DPI = 30         # resolution of the background sample used to decide that
LIGHT_MIN = 175       # mean grey level (0-255) under the text at or above which the background counts as light
CALM_MAX = 28         # standard deviation of the grey levels at or below which it counts as calm (no busy drawing)
INK_HEIGHT = 1.3          # height of a written line (character and zhuyin with its tone marks), in font sizes
TABLE_OBSTACLE_MAX = 0.4      # a bordered table bigger than this share of the page is taken for a frame, not a table to keep clear of
MIN_SHRUNK_PT = 10.0      # a block shrunk to stay in place is never set smaller than this (14 pt x 60% was unreadable)
SMALL_OVERFLOW_LINES = 3   # an overflow this small is pulled back by shrinking the block instead of adding a page


@dataclass
class _Block:
    tb: TextBlock
    region: fitz.Rect
    size: float
    lines: list = None


def _page_blocks(page, scan=None, grid: list = None) -> list:
    """Text blocks to rewrite, in reading order. On a landscape page with text on both halves (a spread) each half is
    handled on its own, so a line in the left column is never joined with one in the right column.
    scan: a scanned page's ScanLayout (zhuyin.scan_ocr): its white-paper lines are the text, its tables the tables.
    Returns ([(block, (x0, x1) of its half)], bboxes of the bordered tables, number of other regions left as they are).
    grid: a list that receives [(table bbox, [cell rects])] of the tables whose cells are known."""
    if scan is not None:
        from zhuyin.scan_ocr import text_dict
        raw = _text_blocks(page, text_dict(scan.lines))
        tables = [tuple(r) for r in scan.tables]
        found = [(tuple(t), list(cells)) for t, cells in scan.table_cells]
    else:
        raw = _text_blocks(page)
        found = _bordered_table_cells(page)
        tables = [bbox for bbox, _ in found]
    if grid is not None:
        grid.extend(found)
    inside = lambda t, r: r[0] <= (t.bbox[0] + t.bbox[2]) / 2 <= r[2] and r[1] <= (t.bbox[1] + t.bbox[3]) / 2 <= r[3]
    texts, fallback = _merge_char_blocks([t for t in raw if not any(inside(t, r) for r in tables)])
    kept = len(fallback) + sum(1 for t in texts if t.vertical or t.rotated) + (scan.kept_regions if scan is not None else 0)
    texts = [t for t in texts if not (t.vertical or t.rotated)]     # vertical text stays as it is: written across, it would not fit its narrow column
    W, H = page.rect.width, page.rect.height
    mid = W / 2
    cx = lambda t: (t.bbox[0] + t.bbox[2]) / 2
    halves = [(0.0, W)]
    if W > H and any(cx(t) < mid for t in texts) and any(cx(t) >= mid for t in texts):
        halves = [(0.0, mid), (mid, W)]
    out = []
    for x0, x1 in halves:
        mine = [t for t in texts if x0 <= cx(t) < x1 or (x1 == W and cx(t) >= x0)]
        ordered = _ordered_paragraphs(mine, x1 - x0)
        for t in ordered:
            t.align = _align(t, x0, x1, ordered)                  # a centred title grows on both sides (it was taken as left-aligned before)
            out.append((t, (x0, x1)))
    return out, tables, kept


def _grow(b: TextBlock, others: List[TextBlock], half: tuple, H: float, pictures: list = (), frames: list = (),
          scan: bool = False) -> fitz.Rect:
    """Grow the block's box to the right (to the edge of its half of the page, the next block or a picture beside it) and down
    (to the next block or picture below). A picture the text already sits on (a full-page illustration) is no obstacle.
    frames: thin outlines on a scan (a speech bubble, an answer box): text inside one stays inside it."""
    x0, y0, x1, y1 = b.bbox
    hx0, hx1 = half
    beside = lambda o: o.bbox[1] < y1 and o.bbox[3] > y0
    # a thin line beside the text (the blank after 「姓名：」) doesn't stop it growing to the right; only downwards
    pic_beside = [p for p in pictures if p.y0 < y1 and p.y1 > y0 and p.x0 >= x1 - 1 and not (scan and p.height <= 5)]
    right = min([o.bbox[0] - GAP for o in others if o is not b and beside(o) and o.bbox[0] >= x1 - 1] +
                [p.x0 - GAP for p in pic_beside] + [hx1 - EDGE])
    left = max([o.bbox[2] + GAP for o in others if o is not b and beside(o) and o.bbox[2] <= x0 + 1] + [hx0 + EDGE])
    centre = fitz.Point((x0 + x1) / 2, (y0 + y1) / 2)
    frame = min((f for f in frames if f.contains(centre)), key=lambda f: f.get_area(), default=None)
    if frame is not None:
        right, left = min(right, frame.x1 - GAP / 2), max(left, frame.x0 + GAP / 2)
    if b.column:                                  # a page with two text columns: stay inside this block's column
        if b.column[1] is not None:
            right = min(right, b.column[1] - GAP / 2)
        if b.column[0] is not None:
            left = max(left, b.column[0] + GAP / 2)
    if b.align == "center":                       # centred text grows on both sides
        cx = (x0 + x1) / 2
        half = min(cx - left, right - cx)
        x0, x1 = cx - half, cx + half
    else:
        x0, x1 = max(hx0 + EDGE, x0 - 2), right
    # (on a scan, the blank line on the label's own row 「座號：＿＿」 is beside it, not below it)
    # grow down until the next text below the *grown* width (so the region never runs into a block beside it lower down)
    below = lambda o: o.bbox[1] >= y1 - 1 and o.bbox[0] < x1 and o.bbox[2] > x0
    bottom = min([o.bbox[1] - GAP for o in others if o is not b and below(o)] +
                 [p.y0 - GAP for p in pictures if p.y0 >= y1 - 1 and p.x0 < x1 and p.x1 > x0
                  and not (scan and p.height <= 5 and p.y0 < y1 + 0.4 * (y1 - y0))] + [H - EDGE] +
                 ([frame.y1 - GAP / 2] if frame is not None else []))
    return fitz.Rect(x0, y0, max(x1, x0 + 40), max(bottom, y1))


def _chunks(ts, opts, text: str, size: float, region: fitz.Rect, text_below: bool = False) -> list:
    """Break the text into lines that fit the region's width, then into chunks that fit its height: [[(line, height), ...], ...]."""
    lines = ts._break_lines(ts._tokens(text, size), region.width - 2 * PAD, size)
    lh_ann = size * opts.line_height
    lh_plain = lh_ann * LINE_HEIGHT_PLAIN / LINE_HEIGHT_ANNOTATED
    cap = region.height - 2 * PAD
    chunks, used = [[]], 0.0
    if lines and text_below and size * INK_HEIGHT > cap + GAP:
        chunks.append([])            # not even one line fits above the text below it (it would be written over it): all of it moves on
    for ln in lines:
        h = lh_ann if any(t.kind == "han" for t in ln) else lh_plain
        if used + h > max(cap, lh_ann) and chunks[-1]:
            chunks.append([])
            used = 0.0
        chunks[-1].append((ln, h))
        used += h
    return chunks


def _free_bands(page, W: float, H: float, x0: float = 0.0, x1: float = None, tables: list = (), images: bool = True,
                pictures: list = None) -> list:
    """Vertical bands (y0, y1) of the column x0..x1 (default: the whole width) that no sizeable picture or bordered table covers
    (pictures narrower than a quarter of the column, or outside it, don't count; a table anywhere across the column does).
    pictures: the pictures to use instead of the page's images (a scan: the drawings found on it, not the scan itself)."""
    x1 = W if x1 is None else x1
    found = [tuple(r) for r in pictures] if pictures is not None else [i["bbox"] for i in page.get_image_info()]
    taken = sorted([(max(EDGE, r[1]), min(H - EDGE, r[3])) for r in (found if images else [])
                    if min(r[2], x1) - max(r[0], x0) >= (x1 - x0) * 0.25 and r[3] > r[1]] +
                   [(max(EDGE, t.y0), min(H - EDGE, t.y1)) for t in tables if min(t.x1, x1) > max(t.x0, x0)])
    free, y = [], EDGE
    for a, b in taken:
        if a > y:
            free.append((y, a - GAP))
        y = max(y, b + GAP)
    if y < H - EDGE:
        free.append((y, H - EDGE))
    return [(a, b) for a, b in free if b > a]


def _drawn_frames(page, tables: list = ()) -> List[fitz.Rect]:
    """Boxes drawn with lines on a PDF page (an illustration's placeholder, a dashed box around a caption): the text that runs
    on keeps clear of them like of a picture, and text inside one stays inside it. Lines that touch are one box; a box needs
    lines across and down, some size, and must not be a bordered table (those are handled as tables) or the page's frame."""
    W, H = page.rect.width, page.rect.height
    segs = []
    for d in page.get_drawings():
        r = fitz.Rect(d["rect"])
        if d.get("color") is None or r.width > 0.95 * W or r.height > 0.95 * H:
            continue                                     # fills only (a coloured background) or the page border
        segs.append(r)
    # (plain coordinates: a line is a rectangle with no height, which fitz counts as empty)
    touch = lambda a, b: a[0] - 2 <= b[2] and b[0] - 2 <= a[2] and a[1] - 2 <= b[3] and b[1] - 2 <= a[3]
    groups = []
    for r in segs:
        box = [r.x0, r.y0, r.x1, r.y1]
        g0 = [box, r.width >= 8 and r.height < 3, r.height >= 8 and r.width < 3]
        if r.width >= 8 and r.height >= 8:              # a rectangle drawn at once
            g0[1] = g0[2] = True
        for g in [g for g in groups if touch(g[0], box)]:
            a = g0[0]
            g0 = [[min(a[0], g[0][0]), min(a[1], g[0][1]), max(a[2], g[0][2]), max(a[3], g[0][3])], g0[1] or g[1], g0[2] or g[2]]
            groups.remove(g)
        groups.append(g0)
    groups = [[fitz.Rect(g[0]), g[1], g[2]] for g in groups]
    return [g[0] for g in groups if g[1] and g[2] and g[0].width >= 40 and g[0].height >= 15
            and g[0].get_area() < 0.8 * W * H and not any(fitz.Rect(t).intersects(g[0]) for t in tables)]


def _needs_backing(sample: fitz.Pixmap, rect: fitz.Rect) -> bool:
    """True when the background under rect (page coordinates) is dark or busy, judged on a small grey rendering."""
    k = BUSY_DPI / 72.0
    x0, x1 = max(0, int(rect.x0 * k)), min(sample.width, int(rect.x1 * k) + 1)
    y0, y1 = max(0, int(rect.y0 * k)), min(sample.height, int(rect.y1 * k) + 1)
    if x1 <= x0 or y1 <= y0:
        return False
    buf, w = sample.samples, sample.width
    vals = [buf[y * w + x] for y in range(y0, y1) for x in range(x0, x1)]
    mean = sum(vals) / len(vals)
    std = (sum((v - mean) ** 2 for v in vals) / len(vals)) ** 0.5
    return mean < LIGHT_MIN or std > CALM_MAX


TABLE_MIN_SCALE = 0.5      # text in a table cell may shrink to half its size to fit the cell; a cell that still can't take it stays


def _cell_texts(page, grid: list, scan=None) -> list:
    """The text of each cell of each table: [(table rect, [{"cell", "text", "size", "src", "rects", "paper"}])].
    src: where the text stood (its position in the cell is kept); rects: what to cover; paper: the colour around it (scans)."""
    zy_marks = []                                                # where text in a zhuyin font is: its cell stays as it is
    if scan is None:
        lines = []
        for b in page_text(page)["blocks"]:
            for l in b.get("lines", []):
                if abs(l["dir"][1]) > 0.05 or l["dir"][0] < 0:
                    continue                                     # rotated text stays as it is
                if any(is_zhuyin_font(sp.get("font", ""), readings=False) and sp["text"].strip() for sp in l["spans"]):
                    r = fitz.Rect(l["bbox"])
                    zy_marks.append(fitz.Point((r.x0 + r.x1) / 2, (r.y0 + r.y1) / 2))
                    continue
                text = "".join(sp["text"] for sp in l["spans"])
                if text.strip(" \u3000"):
                    lines.append((fitz.Rect(l["bbox"]), text, max(sp["size"] for sp in l["spans"]), None))
    else:
        from zhuyin.scan_ocr import GLYPH_HEIGHT
        lines = [(fitz.Rect(ln["bbox"]), ln["text"], ln["char_h"] / GLYPH_HEIGHT, paper) for ln, paper in scan.table_lines]
    centre = lambda r: fitz.Point((r.x0 + r.x1) / 2, (r.y0 + r.y1) / 2)
    out = []
    for trect, cells in grid:
        items = []
        for c in cells:
            cell = fitz.Rect(c)
            if any(cell.contains(p) for p in zy_marks):
                continue
            mine = sorted((l for l in lines if cell.contains(centre(l[0]))), key=lambda l: (round(l[0].y0 / 3), l[0].x0))
            text = clean_text("".join(t for _r, t, _s, _p in mine)).strip(" \u3000")
            if not text:
                continue
            src = fitz.Rect(mine[0][0])
            for r, *_ in mine[1:]:
                src |= r
            items.append({"cell": cell, "text": text, "size": max(sz for _r, _t, sz, _p in mine), "src": src,
                          "rects": [r for r, *_ in mine], "paper": mine[0][3]})
        out.append((fitz.Rect(trect), items))
    return out


def _fit_cell(ts, opts, text: str, size: float, cell: fitz.Rect):
    """The lines of text set in the cell at this size, or None when they don't fit: [(line, height)]."""
    inner = cell + (1.5, 1.5, -1.5, -1.5)
    lines = ts._break_lines(ts._tokens(text, size), inner.width - 2 * PAD, size)
    lh = size * opts.line_height
    hs = [lh if any(t.kind == "han" for t in ln) else lh * LINE_HEIGHT_PLAIN / LINE_HEIGHT_ANNOTATED for ln in lines]
    need = sum(hs[:-1]) + size * INK_HEIGHT + 2 * PAD
    if not lines or need > inner.height or max(sum(t.width for t in ln) for ln in lines) > inner.width - 2 * PAD + size:
        return None
    return list(zip(lines, hs))


def _dark(sample: fitz.Pixmap, rect: fitz.Rect) -> bool:
    """True when the background under rect is dark (black text on it could not be read)."""
    k = BUSY_DPI / 72.0
    x0, x1 = max(0, int(rect.x0 * k)), min(sample.width, int(rect.x1 * k) + 1)
    y0, y1 = max(0, int(rect.y0 * k)), min(sample.height, int(rect.y1 * k) + 1)
    vals = [sample.samples[y * sample.width + x] for y in range(y0, y1) for x in range(x0, x1)]
    return bool(vals) and sum(vals) / len(vals) < 110


def _line_text(ln) -> str:
    """The characters of the original text that a broken line holds (tokens keep the original characters)."""
    return "".join(t.text for t in ln)


def _background(doc: fitz.Document, n: int, blocks: List[TextBlock], erase: list = ()) -> fitz.Document:
    """The source page with the rewritten text removed (pictures and drawings kept).
    erase: (rect, colour) of text that is part of the picture (a scan): covered with the paper colour around it."""
    bg = fitz.open()
    bg.insert_pdf(doc, from_page=n, to_page=n)
    p = bg[0]
    for b in blocks:
        p.add_redact_annot(fitz.Rect(b.bbox), fill=False)
    p.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE, graphics=fitz.PDF_REDACT_LINE_ART_NONE)
    if erase:
        _cover(p, erase)
    return bg


PATCH_DPI = 100


def _cover(page, erase: list) -> None:
    """Cover text that is part of a scan: each rect is filled with what lies just above and just below it, blended from top
    to bottom (yellowed paper and uneven light change colour across a page; one flat colour would show as a box).
    The patches are put on one transparent layer, inserted once: an image inserted on its own makes PyMuPDF look at every
    image already on the page, so a scanned test with two thousand characters took a minute and a half (2026-12-29)."""
    from PIL import Image, ImageChops
    k = PATCH_DPI / 72.0
    pix = page.get_pixmap(dpi=PATCH_DPI, alpha=False)
    im = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    layer, used = None, None
    for rect, colour in erase:
        x0, x1 = max(0, int(rect.x0 * k)), min(im.width, int(rect.x1 * k) + 1)
        y0, y1 = max(0, int(rect.y0 * k)), min(im.height, int(rect.y1 * k) + 1)
        if x1 - x0 < 2 or y1 - y0 < 2:
            continue

        def edge(rows):                        # per column the lightest of a few rows: the paper, not the ink of a neighbour
            rows = [r for r in rows if 0 <= r < im.height]
            if not rows:
                return None
            strips = [im.crop((x0, r, x1, r + 1)) for r in rows]
            out = strips[0]
            for st in strips[1:]:
                out = ImageChops.lighter(out, st)
            return out

        def side(cols):                        # the same beside the rect: per row the lightest of a few columns
            cols = [c for c in cols if 0 <= c < im.width]
            if not cols:
                return None
            strips = [im.crop((c, y0, c + 1, y1)) for c in cols]
            out = strips[0]
            for st in strips[1:]:
                out = ImageChops.lighter(out, st)
            return out

        def light(*parts):                     # the darkest point: one stroke of a neighbour is enough to streak a patch
            parts = [q.convert("L").getextrema()[0] for q in parts if q is not None]
            return min(parts) if parts else 0
        w, h = x1 - x0, y1 - y0
        flat = Image.new("RGB", (w, 1), tuple(int(v * 255) for v in colour))
        top, bottom = edge(range(y0 - 4, y0 - 1)), edge(range(y1 + 1, y1 + 4))
        left, right = side(range(x0 - 4, x0 - 1)), side(range(x1 + 1, x1 + 4))
        if (left or right) and light(left, right) > light(top, bottom) + 40:
            # what lies beside it is clearly the lighter: in vertical text the characters above and below are ink, the
            # paper is between the columns (2026-12-31: every character of a vertical answer key left a dark smudge)
            left, right = left or right, right or left
            mask = Image.linear_gradient("L").rotate(90, expand=True).resize((w, h))   # dark at the left
            patch = Image.composite(right.resize((w, h)), left.resize((w, h)), mask)
        else:
            top, bottom = top or bottom or flat, bottom or top or flat
            mask = Image.linear_gradient("L").resize((w, h))
            patch = Image.composite(bottom.resize((w, h)), top.resize((w, h)), mask)
        if layer is None:
            # transparent, but with the page's own colours: where the picture is smoothed at a patch's edge it blends
            # with them (transparent black there left a grey outline round every patch)
            layer = im.convert("RGBA")
            layer.putalpha(0)
            used = [im.width, im.height, 0, 0]
        layer.paste(patch.convert("RGBA"), (x0, y0))
        used = [min(used[0], x0), min(used[1], y0), max(used[2], x1), max(used[3], y1)]
    if layer is None:
        return
    part = layer.crop(tuple(used))                         # only the part of the page with patches on it
    # colours and mask go in apart: given one picture with transparency, PyMuPDF makes the transparent part black, and
    # the smoothing at each patch's edge then showed as a grey outline
    rgb, mask = io.BytesIO(), io.BytesIO()
    part.convert("RGB").save(rgb, "JPEG", quality=90)
    part.getchannel("A").save(mask, "PNG")
    page.insert_image(fitz.Rect(used[0] / k, used[1] / k, used[2] / k, used[3] / k), stream=rgb.getvalue(),
                      mask=mask.getvalue(), overlay=True)


def _looks_blank(page) -> bool:
    """True when the page shows (almost) nothing: checked on a tiny rendering, so vector drawings count as content too."""
    pix = page.get_pixmap(dpi=12, colorspace=fitz.csGRAY, alpha=False)
    dark = sum(1 for v in pix.samples if v < 235)
    return dark <= max(1, len(pix.samples) // 200)


def render_keep_page(path: str, pages: str, painter, annotate: Callable[[str], List[dict]], out_path: str,
                     options: LayoutOptions = None, progress: Callable = None, scans: dict = None) -> dict:
    """Returns counts (output pages per kept source page), selected, total_pages, first_text, tables, regions,
    image_only (pages with pictures but no text, copied as they are) and blank (pages with neither, left out).
    Raises ScannedPdfError when none of the selected pages has text.
    progress(stage, done, total), if given, is told how far the work is: stage "read" (finding the text), then "write".
    scans: {page number: recognised lines} for scanned pages (zhuyin.scan_ocr); their text on white paper is covered
    and written back with zhuyin, the rest of the scan (pictures, tables, text on pictures) stays as it is."""
    tick = progress or (lambda *a: None)
    register_fonts()
    opts = options or LayoutOptions()
    ts = Typesetter(painter, annotate, opts)
    out = fitz.open()
    counts = []
    info = {"tables": 0, "regions": 0, "image_only": [], "blank": [], "first_text": ""}
    with fitz.open(path) as doc:
        selected = parse_page_selection(pages, len(doc))
        info.update(selected=selected, total_pages=len(doc))
        all_sizes = []
        per_page, tables_on, kept_on, scan_on, cells_on = {}, {}, {}, {}, {}
        table_sizes = []                                 # the body size comes from the text outside tables (theirs is often smaller)
        for k, no in enumerate(selected):
            tick("read", k, len(selected))
            if scans and no in scans:
                from zhuyin.scan_ocr import analyse_scan
                scan_on[no] = analyse_scan(doc[no - 1], scans[no])
            grid = []
            blocks, tables, n_kept = _page_blocks(doc[no - 1], scan_on.get(no), grid)
            # a table is kept as it is, so text must not be written over it; a "table" that overlaps text we rewrite, or covers
            # much of the page, is a frame find_tables mistook for one (a slide's border, a box around the page) and is no obstacle
            per_page[no] = blocks
            kept_on[no] = len(tables) + n_kept           # tables and regions left as they are: such a page is not "only a picture"
            area = doc[no - 1].rect.width * doc[no - 1].rect.height
            # (a table found on a scan is a real one, its text already left out: a tilted scan may make it touch a line below)
            tables_on[no] = [fitz.Rect(r) for r in tables if fitz.Rect(r).get_area() <= TABLE_OBSTACLE_MAX * area
                             and (no in scan_on or not any(fitz.Rect(r).intersects(fitz.Rect(t.bbox)) for t, _ in blocks))]
            # the text in the cells of the tables (those that are real tables, not frames): written back in its cell
            real = [g for g in grid if any(fitz.Rect(g[0]) == r for r in tables_on[no])]
            cells_on[no] = _cell_texts(doc[no - 1], real, scan_on.get(no))
            info["tables"] += len(tables) - len(real)    # tables whose cells are written into are counted below, if a cell is left
            info["regions"] += n_kept
            all_sizes += [b.size for b, _ in blocks for _ in range(max(1, len(b.text)))]
            table_sizes += [it["size"] for _t, items in cells_on[no] for it in items for _ in range(len(it["text"]))]
            if blocks and not info["first_text"]:
                info["first_text"] = blocks[0][0].text
            elif not info["first_text"] and any(items for _t, items in cells_on[no]):
                info["first_text"] = next(it["text"] for _t, items in cells_on[no] for it in items)
        all_sizes = all_sizes or table_sizes
        if not all_sizes:
            raise ScannedPdfError("這份 PDF 沒有可辨識的文字（可能是掃描檔或純圖片），目前不支援掃描檔")
        body = sorted(all_sizes)[len(all_sizes) // 2]

        tick("read", len(selected), len(selected))
        for k, no in enumerate(selected):
            tick("write", k, len(selected))
            page = doc[no - 1]
            W, H = page.rect.width, page.rect.height
            placed = per_page[no]
            texts = [t for t, _ in placed]
            if not texts and not any(items for _t, items in cells_on[no]):   # nothing to annotate: copied as it is / left out
                if not _looks_blank(page):
                    out.insert_pdf(doc, from_page=no - 1, to_page=no - 1)
                    if not kept_on[no]:                  # a page of tables is reported as tables, not as a picture
                        info["image_only"].append(no)
                    counts.append(1)
                else:
                    info["blank"].append(no)
                    counts.append(0)
                continue
            scan = scan_on.get(no)
            if scan is not None:                         # a scan is one big picture: what counts are the drawings found on it
                pictures = [r for r in scan.obstacles if r.get_area() >= 0.002 * W * H or max(r.width, r.height) >= 20]
                pictures += scan.frames                  # a frame keeps the text outside it out (the text inside stays inside)
            else:
                pictures = [fitz.Rect(i["bbox"]) for i in page.get_image_info()
                            if (i["bbox"][2] - i["bbox"][0]) * (i["bbox"][3] - i["bbox"][1]) >= 0.02 * W * H]
            scan_pics = list(pictures) if scan is not None else None
            drawn = _drawn_frames(page, tables_on[no]) if scan is None else []
            if drawn:                                    # boxes drawn with lines: the flow keeps clear of them too
                pictures += drawn
                scan_pics = [fitz.Rect(i["bbox"]) for i in page.get_image_info()] + drawn
            if scan is not None and scan.picture_page:
                # a picture book's page: like a PDF whose illustration is one big picture, the text is written on it (with
                # the backing where needed) rather than keeping clear of every cloud and tree it contains
                pictures, scan_pics = [fitz.Rect(page.rect)] + list(scan.frames), None
            pictures += tables_on[no]                    # a bordered table stays as it is on the page: text must not be written over it
            # Same numbers as the re-laid-out edition: the body text is set at the chosen size, headings and small print keep their proportion
            blocks = []
            for t, half in placed:
                ratio = min(SIZE_RATIO_MAX, max(SIZE_RATIO_MIN, t.size / body))
                size = opts.body_pt * ratio
                if ratio > 1:
                    size = min(size, max(opts.body_pt, HEADING_MAX_PT))
                blocks.append(_Block(t, _grow(t, texts, half, H, pictures, scan.frames if scan is not None else drawn, scan is not None), size))

            # 1. In place: blocks keep their spot until the first one that doesn't fit its region (after shrinking a little)
            per_out = [[]]                                   # per output page: boxes (x0, y_top, width, lines, size, align, full_width)
            rest = []                                        # text that continues in the flow, in reading order: (text, size, align)
            flow_top = None
            in_place = []                                    # (block, its box on the first output page)
            def chunks_at(b, size):
                return _chunks(ts, opts, b.tb.text, size, b.region, b.region.y1 < H - EDGE - 0.5)

            def fit_factor(b):
                """How much the block must shrink to stay in place: 1 when it fits, None when it can't."""
                chunks = chunks_at(b, b.size)
                if len(chunks) == 1:
                    return 1.0
                # only a few lines too many (even when not one line fits above the text below): shrink a little (down to 75%)
                if sum(len(c) for c in chunks[1:]) <= SMALL_OVERFLOW_LINES:
                    # (a scanned worksheet is set tight around its own small print: there it may shrink to 60%)
                    for f in (0.95, 0.9, 0.85, 0.8, 0.75) + ((0.7, 0.65, 0.6) if scan is not None else ()):
                        if b.size * f < MIN_SHRUNK_PT and b.size >= 0.95 * opts.body_pt:   # body text never smaller than this:
                            break                                                           # it runs on instead (small print may)
                        if len(chunks_at(b, b.size * f)) == 1:
                            return f
                return None
            # when most blocks of one size had to shrink, by different amounts (the items of a tightly set list), they all
            # take the smallest of those sizes, so they don't come out at 14.4, 15.3 and 16.2 pt next to each other (one
            # tight block among roomy ones shrinks alone, as before)
            factors = [fit_factor(b) for b in blocks]
            least, count, shrunk = {}, Counter(), Counter()
            for b, f in zip(blocks, factors):
                count[round(b.size, 1)] += 1
                if f is not None and f < 1:
                    least[round(b.size, 1)] = min(f, least.get(round(b.size, 1), 1.0))
                    shrunk[round(b.size, 1)] += 1
            least = {k: v for k, v in least.items() if shrunk[k] >= 2 and shrunk[k] >= 0.5 * count[k]}
            for i, b in enumerate(blocks):
                f, g = factors[i], least.get(round(b.size, 1))
                if f is not None and g is not None and g < f and len(chunks_at(b, b.size * g)) == 1:
                    f = g
                if f is not None and f < 1:
                    b.size *= f
                chunks = chunks_at(b, b.size)
                per_out[0].append((b.region.x0, b.region.y0, b.region.width, chunks[0], b.size, b.tb.align, False))
                in_place.append((b, per_out[0][-1]))
                if len(chunks) > 1:
                    left_over = "".join(_line_text(ln) for ch in chunks[1:] for ln, _ in ch)
                    rest = [(left_over, b.size, "left")] + [(o.tb.text, o.size, o.tb.align) for o in blocks[i + 1:]]
                    # (its own lines run on at their line pitch: no paragraph gap inside the paragraph)
                    flow_top = b.region.y0 + sum(h for _, h in chunks[0])
                    flow_x = b.region.x0
                    break

            # 2. Flow: the rest runs on in reading order in one column over the same background, in the vertical bands that no
            #    picture occupies (first below the last text in place, then on extra pages). A page that is all picture (no band
            #    tall enough) gets the text on top of the picture.
            def flow(per_out, aligned):
                per_out = [list(p) for p in per_out]
                # columns: the two halves of a spread, the two text columns of the page, otherwise the whole width
                spread = len({half for _, half in placed}) > 1
                gutter = next((c for t in texts if t.column for c in t.column if c is not None), None)
                if spread:
                    cols, split = [(EDGE, W / 2 - EDGE), (W / 2 + EDGE, W - EDGE)], W / 2
                elif gutter:
                    cols, split = [(EDGE, gutter - GAP / 2), (gutter + GAP / 2, W - EDGE)], gutter
                else:
                    cols, split = [(EDGE, W - EDGE)], None
                # each column starts where the page's own left-aligned text starts (its left margin), so the lines that run on
                # line up with the text left in place instead of reaching further out to the page edge (centred text keeps the
                # whole column, so it stays centred)
                def text_left(x0, x1):
                    xs = [t.bbox[0] for t, _ in placed if t.align == "left" and x0 - 1 <= (t.bbox[0] + t.bbox[2]) / 2 <= x1 + 1]
                    return max(x0, min(xs)) if xs and min(xs) < x1 - 0.3 * (x1 - x0) else x0
                if aligned:
                    cols = [(text_left(x0, x1), x1) for x0, x1 in cols]
                col_top = min((t.bbox[1] for t in texts if t.column), default=EDGE)     # below a title that spans both columns
                min_band = 2.5 * opts.body_pt * opts.line_height

                def bands(x0, x1):
                    free = _free_bands(page, W, H, x0, x1, tables_on[no], pictures=scan_pics)
                    tall = [(a, b) for a, b in free if b - a >= min_band]
                    if tall and sum(b - a for a, b in free) >= 0.4 * (H - 2 * EDGE):
                        return tall
                    # (nearly) all picture, or no band tall enough: write on top of the pictures, but never on a bordered table
                    hard = _free_bands(page, W, H, x0, x1, tables_on[no], images=False, pictures=scan_pics)
                    for need in (min_band, opts.body_pt * opts.line_height + 2 * PAD):
                        ok = [(a, b) for a, b in hard if b - a >= need]
                        if ok:
                            return ok
                    return [(EDGE, H - EDGE)]

                more_areas = [(x0, x1, a, b) for x0, x1 in cols for a, b in bands(x0, x1)]
                # first page: what lies below the last text in place (in the column where the flow starts), then the later columns
                start_col = 1 if split is not None and flow_x >= split else 0
                first_areas = []
                for ci, (x0, x1) in enumerate(cols):
                    if ci < start_col:
                        continue
                    for a, b in bands(x0, x1):
                        top = max(a, flow_top) if ci == start_col else (max(a, col_top) if gutter else a)
                        if b - top >= min_band:
                            first_areas.append((x0, x1, top, b))
                areas = first_areas
                if not areas:
                    per_out.append([])
                    areas = list(more_areas)
                ai = 0
                y = areas[0][2]

                def next_area():
                    nonlocal ai, areas, y
                    ai += 1
                    if ai >= len(areas):
                        per_out.append([])
                        areas, ai = list(more_areas), 0
                    y = areas[ai][2]

                for text, size, align in rest:
                    cur, cur_top, done = [], y, 0
                    toks = ts._tokens(text, size)
                    x0, x1 = areas[ai][0], areas[ai][1]
                    lines = ts._break_lines(toks, x1 - x0 - 2 * PAD, size)
                    lh = size * opts.line_height
                    for ln in lines:
                        h = lh if any(t.kind == "han" for t in ln) else lh * LINE_HEIGHT_PLAIN / LINE_HEIGHT_ANNOTATED
                        if y + h + 2 * PAD > areas[ai][3]:
                            if cur:
                                per_out[-1].append((areas[ai][0], cur_top, areas[ai][1] - areas[ai][0], cur, size, align, True))
                            next_area()
                            cur, cur_top = [], y
                        cur.append((ln, h))
                        y += h
                    if cur:
                        per_out[-1].append((areas[ai][0], cur_top, areas[ai][1] - areas[ai][0], cur, size, align, True))
                    y += 2 * PAD + GAP
                if not per_out[-1]:
                    per_out.pop()
                return per_out

            if rest:
                # lines that run on line up with the text in place when that costs no extra page; otherwise they may use the
                # page's full width as before (a page with one or two lines on it looks worse than a slightly wider margin)
                lined_up, wide = flow(per_out, True), flow(per_out, False)
                per_out = lined_up if len(lined_up) <= len(wide) else wide
            n_out = len(per_out)

            erase = []
            if scan is not None:                         # the scanned text that is written back: covered with the paper colour
                for i, ln in enumerate(scan.lines):
                    c = fitz.Point((ln["bbox"][0] + ln["bbox"][2]) / 2, (ln["bbox"][1] + ln["bbox"][3]) / 2)
                    if any((fitz.Rect(t.bbox) + (-1, -1, 1, 1)).contains(c) for t in texts):
                        reach = ln.get("reach", 0) * ln["char_h"] * 1.1     # a closing quote the service missed, still on the scan
                        erase.append((fitz.Rect(ln["bbox"]) + (-1.5, -1.5, 1.5 + reach, 1.5), scan.paper[i]))
                        erase += [(fitz.Rect(r), scan.paper[i]) for r in ln.get("cover", [])]   # its blank's line, marks not read
            # a label's blank (「姓名：＿＿＿」) follows the label: the old line, at the foot of the small original label, would
            # cross the bigger label written back; it is covered and drawn again from the new label's end, at its foot
            blanks = []
            if scan is not None:
                thin = [r for r in scan.obstacles if r.height <= 5 and r.width >= 12]
                for b, (bx0, by0, _w, lines, size, align, _full) in in_place:
                    if len(lines) != 1 or align == "center":
                        continue
                    x0b, y0b, x1b, y1b = b.tb.bbox
                    hh = y1b - y0b
                    for r in thin:
                        if x1b - 3 <= r.x0 <= x1b + 1.5 * hh and y0b + 0.4 * hh <= (r.y0 + r.y1) / 2 <= y1b + 0.6 * hh:
                            paper = next((scan.paper[i] for i, ln in enumerate(scan.lines)
                                          if fitz.Rect(b.tb.bbox).contains(fitz.Point((ln["bbox"][0] + ln["bbox"][2]) / 2,
                                                                                      (ln["bbox"][1] + ln["bbox"][3]) / 2))), (1, 1, 1))
                            erase.append((fitz.Rect(x1b - 1, r.y0 - 1.5, r.x1 + 1, r.y1 + 1.5), paper))
                            end = bx0 + PAD + sum(t.width for t in lines[0][0])
                            foot = by0 + PAD + size * 1.1 + 0.3 * size
                            # about as long as it was, but never into the next label on the row or past the page's margin
                            nxt = min([e[0] for _b, e in in_place if e[0] > bx0 + 1 and abs(e[1] - by0) < hh] + [W - EDGE])
                            xe = min(max(r.x1, end + 4 + 0.9 * (r.x1 - x1b)), nxt - 8)
                            if end + 10 < xe:
                                blanks.append((end + 4, foot, xe))
            # the text of the tables' cells, written back in its cell: one size for a table where it can (the biggest at which
            # every cell takes its text, down to half), else cell by cell; a cell that can't take its text stays as it is
            covered = []
            in_cells = {}                                # boxes written in table cells: id -> the cell
            for trect, items in cells_on[no]:
                if not items:
                    continue
                base = []
                for it in items:
                    ratio = min(SIZE_RATIO_MAX, max(SIZE_RATIO_MIN, it["size"] / body))
                    base.append(min(opts.body_pt * ratio, max(opts.body_pt, HEADING_MAX_PT)) if ratio > 1 else opts.body_pt * ratio)
                scales = [1 - 0.05 * i for i in range(int((1 - TABLE_MIN_SCALE) / 0.05) + 1)]
                common = next((f for f in scales if all(_fit_cell(ts, opts, it["text"], b0 * f, it["cell"]) for it, b0 in zip(items, base))), None)
                left_out = False
                for it, b0 in zip(items, base):
                    fs = [common] if common else scales
                    got = next(((b0 * f, _fit_cell(ts, opts, it["text"], b0 * f, it["cell"])) for f in fs
                                if _fit_cell(ts, opts, it["text"], b0 * f, it["cell"])), None)
                    if got is None:
                        left_out = True                  # too much for its cell even at half size: stays as it is
                        continue
                    size, lines = got
                    cell, src = it["cell"], it["src"]
                    inner = cell + (1.5, 1.5, -1.5, -1.5)
                    widths = [sum(t.width for t in ln) for ln, _ in lines]
                    tall = sum(h for _, h in lines[:-1]) + size * INK_HEIGHT
                    # where it stood: centred in its cell stays centred; otherwise it starts where it started
                    centred = abs((src.x0 + src.x1) / 2 - (cell.x0 + cell.x1) / 2) < 0.15 * cell.width
                    top = min(max((src.y0 + src.y1) / 2 - tall / 2, inner.y0 + PAD), inner.y1 - PAD - tall)
                    if centred:
                        per_out[0].append((inner.x0, top - PAD, inner.width, lines, size, "center", False))
                    else:
                        x0 = min(max(src.x0 - PAD, inner.x0), inner.x1 - max(widths) - 2 * PAD)
                        per_out[0].append((x0, top - PAD, inner.width, lines, size, "left", False))
                    in_cells[id(per_out[0][-1])] = inner
                    covered += [(r, it["paper"]) for r in it["rects"]]
                if left_out:
                    info["tables"] += 1
            if scan is not None:
                erase += [(fitz.Rect(r) + (-1.5, -1.5, 1.5, 1.5), paper or (1, 1, 1)) for r, paper in covered]
            else:
                texts = texts + [TextBlock(text="", size=0, bbox=tuple(r)) for r, _p in covered]
            bg = _background(doc, no - 1, texts, erase)
            sample = bg[0].get_pixmap(dpi=BUSY_DPI, colorspace=fitz.csGRAY, alpha=False)
            buf = io.BytesIO()
            c = canvas.Canvas(buf, pagesize=(W, H))
            for k in range(n_out):
                for entry in per_out[k]:
                    x0, y0, avail_w, lines, size, align, full = entry
                    if not lines:
                        continue
                    widths = [sum(t.width for t in ln) for ln, _ in lines]
                    box_w = avail_w if full else max(widths) + 2 * PAD
                    bx = x0 + (avail_w - box_w) / 2 if align == "center" else x0
                    top = H - y0                     # reportlab: y grows upwards
                    box_h = sum(h for _, h in lines) + 2 * PAD - size * 0.25
                    # Backing only where the text lands on a dark or busy part of the background (author's choice 2026-12-25);
                    # on a light, calm part (sky, wall, margin) the text sits straight on the page like the original text did
                    # (on a scan the text may have stood on a dark band: black text there always gets the backing)
                    under = fitz.Rect(bx, y0, bx + box_w, y0 + box_h)
                    cell = in_cells.get(id(entry))
                    if cell is not None:
                        # in a table cell the grid lines next to the text are no reason for a backing (it would cover them);
                        # only a dark cell gets one
                        back = _dark(sample, cell + (2, 2, -2, -2))
                    else:
                        back = _needs_backing(sample, under) and (opts.backing or (scan is not None and _dark(sample, under)))
                    if back:
                        c.setFillColor(colors.white)
                        c.setFillAlpha(BACKING_ALPHA)
                        c.roundRect(bx, top - box_h, box_w, box_h, 6, stroke=0, fill=1)
                        c.setFillAlpha(1)
                    yy = top - PAD
                    for (ln, h), w in zip(lines, widths):
                        x = bx + PAD + ((box_w - 2 * PAD - w) / 2 if align == "center" else 0)
                        base = yy - size * 1.1
                        for t in ln:
                            c.setFont(REGULAR, size)
                            c.setFillColor(colors.black)
                            if t.kind == "han":
                                c.drawString(x, base, t.text)
                                painter.draw(c, x, base, size, t.zy)
                            elif t.kind != "space":
                                c.drawString(x, base, t.text)
                            x += t.width
                        yy -= h
                if k == 0 and scan is not None:
                    # a fill-in template (「＿＿愈＿＿」) stays as it is, sitting on its line; its characters get their zhuyin
                    # beside them, at their own size (author's request 2026-12-27)
                    from zhuyin.scan_ocr import GLYPH_HEIGHT, HAN as HAN_CHAR
                    for tl in scan.templates:
                        readings = [r for r in annotate(tl["text"]) if HAN_CHAR.match(r["char"])]
                        boxes = [b for ch, b in tl["chars"] if HAN_CHAR.match(ch)]
                        for r, b in zip(readings, boxes):
                            if not r.get("zy") or b is None:
                                continue
                            size = (b[3] - b[1]) / GLYPH_HEIGHT
                            centre = H - (b[1] + b[3]) / 2           # reportlab: y grows upwards
                            painter.draw(c, b[0] - 0.05 * size, centre - 0.38 * size, size, r["zy"])
                if k == 0:
                    for xs, foot, xe in blanks:
                        c.setStrokeColor(colors.Color(0.35, 0.35, 0.35))
                        c.setLineWidth(0.8)
                        c.line(xs, H - foot, xe, H - foot)
                c.showPage()
            c.save()
            overlay = fitz.open("pdf", buf.getvalue())
            for k in range(n_out):
                p = out.new_page(width=W, height=H)
                p.show_pdf_page(p.rect, bg, 0)
                p.show_pdf_page(p.rect, overlay, k)
            counts.append(n_out)
    out.save(out_path, garbage=3, deflate=True)
    tick("write", len(info["selected"]), len(info["selected"]))
    info["counts"] = counts
    return info
