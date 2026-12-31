"""Extract content from a PDF in reading order: text paragraphs and images, one PageContent per output page.

Only extracts content; how it is laid out and how zhuyin is drawn is not its job (that belongs to layout.py / zhuyin_painter.py).
Rules:
- One source page -> one PageContent (images on top, text below; laid out by layout.py)
- Landscape pages with text on both halves:
    * a big image crossing the midline -> don't split (whole image on top, then left-half text, then right-half text)
    * no spread-wide image -> split at the midline into left and right pages
- Vertical text (single column) / two adjacent single-character blocks -> merged into one line
- Fallback: regions whose reading order can't be determined (rotated text, arcs / scattered single characters, multi-column vertical text)
  are not extracted as text; the whole region is kept as an image (no zhuyin, but no garbled output)
"""
import re
import statistics
from collections import Counter
from dataclasses import dataclass, field
from typing import List, Optional, Sequence

import fitz

from zhuyin.page_selection import parse_page_selection
from zhuyin.pdf_service import clean_text, is_zhuyin_font, page_text


class ScannedPdfError(ValueError):
    """The PDF has no text layer at all (a scan); not supported for now."""


@dataclass
class TextBlock:
    text: str
    size: float            # font size in the original PDF (pt)
    align: str = "left"    # left / center
    bbox: tuple = (0, 0, 0, 0)
    vertical: bool = False  # every line in the block has a single character (vertical text)
    rotated: bool = False   # text direction is not horizontal (rotated text)
    zhuyin_font: bool = False  # some of it is set in a zhuyin font (already has zhuyin, or is a 國字注音 question): left as it is
    column: tuple = None    # (x0, x1) limits of its text column when the page has two columns; None: no columns (x0 / x1 may be None)
    lines: int = 1          # lines it counts as when looking for columns (a scanned paragraph: its lines; a PDF block: 1)


@dataclass
class ImageBlock:
    jpeg: bytes
    width_pt: float        # size in the original PDF; scaled at layout time
    height_pt: float
    bbox: tuple = (0, 0, 0, 0)
    inline: bool = False   # True: stays in reading order (bordered table); False: placed at the top of the page


@dataclass
class PageContent:
    texts: List[TextBlock] = field(default_factory=list)
    images: List[ImageBlock] = field(default_factory=list)
    width: float = 595.0   # reference width of this page (pt): determines the image's relative size on the output page
    src_no: int = 1        # source page number (1-based)
    kind: str = "一般頁"    # 一般頁 / 跨頁不切 / 跨頁切開（左）/ 跨頁切開（右） (normal / spread unsplit / spread split left / spread split right; these labels are data used by the report scripts)
    flow: Optional[list] = None   # With inline images (tables): a list of text and table images in reading order; otherwise None
    fill: float = 0.0      # how far down the source page the lowest text block reaches (0..1); text that runs to the bottom of a page probably continues on the next


# Isolated blocks at the top/bottom page edges holding only digits and a few symbols (page numbers, prices, barcodes)
_EDGE_NOISE = re.compile(r"^[\d\s\-–—.,:/·元圓$]+$")
EDGE_FRACTION = 0.15
MIN_IMAGE_AREA_FRACTION = 0.02
IMAGE_MAX_PX = 1200
IMAGE_MAX_DPI = 150
TABLE_MAX_PX = 1800      # Table images (possibly enlarged to page width) use a higher resolution so they stay sharp
TABLE_MAX_DPI = 300


def _is_edge_noise(text: str, bbox, page_h: float) -> bool:
    if not text or len(text) > 14 or not _EDGE_NOISE.match(text):
        return False
    return bbox[3] < page_h * EDGE_FRACTION or bbox[1] > page_h * (1 - EDGE_FRACTION)


DUP_OFFSET_PT = 4.0   # Text with identical content and an offset within this value is treated as drawn twice for bold/shadow


