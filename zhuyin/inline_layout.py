"""Layout 字旁注音 (prototype, 2026-12-28): every character stays where it is on the page.

Each Chinese character is made smaller inside its own place on the line, and its zhuyin goes into the room that frees up
on its right. Nothing moves: brackets, blanks, answer lines, tables, numbers and pictures stay exactly where they were, so a
worksheet or a test cannot come apart. The cost is size: a character keeps about 60% of its height.
Only the Chinese characters are covered and drawn again; punctuation, digits and Latin letters are left as they are.
"""
import io
import os
import statistics
from typing import Callable, Dict, List

import fitz
from reportlab.lib import colors
from reportlab.pdfgen import canvas

from zhuyin.document_extractor import ScannedPdfError
from zhuyin.overlay_layout import _cover, _looks_blank
from zhuyin.page_selection import parse_page_selection
from zhuyin.pdf_service import is_zhuyin_font, page_text
from zhuyin.zhuyin_painter import MEDIUM, REGULAR, register_fonts

import re

HAN = re.compile(r"[㐀-鿿\U00020000-\U0002ffff]")
ZY = re.compile(r"[ㄅ-ㄩ]")
EM_CENTRE = 0.38      # the centre of a character's box above its baseline, in font sizes (Noto; most CJK fonts are close)
MIN_SCALE = 0.45      # a character is never made smaller than this share of its size
MIN_ZY_PT = 2.5       # the zhuyin is brought up towards this only with room the character leaves free: the character
CHAR_KEEP = 1.0       # keeps its whole size (author's choice 2026-12-28: the character comes first, the zhuyin helps;
                      # a 3.5 pt floor shrank a test's characters to 5 pt, and even 90% looked smaller than before)
ZY_COLUMN = 1.75      # the width of a zhuyin column (with its tone) in zhuyin sizes
# drawn again at the same scale as the characters (so a line keeps one proportion), except the marks of a blank to fill in:
# made smaller they would no longer join into a line, nor sit where the answer goes
LEAVE = set("＿_﹍﹏‾—─━－–-") | {" ", "\u3000"}
# brackets and quotes: one lying flat (much wider than tall) is drawn in its vertical form (︵ ︶ ﹁ ﹂), which the service and
# the text layer give as the ordinary one; drawn again it came out standing up (2026-12-31, a vertical answer key)
FLAT_MARKS = set("（）()「」『』【】〈〉《》〔〕［］[]｛｝{}︵︶﹁﹂﹃﹄︹︺︻︼︿﹀︽︾")


def _lying_flat(c: str, r) -> bool:
    return c in FLAT_MARKS and r.width > 1.8 * r.height
_INK: Dict[str, tuple] = {}


def _ink(c: str) -> tuple:
    """Where a glyph's ink lies, in font sizes from its origin on the baseline (y down): (x0, y0, x1, y1)."""
    if c not in _INK:
        import os
        doc = fitz.open()
        p = doc.new_page(width=300, height=300)
        p.insert_text((100, 200), c, fontsize=100,
                      fontfile=os.path.join(os.path.dirname(os.path.abspath(__file__)), "fonts", "NotoSansTC-Regular.ttf"), fontname="N")
        pix = p.get_pixmap(dpi=72, colorspace=fitz.csGRAY, alpha=False)
        xs, ys = [], []
        smp, w = pix.samples, pix.width
        for y in range(pix.height):
            row = smp[y * w:(y + 1) * w]
            for x in range(w):
                if row[x] < 128:
                    xs.append(x); ys.append(y)
        _INK[c] = ((min(xs) - 100) / 100, (min(ys) - 200) / 100, (max(xs) + 1 - 100) / 100, (max(ys) + 1 - 200) / 100) if xs else (0, -0.5, 0.5, 0)
    return _INK[c]


STYLE: Dict[int, tuple] = {}   # id of a character's tuple -> (its colour 0-1 RGB, bold); filled while a page is read