def _text_blocks(page, data: Optional[dict] = None) -> List[TextBlock]:
    """data: the page's text in the structure of page.get_text("dict") when it doesn't come from the PDF (a scanned page)."""
    blocks = []
    kept_lines = []   # (normalised text, bbox): lines already kept, used to filter duplicate drawing
    source = data or page_text(page)          # (data itself still says whether this is a scan, below)
    text_fonts = _text_fonts(source)
    for b in source["blocks"]:
        if b.get("type") != 0:
            continue
        # First filter isolated digits at the page edges (page numbers, prices, barcodes) line by line, then build the paragraph text
        lines = []
        for l in b["lines"]:
            lt = clean_text("".join(s["text"] for s in l["spans"]))
            if _is_edge_noise(lt, l["bbox"], page.rect.height):
                continue
            if lt and any(lt == t and abs(l["bbox"][0] - bb[0]) <= DUP_OFFSET_PT and abs(l["bbox"][1] - bb[1]) <= DUP_OFFSET_PT
                          for t, bb in kept_lines):
                continue                                  # same content as a kept line and almost the same position -> duplicate drawing
            if lt:
                kept_lines.append((lt, l["bbox"]))
            lines.append(l)
        # Within one block, a layer of "one character per line" that together spells the text of the other lines is a duplicate layer; drop it
        line_text = lambda l: clean_text("".join(s["text"] for s in l["spans"]))
        singles = [l for l in lines if len(_core(line_text(l))) <= 1 and line_text(l)]
        fulls = [l for l in lines if len(_core(line_text(l))) >= 2]
        if singles and fulls:
            chars = "".join(_core(line_text(l)) for l in singles)
            if chars and chars in "".join(_core(line_text(l)) for l in fulls):
                lines = fulls
        # Some PDFs keep two text columns in one block with their lines interleaved: split such a block into its columns;
        # then a line that stops well short of the block's right edge, with more below it, ends its paragraph there
        # (one sentence a line, a list, a poem: kept apart instead of joined; review 2026-12-28)
        for group in (g for col in _split_line_columns(lines, page.rect.width) for g in _split_short_lines(col)):
            spans = [s for l in group for s in l["spans"]]
            text = clean_text("".join(s["text"] for s in spans))
            if not text:
                continue
            size = max(spans, key=lambda s: len(s["text"].strip()))["size"]
            vertical = _one_column(group)
            rotated = any(abs(l["dir"][1]) > 0.05 or l["dir"][0] < 0 for l in group)
            zy_font = any(is_zhuyin_font(s.get("font", ""), readings=False) and s["text"].strip() and s.get("font") not in text_fonts
                          for s in spans)
            bbox = b["bbox"] if group is lines else (min(l["bbox"][0] for l in group), min(l["bbox"][1] for l in group),
                                                     max(l["bbox"][2] for l in group), max(l["bbox"][3] for l in group))
            blocks.append(TextBlock(text=text, size=size, bbox=tuple(bbox), vertical=vertical, rotated=rotated, zhuyin_font=zy_font,
                                    lines=len(group) if data is not None else 1))
    return _drop_duplicate_blocks(blocks)


def _text_fonts(data: dict) -> set:
    """Zhuyin fonts the page's text is set in: at least half of its Chinese characters, and forty of them (a first-grade
    test set wholly in a font that draws each character with its zhuyin). Such text is text already with zhuyin, rewritten
    like any other; kept as pictures it vanished from 純文字 (2026-12-30). A question font is used for a few characters."""
    count, total = Counter(), 0
    for b in data.get("blocks", []):
        for l in b.get("lines", []):
            for sp in l.get("spans", []):
                n = sum(1 for c in sp.get("text", "") if "\u4e00" <= c <= "\u9fff")
                total += n
                if n and is_zhuyin_font(sp.get("font", "")):
                    count[sp["font"]] += n
    # counted by family: a test's text is often spread over a family's variants for other readings (書法中楷（注音一）,
    # （破音一）, （破音二）: none of them half the page, so all were kept as pictures and 純文字 lost them, 2026-12-31)
    fam = Counter()
    for f, n in count.items():
        fam[_font_family(f)] += n
    body = {k for k, n in fam.items() if n >= 40 and n >= 0.5 * total}
    # the body font's own variants for other readings (「文鼎標楷注音破音一」 beside 「文鼎標楷注音」) are body text too
    return {f for f in count if _font_family(f) in body or any(f.startswith(b) for b in body)}


def _font_family(name: str) -> str:
    """書法中楷（破音二） -> 書法中楷; 文鼎標楷注音破音一 -> 文鼎標楷注音; StdKaiZuinn2EG-Md -> StdKaiZuinnEG-Md (names often come
    as UTF-8 or Big5 read as Latin-1)."""
    for enc in ("utf-8", "cp950"):
        try:
            name = name.encode("latin-1").decode(enc)
            break
        except (UnicodeError, AttributeError):
            continue
    for cut in ("（", "(", "破音"):
        if cut in name:
            name = name.split(cut, 1)[0]
    return re.sub(r"[0-9]", "", name)          # StdKaiZuinn1EG-Md (a variant for other readings) -> StdKaiZuinnEG-Md