def _pdf_groups(page, skip: dict = None) -> List[List[list]]:
    """Paragraphs of the page's horizontal text: [[line, ...], ...], a line being [(char, rect, size, baseline y), ...].
    skip: counts paragraphs left out because they already carry zhuyin (for the log when a file gets none)."""
    groups = []
    for b in page_text(page, "rawdict")["blocks"]:
        if b.get("type") != 0:
            continue
        lines = []
        for ln in b["lines"]:
            ALL.extend(fitz.Rect(ch["bbox"]) for s in ln["spans"] for ch in s["chars"] if ch["c"].strip())
            if abs(ln["dir"][0] - 1) > 0.01 or abs(ln["dir"][1]) > 0.01:
                continue                                  # rotated text stays as it is
            sizes = [sp["size"] for sp in ln["spans"] if sp["text"].strip()] if "text" in (ln["spans"] or [{}])[0] else \
                    [sp["size"] for sp in ln["spans"] if any(ch["c"].strip() for ch in sp["chars"])]
            if sizes and ln["bbox"][3] - ln["bbox"][1] < 0.45 * max(sizes):
                continue                                  # squashed flat (a table set 6 pt high at 24 pt): stays as it is
            chars = []
            for s in ln["spans"]:
                if is_zhuyin_font(s.get("font", "")):
                    if skip is not None and s["chars"]:
                        skip["zhuyin"] += 1
                    KEEP.extend(fitz.Rect(ch["bbox"]) for ch in s["chars"] if ch["c"].strip())
                    continue                                  # already zhuyin, or a 國字注音 question: stays as it is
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
        elif lines and skip is not None:
            skip["zhuyin"] += 1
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
            key = (ln["block"], ln["para"], id(ln) if paper is None else 0)
            paras.setdefault(key, []).append(chars)
            MARKS.setdefault(key, []).extend(_unread_marks(ln))
            for ch in chars:
                paper_of[id(ch)] = paper
    keys = list(paras)
    return [paras[k] for k in keys], paper_of, [MARKS.get(k, []) for k in keys]


MARKS: Dict[tuple, list] = {}
KEEP: List[fitz.Rect] = []      # boxes of characters set in a zhuyin font on the page being read: never erased
ALL: List[fitz.Rect] = []       # boxes of every character on the page being read (rotated text too): those not drawn again
                                # must not be touched when the characters drawn again are taken away


def _unread_marks(ln: dict) -> list:
    """Marks of the line the service did not read (a 「）。」 left out, a closing quote missed): they can't be drawn again as
    text, so their piece of the scan is made smaller in its place instead. A blank's line is no such mark."""
    h = ln["char_h"]
    # (a piece with no width, or a reversed one, can't be cut out: a scanned test crashed on one, 2026-12-29)
    out = [fitz.Rect(r) for r in ln.get("cover", []) if fitz.Rect(r).height > 4 and 0.5 < fitz.Rect(r).width < 3 * h]
    if ln.get("reach"):
        x1 = ln["bbox"][2]
        out.append(fitz.Rect(x1, ln["bbox"][1] - 1, x1 + ln["reach"] * h * 1.1, ln["bbox"][3] + 1))
    return out


def _on_han_row(lines, rows) -> bool:
    """Every line of the paragraph sits on a row of Chinese text (its middle between that row's top and bottom)."""
    for ln in lines:
        mid = (min(r.y0 for _c, r, *_ in ln) + max(r.y1 for _c, r, *_ in ln)) / 2
        if not any(y0 <= mid <= y1 for y0, y1 in rows):
            return False
    return True


def _coloured_ink(page, groups) -> set:
    """Characters of a scan written in coloured ink: their dark pixels are mostly far from grey (red, blue pen)."""
    pix = page.get_pixmap(dpi=72, alpha=False)
    w, h, sm = pix.width, pix.height, pix.samples
    out = set()
    for lines in groups:
        for ln in lines:
            for ch in ln:
                r = ch[1]
                x0, y0, x1, y1 = max(0, int(r.x0)), max(0, int(r.y0)), min(w, int(r.x1) + 1), min(h, int(r.y1) + 1)
                n = chroma = 0
                for y in range(y0, y1):
                    row = y * w * 3
                    for x in range(x0, x1):
                        R, G, B = sm[row + 3 * x], sm[row + 3 * x + 1], sm[row + 3 * x + 2]
                        if 0.3 * R + 0.59 * G + 0.11 * B < 170:
                            n += 1
                            chroma += max(R, G, B) - min(R, G, B)
                if n >= 3 and chroma / n > 70:
                    out.add(id(ch))
    return out


_GLYPHS = None


def _drawable(c: str) -> bool:
    """Our font has the character. One it lacks (「毎」「絶」「没」「輄」, 「✕」「≒」「✔」) stays as it is on the page: drawn
    again it came out blank or as a box (2026-12-30, 48 school tests)."""
    global _GLYPHS
    if _GLYPHS is None:
        _GLYPHS = fitz.Font(fontfile=os.path.join(os.path.dirname(os.path.abspath(__file__)), "fonts", "NotoSansTC-Regular.ttf"))
    return bool(_GLYPHS.has_glyph(ord(c)))


def _shaky_marks(groups: List[List[list]]) -> set:
    """Digits and marks whose boxes lie over another character's box: drawn again at their centres they land on each other.
    On a scan the service read 「112」 set across in a vertical title as 「1」 and 「2」 on one box; in a PDF Word's 「①」 is a
    「○」 with a small 「1」 set inside it. They stay as they are (2026-12-30)."""
    chars = [ch for lines in groups for ln in lines for ch in ln]
    cell = 20.0
    grid = {}
    for ch in chars:
        r = ch[1]
        for gx in range(int(r.x0 // cell), int(r.x1 // cell) + 1):
            for gy in range(int(r.y0 // cell), int(r.y1 // cell) + 1):
                grid.setdefault((gx, gy), []).append(ch)
    out = set()
    for a in chars:
        if HAN.match(a[0]):
            continue
        r = a[1]
        seen = set()
        for gx in range(int(r.x0 // cell), int(r.x1 // cell) + 1):
            for gy in range(int(r.y0 // cell), int(r.y1 // cell) + 1):
                for b in grid.get((gx, gy), ()):
                    if b is a or id(b) in seen:
                        continue
                    seen.add(id(b))
                    x = r & b[1]
                    if not x.is_empty and x.get_area() > 0.5 * min(r.get_area(), b[1].get_area()):
                        out.add(id(a))
        # (a character is found once per cell it shares with a; seen keeps the test to one per pair)
    return out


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
    """The share of its size every character of the paragraph keeps. A line's room per character is the distance between
    neighbouring Chinese characters' centres (a closing quote right after a character, or a blank, says nothing about it);
    the tightest line decides, so the paragraph stays one size."""
    best = 1.0
    for ln in lines:
        cx = [((r.x0 + r.x1) / 2, HAN.match(c), size) for c, r, size, _b in ln]
        steps = [b[0] - a[0] for a, b in zip(cx, cx[1:]) if a[1] and b[1] and b[0] > a[0]]
        sizes = [size for _x, han, size in cx if han]
        if not sizes:
            continue
        size = sorted(sizes)[len(sizes) // 2]
        # (near the tight end: a line set a little tighter here and there must still take the zhuyin; a step far below the
        # rest is a box the service drew too wide, not the spacing)
        if steps:
            steps.sort()
            med = steps[len(steps) // 2]
            pitch = min(s_ for s_ in steps if s_ >= 0.8 * med)
        else:
            pitch = size
        best = min(best, pitch / (cell_ratio * size))
    return min(1.0, best)          # below MIN_SCALE the paragraph can't take its zhuyin: the caller leaves it as it is


def _sizes(room: float, t: float, pitch: float, cell_ratio: float) -> tuple:
    """The character's size and its zhuyin's in a place `room` wide on lines `pitch` apart, the character first meant at t:
    the zhuyin is brought up towards MIN_ZY_PT (as far as the lines above and below leave room) only as far as the character
    keeps CHAR_KEEP of its size."""
    z = t * 0.30
    if z >= MIN_ZY_PT:
        return t, z
    want = min(MIN_ZY_PT, pitch / 3.3)                       # three symbols stacked must not reach the next line's
    if want <= z:
        return t, z
    nt = max(t * CHAR_KEEP, (room - ZY_COLUMN * want - 0.5) / 1.08)
    nt = min(t, nt)
    z = max(z, min(want, (room - 1.08 * nt - 0.5) / ZY_COLUMN))
    return nt, z


def _erase_runs(groups: List[List[list]], jobs: list, keep: List[fitz.Rect] = (), every: List[fitz.Rect] = ()) -> List[fitz.Rect]:
    """What to take away from a PDF page: a thin line through the centres of each run of characters drawn again, one per
    run instead of a dot per character (each redaction mark costs a look at all the page's marks: a page with a thousand
    characters took a minute, 2026-12-29). A character left as it is (a blank's mark) ends the run, so it stays.
    A mark takes away every glyph whose box it touches, so no mark may touch a box in keep (text in a zhuyin font) or the
    box of any character not drawn again: a run that would is marked character by character, each at a spot of its own
    box clear of them. Characters stacked in a column (vertical text, one character a line) are joined the same way."""
    todo = {id(ch) for ch, _s, _z, _zs in jobs}
    redrawn = {tuple(round(v, 2) for v in ch[1]) for ch, _s, _z, _zs in jobs}
    others = [fitz.Rect(ch[1]) for lines in groups for ln in lines for ch in ln if id(ch) not in todo]
    others += [r for r in every if tuple(round(v, 2) for v in r) not in redrawn]
    keep = list(keep)
    rects, done, singles = [], set(), []
    centre = lambda q: ((q[1].x0 + q[1].x1) / 2, (q[1].y0 + q[1].y1) / 2)
    clear = lambda r, boxes: not any(r.intersects(b) for b in boxes)

    def spot(q):
        """A 1 pt mark inside the character's box touching no box to keep: the centre if it can, else the nearest free point."""
        box = fitz.Rect(q[1])
        cx, cy = centre(q)
        near_keep = [b for b in keep if b.intersects(box)]           # (only boxes that reach into this one can be touched)
        near_others = [b for b in others if b.intersects(box)]
        pts = sorted(((box.x0 + box.width * i / 8, box.y0 + box.height * j / 8) for i in range(1, 8) for j in range(1, 8)),
                     key=lambda p: (p[0] - cx) ** 2 + (p[1] - cy) ** 2)
        for x, y in [(cx, cy)] + pts:
            r = fitz.Rect(x - 0.5, y - 0.5, x + 0.5, y + 0.5)
            # (nor a character left as it is: a red 「＞」 answer inside the 「□」 drawn again, 2026-12-30)
            if clear(r, near_keep) and clear(r, near_others):
                return r
        return None                       # nowhere free: the character is not taken away (it is drawn again over itself)

    def flush(run):
        if not run:
            return
        done.update(id(q) for q in run)
        if len(run) == 1:
            singles.append(run[0])
            return
        xs = [centre(q)[0] for q in run]
        cy = statistics.median(centre(q)[1] for q in run)
        r = fitz.Rect(xs[0] - 0.5, cy - 0.5, xs[-1] + 0.5, cy + 0.5)
        if clear(r, keep) and clear(r, others):
            rects.append(r)
        else:
            rects.extend(m for m in map(spot, run) if m is not None)

    for lines in groups:
        for ln in lines:
            run = []
            for ch in ln:
                ok = id(ch) in todo
                if ok and run:            # the run goes on only rightwards and on its own row
                    (px, py), (x, y) = centre(run[-1]), centre(ch)
                    ok_next = x > px and abs(y - py) < 0.3 * max(ch[2], 1)
                    if not ok_next:
                        flush(run); run = []
                if ok:
                    run.append(ch)
                else:
                    flush(run); run = []
            flush(run)
    singles += [ch for ch, _s, _z, _zs in jobs if id(ch) not in done]   # (should not happen)
    # characters alone on their line: those stacked in one column are joined by a vertical line where nothing else is touched
    singles.sort(key=lambda q: (round(centre(q)[0]), centre(q)[1]))
    col = []

    def flush_col():
        if len(col) >= 2:
            ys = [centre(q)[1] for q in col]
            cx = statistics.median(centre(q)[0] for q in col)
            r = fitz.Rect(cx - 0.5, ys[0] - 0.5, cx + 0.5, ys[-1] + 0.5)
            if clear(r, keep) and clear(r, others):
                rects.append(r)
                return
        rects.extend(m for m in map(spot, col) if m is not None)

    for q in singles:
        if col:
            (px, py), (x, y) = centre(col[-1]), centre(q)
            if not (abs(x - px) < 0.3 * max(q[2], 1) and 0 < y - py < 1.6 * max(q[2], 1)):
                flush_col(); col = []
        col.append(q)
    if col:
        flush_col()
    return rects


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
        # why paragraphs got no zhuyin: counts only, logged when the whole file gets none (2026-12-29: a file that 原頁大字
        # converted came back from 字旁注音 as "no text", and nothing said why)
        skip = {"tight": 0, "zhuyin": 0, "mismatch": 0, "no_han": 0, "pages_without_text": 0}
        for k, no in enumerate(selected):
            tick("write", k, len(selected))
            page = doc[no - 1]
            scan = None
            STYLE.clear()
            MARKS.clear()
            KEEP.clear()
            ALL.clear()
            marks_of = []
            inked = set()
            if scans and no in scans:
                from zhuyin.scan_ocr import analyse_scan
                scan = analyse_scan(page, scans[no])
                groups, paper_of, marks_of = _scan_groups(scan, page)
                # digits, punctuation and marks of a scan stay as they are, and nothing the service missed is pasted back
                # smaller (2026-12-31): handwritten answers came back as black type at odd sizes, a 「14」 set across a
                # column small and apart, a flat bracket standing up, and on a page in columns the marks "missed" were
                # pieces of other columns (the service reads neighbouring columns' brackets across as one line)
                marks_of = []
                info["regions"] += scan.kept_regions
                shaky = _shaky_marks(groups)
                # written in coloured ink (answers in red or blue pen, a teacher's marks): left as it is, not drawn again in
                # black type (2026-12-31: an answer key's 「課P26」 in blue came back printed)
                inked = _coloured_ink(page, groups)
            else:
                groups, paper_of = _pdf_groups(page, skip), {}
                shaky = _shaky_marks(groups)   # (a Word 「①」 is a 「○」 with a small 「1」 set inside it)
            if not groups:
                skip["pages_without_text"] += 1
            jobs = []                                      # (char tuple, new size, zhuyin; "" for a character without zhuyin)
            has_zy = False
            stamps = []                                    # (piece of the scan, the smaller place it goes to)
            # text of one size on the page takes one scale, the smallest its paragraphs need (a page with lines at 72% and
            # lines at 60% looked uneven)
            def size_of(lines):
                sizes = sorted(ch[2] for ln in lines for ch in ln)
                return sizes[len(sizes) // 2]
            own = [(size_of(lines), _scale(lines, ratio)) for lines in groups]
            han_rows = [(min(r.y0 for _c, r, *_ in ln), max(r.y1 for _c, r, *_ in ln)) for lines in groups for ln in lines
                        if any(HAN.match(q[0]) for q in ln)]
            for gi, lines in enumerate(groups):
                text = "".join(c for ln in lines for c, *_ in ln)
                readings = annotate(text)
                if len(readings) != len(text):
                    skip["mismatch"] += 1
                    continue
                if not any(HAN.match(c) for c in text):
                    skip["no_han"] += 1
                    # English, numbers: nothing to add, so nothing is drawn again (a handwritten English answer came out
                    # jumbled, an answer key's fractions changed their look, 2026-12-31); in a PDF, unless it stands on a
                    # row with Chinese (「第 6 單元」 with the 6 a paragraph of its own: it shrinks with its row)
                    if scan is not None or not _on_han_row(lines, han_rows):
                        continue
                sz = own[gi][0]
                if own[gi][1] < MIN_SCALE:                 # set too tight for any zhuyin (tiny print): left as it is
                    info["regions"] += 1
                    skip["tight"] += 1
                    continue
                f = min(fg for sg, fg in own if abs(sg - sz) <= 0.12 * sz and fg >= MIN_SCALE)
                for m in (marks_of[gi] if gi < len(marks_of) else []):
                    cx, cy = (m.x0 + m.x1) / 2, (m.y0 + m.y1) / 2
                    stamps.append((m, fitz.Rect(cx - m.width * f / 2, cy - m.height * f / 2, cx + m.width * f / 2, cy + m.height * f / 2)))
                # a character set tighter than the rest of its line (an italic word, a squeezed pair) gets a little smaller
                # on its own, so its zhuyin never reaches the next character; if even the smallest size can't make room,
                # the paragraph is left as it is
                local = {}
                for ln in lines:
                    for k, ch in enumerate(ln):
                        if k + 1 < len(ln) and HAN.match(ch[0]) and HAN.match(ln[k + 1][0]):
                            room = (ln[k + 1][1].x0 + ln[k + 1][1].x1) / 2 - (ch[1].x0 + ch[1].x1) / 2
                            local[id(ch)] = min(f, room / (ratio * ch[2]))
                if any(v < MIN_SCALE for v in local.values()):
                    info["regions"] += 1
                    skip["tight"] += 1
                    continue
                # the distance between the paragraph's lines (a single line: one and a half of its size): the zhuyin, kept
                # readable beside a small character, must not reach the line above or below
                centres = [statistics.median((r_.y0 + r_.y1) / 2 for _c, r_, _s, _b in ln) for ln in lines]
                steps = [b_ - a_ for a_, b_ in zip(centres, centres[1:]) if b_ - a_ > 0.5 * sz]
                pitch = statistics.median(steps) if steps else 1.6 * sz
                t_rep, _z = _sizes(f * ratio * sz, f * sz, pitch, ratio)
                k_par = t_rep / (f * sz)                             # what the zhuyin's room took from the characters
                part = []
                i = 0
                for ln in lines:
                    # a mark alone on its line (vertical text: 「 」 （ ） drawn in their vertical forms, which the text
                    # layer gives as the ordinary ones) stays as it is: drawn again it came out lying down (2026-12-30)
                    alone = sum(1 for q in ln if q[0].strip()) == 1
                    for ch in ln:
                        c, r, size, base = ch
                        zy = readings[i].get("zy") if HAN.match(c) and _drawable(c) and id(ch) not in inked else ""
                        i += 1
                        if zy:
                            lf = local.get(id(ch), f)
                            t, z = _sizes(lf * ratio * size, lf * size, pitch, ratio)
                            part.append((ch, t, zy, z))
                        elif (c not in LEAVE and not ZY.match(c) and c not in "ˊˇˋ˙" and id(ch) not in shaky and not alone
                              and not HAN.match(c) and not _lying_flat(c, r) and scan is None and _drawable(c)):
                            part.append((ch, f * size * k_par, "", 0))   # digits, punctuation, brackets: the same scale
                jobs += part
                has_zy = has_zy or any(z for _c, _s, z, _zs in part)
                if not info["first_text"] and text.strip():
                    info["first_text"] = text.strip()
            if not has_zy:
                jobs = []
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
                for rect in _erase_runs(groups, jobs, KEEP, ALL):
                    p.add_redact_annot(rect, fill=False)
                p.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE, graphics=fitz.PDF_REDACT_LINE_ART_NONE)
            else:
                erase = [(fitz.Rect(ch[1]) + (-1, -1, 1, 1), paper_of.get(id(ch)) or scan.paper.get(0) or (1, 1, 1))
                         for ch, _s, _z, _zs in jobs]
                erase += [(m + (-1, -1, 1, 1), (1, 1, 1)) for m, _t in stamps]
                _cover(p, erase)
            buf = io.BytesIO()
            cv = canvas.Canvas(buf, pagesize=(W, H))
            cv.setFillColor(colors.black)
            ink = painter.COLOR
            for ch, new, zy, zs in jobs:
                c, r, size, base = ch
                centre = base - EM_CENTRE * size            # the character's centre stays where it was
                y = H - (centre + EM_CENTRE * new)          # reportlab: y grows upwards
                rgb, bold = STYLE.get(id(ch), ((0, 0, 0), False))
                colour = colors.Color(*rgb)
                font = MEDIUM if bold else REGULAR
                cv.setFont(font, new)
                cv.setFillColor(colour)
                if zy:
                    # the character and its zhuyin together sit where the character sat: centred on its old centre
                    x = (r.x0 + r.x1) / 2 - (1.08 * new + ZY_COLUMN * zs) / 2
                    cv.drawString(x, y, c)
                    painter.COLOR = colour if rgb != (0, 0, 0) else ink   # the zhuyin in the character's colour
                    painter.draw(cv, x, y, new, zy, zsize=zs)
                elif scan is not None:
                    # a scan's box hugs the ink: the smaller mark's ink is centred where the old ink was
                    ix0, iy0, ix1, iy1 = _ink(c)
                    cx, cy = (r.x0 + r.x1) / 2, (r.y0 + r.y1) / 2
                    cv.drawString(cx - (ix0 + ix1) / 2 * new, H - (cy - (iy0 + iy1) / 2 * new), c)
                else:
                    # a PDF's box is the character's own cell: the smaller one is centred in it, on the line's baseline
                    cv.drawString((r.x0 + r.x1) / 2 - cv.stringWidth(c, font, new) / 2, y, c)
            painter.COLOR = ink
            cv.showPage()
            cv.save()
            overlay = fitz.open("pdf", buf.getvalue())
            q = out.new_page(width=W, height=H)
            q.show_pdf_page(q.rect, bg, 0)
            q.show_pdf_page(q.rect, overlay, 0)
            for m, target in stamps:                       # unread marks, made smaller in their place
                m = m & doc[no - 1].rect
                if m.is_empty or target.is_empty or not m.is_valid or not target.is_valid:
                    continue
                q.show_pdf_page(target, doc, no - 1, clip=m)
            info["counts"].append(1)
        if not found_text:
            e = ScannedPdfError("這份 PDF 沒有可辨識的文字（可能是掃描檔或純圖片），目前不支援掃描檔")
            e.skipped = skip
            raise e
    out.save(out_path, garbage=3, deflate=True)
    tick("write", len(selected), len(selected))
    return info