def _one_column(lines: list) -> bool:
    """Vertical text: lines of one character each, stacked in one column. A few lines of two or three characters among
    many single ones are a number set across (「112」 in a vertical title, 2026-12-30: a scanned test's title was taken for
    a line of text, covered, and written across on another page), as long as the lines share one centre and go down."""
    texts = [clean_text("".join(s["text"] for s in l["spans"])) for l in lines]
    lens = [len(t) for t in texts]
    if len(lines) < 2 or max(lens) > 3:
        return False
    if max(lens) <= 1:
        return True
    singles = [l for l, n in zip(lines, lens) if n <= 1]
    if len(lines) < 4 or len(singles) < 0.75 * len(lines):
        return False
    size = sorted(l["bbox"][3] - l["bbox"][1] for l in singles)[len(singles) // 2]
    centres = [(l["bbox"][0] + l["bbox"][2]) / 2 for l in lines]
    mid = sorted(centres)[len(centres) // 2]
    tops = [l["bbox"][1] for l in lines]
    return all(abs(c - mid) < 0.6 * size for c in centres) and all(b > a for a, b in zip(tops, tops[1:]))


def _split_short_lines(lines: list) -> list:
    """The lines of a block cut after every row that ends more than two and a half characters short of the block's right
    edge (a wrapped Chinese line runs to the edge). Lines on one row (a change of font splits a row) stay together; vertical
    text (one character a line) is left whole."""
    if len(lines) < 2:
        return [lines]
    texts = [clean_text("".join(s["text"] for s in l["spans"])) for l in lines]
    if max(len(t) for t in texts) <= 1 or _one_column(lines):
        return [lines]
    rows = []
    for l in sorted(lines, key=lambda l: (l["bbox"][1], l["bbox"][0])):
        if rows and l["bbox"][1] < rows[-1][-1]["bbox"][3] - 0.5 * (l["bbox"][3] - l["bbox"][1]):
            rows[-1].append(l)
        else:
            rows.append([l])
    if len(rows) < 2:
        return [lines]
    right = max(l["bbox"][2] for l in lines)
    size = statistics.median(s["size"] for l in lines for s in l["spans"] if s["text"].strip()) if any(
        s["text"].strip() for l in lines for s in l["spans"]) else 12
    short = [max(l["bbox"][2] for l in row) < right - 2.5 * size for row in rows]
    # one sentence a line: some rows are short and every row ends a sentence; then the longest row ends its own too
    ends = lambda row: clean_text("".join(s["text"] for l in sorted(row, key=lambda l: l["bbox"][0]) for s in l["spans"]))[-1:] in "。！？!?」』"
    if any(short[:-1]) and all(ends(row) for row in rows):
        short = [True] * len(rows)
    out, cur = [], []
    for k, row in enumerate(rows):
        cur += row
        if k + 1 < len(rows) and short[k]:
            out.append(cur)
            cur = []
    if cur:
        out.append(cur)
    return out


def _split_line_columns(lines: list, page_w: float) -> list:
    """The lines of one block, split into a left and a right column when they sit side by side as two columns
    (at least COLUMN_MIN_LINES lines on each side of a gutter, each side at least COLUMN_MIN_WIDTH of the page wide). Otherwise [lines]."""
    if len(lines) < 2 * COLUMN_MIN_LINES:
        return [lines]
    best = None
    for c in lines:
        g = c["bbox"][2] + 0.5
        left = [l for l in lines if l["bbox"][2] <= g]
        right = [l for l in lines if l["bbox"][0] >= g]
        if len(left) < COLUMN_MIN_LINES or len(right) < COLUMN_MIN_LINES or len(left) + len(right) < len(lines):
            continue
        if max(l["bbox"][2] - l["bbox"][0] for l in left) < COLUMN_MIN_WIDTH * page_w or \
                max(l["bbox"][2] - l["bbox"][0] for l in right) < COLUMN_MIN_WIDTH * page_w:
            continue
        gap = min(l["bbox"][0] for l in right) - max(l["bbox"][2] for l in left)
        if best is None or gap > best[0]:
            best = (gap, left, right)
    return [lines] if best is None else [best[1], best[2]]


def _core(text: str) -> str:
    return re.sub(r"[^\w]", "", text)      # strip punctuation and whitespace; compare only the text itself


def _overlap(a, b) -> float:
    """Overlap area of two bboxes / area of the smaller one."""
    w, h = min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])
    if w <= 0 or h <= 0:
        return 0.0
    return w * h / max(1e-6, min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1])))


def _drop_duplicate_blocks(blocks: List[TextBlock]) -> List[TextBlock]:
    """The same text drawn in two layers (bold, shadow, or another font layer): if the text itself is identical (or part of another block) and the positions overlap -> keep one,
    preferring the longer text (usually the one with punctuation)."""
    keep = []
    for b in sorted(blocks, key=lambda b: -len(b.text)):
        key = _core(b.text)
        if len(key) >= 3 and any(key in _core(k.text) and _overlap(b.bbox, k.bbox) > 0.5 for k in keep):
            continue
        keep.append(b)
    ids = {id(k) for k in keep}
    return [b for b in blocks if id(b) in ids]


def _union(a, b):
    return (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))


def _chain(order, ok):
    groups, cur = [], []
    for b in order:
        if cur and ok(cur[-1], b):
            cur.append(b)
        else:
            if cur:
                groups.append(cur)
            cur = [b]
    if cur:
        groups.append(cur)
    return groups


def _group_bbox(group):
    bbox = group[0].bbox
    for g in group[1:]:
        bbox = _union(bbox, g.bbox)
    return bbox


def _merged(group, text=None):
    return TextBlock(text=text if text is not None else "".join(g.text for g in group),
                     size=max(g.size for g in group), bbox=_group_bbox(group))


def _merge_char_blocks(blocks: List[TextBlock]):
    """Return (text blocks, fallback regions).
    - Single-column vertical text: single-character blocks in the same column, stacked -> merged into one line (top to bottom)
    - Two adjacent small blocks -> merged into one line (left to right)
    - Fallback (text not extracted, kept as is): rotated text; three or more adjacent small blocks (arcs / scattered characters);
      two or more adjacent vertical columns that overlap vertically (multi-column vertical text)
    Fallback region format: (reason, [excluded blocks], region bbox or None)"""
    fallback = []
    rotated = [b for b in blocks if b.rotated]
    for b in rotated:
        fallback.append(("旋轉文字", [b], None))
    for b in blocks:
        if b.zhuyin_font and not b.rotated:
            fallback.append(("注音字型", [b], None))
    normal = [b for b in blocks if not (b.rotated or b.zhuyin_font)]
    small = [b for b in normal if b.vertical or len(b.text) <= 2]
    rest = [b for b in normal if not (b.vertical or len(b.text) <= 2)]
    cx = lambda b: (b.bbox[0] + b.bbox[2]) / 2
    cy = lambda b: (b.bbox[1] + b.bbox[3]) / 2

    # --- vertical columns: group by x centre, then join each column top to bottom ---
    columns = []
    for b in sorted(small, key=cx):
        for col in columns:
            if abs(cx(col[-1]) - cx(b)) < 0.7 * max(col[-1].size, b.size):
                col.append(b)
                break
        else:
            columns.append([b])
    vgroups = []
    for col in columns:
        for g in _chain(sorted(col, key=lambda b: b.bbox[1]),
                        lambda p, b: 0 <= b.bbox[1] - p.bbox[3] < 1.5 * max(p.size, b.size)):
            if len(g) >= 2 or g[0].vertical:
                vgroups.append(g)
    in_v = {id(b) for g in vgroups for b in g}

    # Multi-column vertical text: column centres less than 3 characters apart and vertical ranges overlapping -> fallback
    flagged = set()
    for i in range(len(vgroups)):
        for j in range(i + 1, len(vgroups)):
            a, b = _group_bbox(vgroups[i]), _group_bbox(vgroups[j])
            size = max(vgroups[i][0].size, vgroups[j][0].size)
            if abs((a[0] + a[2]) / 2 - (b[0] + b[2]) / 2) < 3 * size and min(a[3], b[3]) > max(a[1], b[1]):
                flagged.update((i, j))
    merged = []
    for i, g in enumerate(vgroups):
        if i in flagged:
            fallback.append(("多欄直排", g, None))
        else:
            # still vertical text once joined: 保留原頁 leaves it as it is (2026-12-30: a scanned test's vertical title, read
            # one character a line, was joined, covered and written across on an extra page, leaving a smudge in its place)
            # (only a group that really stands as a column: small blocks of one row are sometimes put in one "column" too)
            col = _merged(g)
            col.vertical = col.bbox[3] - col.bbox[1] >= 1.4 * (col.bbox[2] - col.bbox[0])
            merged.append(col)

    # --- horizontal: small blocks not in vertical text, joined left to right ---
    left = [b for b in small if id(b) not in in_v]
    leftover = []
    for g in _chain(sorted(left, key=lambda b: (b.bbox[0], b.bbox[1])),
                    lambda p, b: abs(cy(p) - cy(b)) < 0.9 * max(p.size, b.size)
                    and -0.3 * p.size <= b.bbox[0] - p.bbox[2] < 1.2 * max(p.size, b.size)):
        if len(g) >= 3:
            fallback.append(("弧形／散落單字", g, None))
        elif len(g) == 2:
            merged.append(_merged(g))
        else:
            leftover.append(g[0])
    return rest + leftover + merged, fallback


LIST_ITEM = re.compile(r"^\s*(\d+\s*[.、．)）]|[（(][一二三四五六七八九十\d]+[）)]|[一二三四五六七八九十]+、|[①-⑳])")


def _merge_wrapped_lines(blocks: List[TextBlock]) -> List[TextBlock]:
    """Some PDFs store each line of a paragraph as a separate block.
    Previous line reaches the right margin (or stopped short of it only because the next characters could not start a line),
    same font size, line gap under about 1.5 lines -> same paragraph.
    Not when the next line starts a list item (「5.」), nor when it sticks out on both sides of the previous one about the
    same centre (lines of a centred poem: the previous one did not stop at the margin)."""
    if not blocks:
        return blocks
    right = max(b.bbox[2] for b in blocks)
    merged = [blocks[0]]
    for b in blocks[1:]:
        p = merged[-1]
        gap = b.bbox[1] - p.bbox[3]
        # (or the line stopped early only because its next character and the closing marks after it would not fit: 「……最快樂的一」
        # / 「天。」」, a line can't start with 。」)
        lead = len(re.match(r"^.[。，、；：！？」』）〉》]*", b.text).group(0)) if b.text else 1
        forced = (p.bbox[2] + lead * p.size > right - 0.5 * p.size and p.text and p.text[-1] not in "。！？」』）…：；"
                  and lead > 1)
        if (abs(b.size - p.size) < 0.5 and (p.bbox[2] >= right - 1.5 * p.size or forced)
                and -0.5 * p.size <= gap < 1.25 * p.size
                and not LIST_ITEM.match(b.text)
                and not (b.bbox[0] < p.bbox[0] - 0.5 * p.size and b.bbox[2] > p.bbox[2] + 0.5 * p.size
                         and abs((b.bbox[0] + b.bbox[2]) - (p.bbox[0] + p.bbox[2])) < 0.6 * p.size)):
            p.text += b.text
            p.bbox = _union(p.bbox, b.bbox)
        else:
            merged.append(b)
    return merged


def _absorb_drop_caps(blocks: List[TextBlock]) -> List[TextBlock]:
    """A drop cap (a paragraph's first character set large, with the first lines beside it: 繪 | 本發源於...) is its own block
    in the PDF. Put it back at the start of the line beside it, at that line's size, so it reads as part of the paragraph
    instead of a one-character heading written over its neighbours."""
    out = list(blocks)
    for cap in [b for b in blocks if len(b.text.strip()) == 1 and not b.vertical and not b.rotated]:
        h = cap.bbox[3] - cap.bbox[1]
        beside = [t for t in out if t is not cap and len(t.text.strip()) > 1 and t.size * DROP_CAP_RATIO <= cap.size
                  and cap.bbox[2] - 2 <= t.bbox[0] <= cap.bbox[2] + 0.6 * h and abs(t.bbox[1] - cap.bbox[1]) < 0.4 * h]
        if not beside:
            continue
        t = min(beside, key=lambda t: t.bbox[0])
        t.text = cap.text.strip() + t.text
        t.bbox = (min(cap.bbox[0], t.bbox[0]), t.bbox[1], t.bbox[2], t.bbox[3])     # the line's own height: it still joins the lines under it
        out.remove(cap)
    return out


DROP_CAP_RATIO = 1.8          # a drop cap is at least this many times the size of the text beside it
COLUMN_MIN_LINES = 3          # a column needs at least this many blocks on each side of the gutter
COLUMN_MIN_WIDTH = 0.3        # ... and lines at least this wide (fraction of the region), so label / blank rows are not taken for columns


def _ordered_paragraphs(blocks: List[TextBlock], width: float) -> List[TextBlock]:
    """_in_reading_order, then punctuation that starts a block (a paragraph that runs on below a picture: 「……怎麼種菜」 /
    picture / 「、怎麼澆水……」) is handed back to the end of the block before it: no line may start with it."""
    out = _in_reading_order(blocks, width)
    for prev, b in zip(out, out[1:]):
        lead = re.match(r"^[、，。；：！？」』）〉》]+", b.text)
        if lead and abs(b.size - prev.size) <= 0.15 * prev.size and len(b.text) > len(lead.group(0)):
            prev.text += lead.group(0)
            b.text = b.text[len(lead.group(0)):]
    return out


def _in_reading_order(blocks: List[TextBlock], width: float) -> List[TextBlock]:
    """Reading order plus wrapped-line merging. Two text columns side by side are read one after the other (the left column
    first), with anything spanning both (a title) before or after them; otherwise top to bottom, left to right.
    Without this, lines at the same height in two columns were interleaved and joined into one paragraph."""
    by_pos = lambda bs: sorted(bs, key=lambda b: (round(b.bbox[1]), b.bbox[0]))
    blocks = _absorb_drop_caps(blocks)
    best = None
    for c in blocks:                                    # candidate gutters: just right of each block
        g = c.bbox[2] + 0.5
        left = [b for b in blocks if b.bbox[2] <= g]
        right = [b for b in blocks if b.bbox[0] >= g]
        if not left or not right:
            continue
        top = max(min(b.bbox[1] for b in left), min(b.bbox[1] for b in right))
        bottom = min(max(b.bbox[3] for b in left), max(b.bbox[3] for b in right))
        if bottom <= top:                               # the two sides must sit next to each other
            continue
        # a title or byline above where the other side starts is not column text (a column may run on below the other one)
        left = [b for b in left if b.bbox[3] > top]
        right = [b for b in right if b.bbox[3] > top]
        if sum(b.lines for b in left) < COLUMN_MIN_LINES or sum(b.lines for b in right) < COLUMN_MIN_LINES:
            continue
        med = lambda bs: sorted(b.bbox[2] - b.bbox[0] for b in bs)[len(bs) // 2]
        if med(left) < COLUMN_MIN_WIDTH * width or med(right) < COLUMN_MIN_WIDTH * width:
            continue
        gap = min(b.bbox[0] for b in right) - max(b.bbox[2] for b in left)
        if best is None or gap > best[0]:
            best = (gap, left, right)
    if best is None:
        return _merge_wrapped_lines(by_pos(blocks))
    _, left, right = best
    gutter_l, gutter_r = max(b.bbox[2] for b in left), min(b.bbox[0] for b in right)
    for b in left:
        b.column = (None, (gutter_l + gutter_r) / 2)            # the keep-page layout grows text only inside its own column
    for b in right:
        b.column = ((gutter_l + gutter_r) / 2, None)
    cols = set(map(id, left)) | set(map(id, right))
    spanning = [b for b in blocks if id(b) not in cols]
    body_top = min(b.bbox[1] for b in left + right)
    above = [b for b in spanning if b.bbox[3] <= body_top + 1]
    below = [b for b in spanning if b not in above]
    out = []
    for group in (above, left, right, below):
        out += _merge_wrapped_lines(by_pos(group))
    return out


def _align(b: TextBlock, x0: float, x1: float, peers: Sequence[TextBlock] = ()) -> str:
    """"center" for a short block about the middle of its page (or half); "left" otherwise. A block that shares its left edge,
    but not its right edge, with another block on the page is body text that happens to sit near the middle (a paragraph's
    one long line), not a centred title: centred lines of equal length share both edges, left-aligned ones only the left."""
    w = x1 - x0
    mid = lambda o: abs((o.bbox[0] + o.bbox[2]) / 2 - (x0 + x1) / 2) < 0.04 * w and (o.bbox[2] - o.bbox[0]) < 0.7 * w
    if not mid(b):
        return "left"
    # (a peer that is itself a short centred line doesn't count: lines of a centred poem may start at the same place)
    if any(o is not b and abs(o.bbox[0] - b.bbox[0]) < 2 and abs(o.bbox[2] - b.bbox[2]) > 6 and not mid(o) for o in peers):
        return "left"
    return "center"


def _cluster_images(rects: List[fitz.Rect]) -> List[fitz.Rect]:
    rects = [fitz.Rect(r) for r in rects]
    changed = True
    while changed:
        changed = False
        out = []
        for r in rects:
            for o in out:
                grown = fitz.Rect(o.x0 - 4, o.y0 - 4, o.x1 + 4, o.y1 + 4)
                if grown.intersects(r):
                    o |= r
                    changed = True
                    break
            else:
                out.append(fitz.Rect(r))
        rects = out
    return rects


def _render_regions(path: str, page_no: int, regions: List[fitz.Rect], keep: List[fitz.Rect],
                    hires: Optional[List[bool]] = None) -> List[ImageBlock]:
    """Render an image region to JPEG. Text is first removed from a copy of the page so original text overlaid on illustrations doesn't end up in the image;
    fallback regions (text we don't understand) must stay in the image as is, so they are not removed."""
    if not regions:
        return []
    with fitz.open(path) as copy:
        cp = copy[page_no]
        for tb in page_text(cp)["blocks"]:
            if tb.get("type") != 0:
                continue
            rect = fitz.Rect(tb["bbox"])
            c = fitz.Point((rect.x0 + rect.x1) / 2, (rect.y0 + rect.y1) / 2)
            if any(k.contains(c) for k in keep):
                continue
            cp.add_redact_annot(rect, fill=False)
        cp.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE, graphics=fitz.PDF_REDACT_LINE_ART_NONE)
        out = []
        for k, r in enumerate(regions):
            r = fitz.Rect(r) & cp.rect
            if r.is_empty or r.width < 1 or r.height < 1:
                # a region off the page (text set outside it) has nothing to show: rendering it divided by zero or
                # failed in MuPDF, a server error (2026-12-29/30)
                out.append(None)
                continue
            hi = bool(hires and hires[k])
            max_dpi, max_px = (TABLE_MAX_DPI, TABLE_MAX_PX) if hi else (IMAGE_MAX_DPI, IMAGE_MAX_PX)
            dpi = max(36, int(min(max_dpi, max_px / (r.width / 72))))
            pix = cp.get_pixmap(clip=r, dpi=dpi, alpha=False)
            out.append(ImageBlock(jpeg=pix.tobytes("jpeg", jpg_quality=80),
                                  width_pt=r.width, height_pt=r.height, bbox=tuple(r)))
        return out


BIG_IMAGE_FRACTION = 0.10   # counts as a "big image" only at 10% or more of the page area


def _crosses_mid(r: fitz.Rect, mid: float) -> bool:
    left_part, right_part = max(0, min(r.x1, mid) - r.x0), max(0, r.x1 - max(r.x0, mid))
    return left_part > 0.2 * r.width and right_part > 0.2 * r.width


def _bordered_tables(page) -> List[tuple]:
    """Bboxes of bordered tables (at least 2 rows x 2 columns). Tables without borders aren't detected and aren't handled."""
    return [bbox for bbox, _cells in _bordered_table_cells(page)]


def _bordered_table_cells(page) -> List[tuple]:
    """[(bbox, [cell bboxes])] of the bordered tables (merged cells come back once)."""
    try:
        tables = page.find_tables().tables
    except Exception:
        return []
    return [(tuple(t.bbox), [tuple(c) for c in t.cells if c]) for t in tables if t.row_count >= 2 and t.col_count >= 2]


def extract_document(path: str, log: Optional[list] = None, pages: Optional[str] = None,
                     info: Optional[dict] = None, progress=None, scans: Optional[dict] = None) -> List[PageContent]:
    """Return the page contents in output order.
    pages: source PDF page numbers to convert (e.g. "1-5, 8"); None means all (limit: see page_selection.MAX_PAGES).
    If log is given, every fallback region kept as an image (bordered tables included) is recorded in it.
    scans: {page number: recognised lines} for scanned pages (zhuyin.scan_ocr); their text is used like a text layer
    (lines that already carry zhuyin are left out)."""
    tick = progress or (lambda *a: None)
    result: List[PageContent] = []
    with fitz.open(path) as doc:
        if doc.is_encrypted:
            raise ValueError("PDF is encrypted and cannot be processed")
        selected = set(parse_page_selection(pages, len(doc)))
        if info is not None:
            info["total_pages"] = len(doc)
            info["selected_pages"] = sorted(selected)
        for n, page in enumerate(doc):
            if (n + 1) not in selected:
                continue
            tick("read", sum(1 for p in selected if p <= n), len(selected))
            W, H = page.rect.width, page.rect.height
            mid = W / 2
            if scans and (n + 1) in scans:
                from zhuyin.scan_ocr import has_zhuyin, text_dict
                raw = _text_blocks(page, text_dict([ln for ln in scans[n + 1] if not has_zhuyin([ln])]))
            else:
                raw = _text_blocks(page)
            table_rects = _bordered_tables(page)
            in_rect = lambda t, r: r[0] <= (t.bbox[0] + t.bbox[2]) / 2 <= r[2] and r[1] <= (t.bbox[1] + t.bbox[3]) / 2 <= r[3]
            in_table = lambda t: any(in_rect(t, r) for r in table_rects)
            table_blocks = [[t for t in raw if in_rect(t, r)] for r in table_rects]
            texts, fallback = _merge_char_blocks([t for t in raw if not in_table(t)])
            fallback += [("有框線表格", tb, r) for tb, r in zip(table_blocks, table_rects)]

            seen, rects = set(), []
            for i in page.get_image_info():
                key = tuple(round(v) for v in i["bbox"])
                if key not in seen:                     # an image and its mask often share a position; keep one
                    seen.add(key)
                    rects.append(fitz.Rect(i["bbox"]))

            tcx = lambda t: (t.bbox[0] + t.bbox[2]) / 2
            landscape = W > H
            two_sided = landscape and any(tcx(t) < mid for t in texts) and any(tcx(t) >= mid for t in texts)
            big_cross = landscape and any(_crosses_mid(r, mid) and r.width * r.height >= BIG_IMAGE_FRACTION * W * H
                                          for r in rects)
            if two_sided and big_cross:
                mode, kinds = "unsplit", ["跨頁不切"]
                sides = [(0.0, W)]
            elif two_sided:
                mode, kinds = "split", ["跨頁切開（左）", "跨頁切開（右）"]
                sides = [(0.0, mid), (mid, W)]
            else:
                mode, kinds = "single", ["一般頁"]
                sides = [(0.0, W)]

            def region_of(r: fitz.Rect) -> int:
                if mode != "split":
                    return 0
                if _crosses_mid(r, mid):
                    return 0                            # crosses the midline: don't cut it, put it in the left half
                return 0 if (r.x0 + r.x1) / 2 < mid else 1

            # image clusters (merged separately for each output page)
            clusters_by_page = []
            for pi, (x0, x1) in enumerate(sides):
                mine = [r for r in rects if region_of(r) == pi]
                area_min = (x1 - x0) * H * MIN_IMAGE_AREA_FRACTION
                clusters_by_page.append([c for c in _cluster_images(mine) if c.width * c.height >= area_min])
            all_clusters = [c for cl in clusters_by_page for c in cl]

            # Fallback regions: those already inside an image need no separate copy; others are saved as an image of their own
            keep_rects, extra_by_page = [], [[] for _ in sides]   # extra: (region, is_inline)
            for reason, group, rect in fallback:
                bb = fitz.Rect(rect if rect else _group_bbox(group))
                keep_rects.append(bb)
                center = fitz.Point((bb.x0 + bb.x1) / 2, (bb.y0 + bb.y1) / 2)
                inside = any(c.contains(center) for c in all_clusters)
                if not inside:
                    pad = fitz.Rect(bb.x0 - 3, bb.y0 - 3, bb.x1 + 3, bb.y1 + 3)
                    extra_by_page[region_of(bb)].append((pad, reason == "有框線表格"))
                if log is not None:
                    log.append({"src_no": n + 1, "reason": reason, "bbox": tuple(round(v) for v in bb),
                                "text": "".join(g.text for g in group), "inside_image": inside})

            pending = []
            for pi, (x0, x1) in enumerate(sides):
                if mode == "unsplit":
                    groups = [[t for t in texts if tcx(t) < mid], [t for t in texts if tcx(t) >= mid]]   # left half first, then right half
                    groups = [_ordered_paragraphs(h, mid) for h in groups]
                    for h, (hx0, hx1) in zip(groups, [(0.0, mid), (mid, W)]):
                        for t in h:
                            t.align = _align(t, hx0, hx1, h)
                else:
                    ts = [t for t in texts if mode != "split" or (tcx(t) < mid) == (pi == 0)]
                    ts = _ordered_paragraphs(ts, x1 - x0)
                    for t in ts:
                        t.align = _align(t, x0, x1, ts)
                    groups = [ts]
                pending.append((kinds[pi], x1 - x0, groups, clusters_by_page[pi], extra_by_page[pi]))

            regions = [r for _, _, _, cl, ex in pending for r in cl + [e[0] for e in ex]]
            hires = [h for _, _, _, cl, ex in pending for h in [False] * len(cl) + [e[1] for e in ex]]
            imgs = iter(_render_regions(path, n, regions, keep_rects, hires))
            for kind, width, groups, cl, ex in pending:
                top = [im for im in (next(imgs) for _ in cl) if im is not None]
                inline = []
                for _, is_inline in ex:
                    im = next(imgs)
                    if im is None:
                        continue
                    im.inline = is_inline
                    (inline if is_inline else top).append(im)
                if inline:                       # table: inserted among the text according to vertical position
                    for im in sorted(inline, key=lambda i: i.bbox[1]):
                        g = groups[1 if (mode == "unsplit" and (im.bbox[0] + im.bbox[2]) / 2 >= mid) else 0]
                        idx = next((i for i, e in enumerate(g) if e.bbox[1] > im.bbox[1]), len(g))
                        g.insert(idx, im)
                flow = [e for g in groups for e in g]
                ts = [e for e in flow if isinstance(e, TextBlock)]
                if ts or top or inline:
                    result.append(PageContent(texts=ts, images=sorted(top, key=lambda i: i.bbox[1]),
                                              width=width, src_no=n + 1, kind=kind,
                                              flow=flow if inline else None,
                                              fill=max((t.bbox[3] for t in ts), default=0.0) / H))
    if not any(pc.texts for pc in result):
        raise ScannedPdfError("這份 PDF 沒有可辨識的文字（可能是掃描檔或純圖片），目前不支援掃描檔")
    return result


def body_font_size(pages: List[PageContent]) -> float:
    """The most common font size in the whole text (weighted by character count), taken as the body size."""
    c = Counter()
    for p in pages:
        for t in p.texts:
            c[round(t.size)] += len(t.text)
    return float(c.most_common(1)[0][0])
