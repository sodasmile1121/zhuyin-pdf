"""Layout: line breaking, pagination, image placement. How zhuyin is drawn is left to the painter."""
import io
from dataclasses import dataclass
from typing import Callable, List

from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfgen import canvas
from reportlab.lib import colors

from zhuyin.document_extractor import ImageBlock, PageContent, TextBlock, body_font_size
from zhuyin.zhuyin_painter import REGULAR, register_fonts

OPENING = set("「『（《〈【〔")
CLOSING = set("，。、；：？！」』）》〉】〕")
FULLWIDTH_PUNCT = OPENING | CLOSING | set("～…—‧·﹏")

BODY_PT = 18.0
MARGIN = 50.0
SIZE_RATIO_MIN, SIZE_RATIO_MAX = 0.7, 1.8
HEADING_MAX_PT = 36.0     # headings grow with the body size but stop here (a 32 pt body would otherwise make 57 pt titles that break mid-word); never below the body size
LINE_HEIGHT_ANNOTATED = 1.95
LINE_HEIGHT_PLAIN = 1.5
IMAGE_MAX_HEIGHT_FRACTION = 0.6   # upper bound of the image area's natural size (fraction of available height)
IMAGE_MIN_HEIGHT_FRACTION = 1 / 3  # to fit on one page, shrink the image to at least 1/3 of the page height
IMAGE_SQUEEZE_FLOOR = 0.15         # allowed only to avoid a page left with one or two lines of text
MIN_LINES_LAST_PAGE = 3
INLINE_IMAGE_MAX_ENLARGE = 1.5     # maximum enlargement for images kept in reading order (tables)


# ---- layout options chosen by the user (numbers; the same ranges are enforced by the API and the page) ----
FONT_PT_RANGE = (10.0, 40.0)        # body font size in pt
LINE_HEIGHT_RANGE = (1.3, 4.0)      # line height as a multiple of the font size (lines that carry zhuyin)
CHAR_GAP_RANGE = (0.0, 20.0)        # extra space after every character in pt


@dataclass
class LayoutOptions:
    body_pt: float = None
    line_height: float = None
    char_gap: float = 0.0
    backing: bool = True       # keep-page layout only: white backing where the text lands on a dark or busy background (the user may turn it off)

    def __post_init__(self):
        if self.body_pt is None: self.body_pt = BODY_PT                  # read at construction time so scripts may still change layout.BODY_PT
        if self.line_height is None: self.line_height = LINE_HEIGHT_ANNOTATED

    def validate(self) -> None:
        for name, (lo, hi), label in (("body_pt", FONT_PT_RANGE, "字體大小"), ("line_height", LINE_HEIGHT_RANGE, "行距"), ("char_gap", CHAR_GAP_RANGE, "字間")):
            v = getattr(self, name)
            if not isinstance(v, (int, float)) or v != v or not (lo <= v <= hi):
                raise ValueError(f"{label}要在 {lo:g} 到 {hi:g} 之間")


# ---- text-only pages flow into each other ----
SENTENCE_END = set("。！？!?」』…")
JOIN_MIN_CHARS = 15      # a block shorter than this is more likely a heading than a paragraph cut by the page break


PAGE_FULL_FRACTION = 0.8   # a source page whose text reaches below this fraction of its height probably continues on the next one


def _plain_text_page(pc: PageContent) -> bool:
    return bool(pc.texts) and not pc.images and pc.flow is None and pc.kind == "一般頁"


def _continues(a: TextBlock, b: TextBlock) -> bool:
    """True if block b (first on the next source page) continues the paragraph that block a (last on the previous page) left unfinished."""
    return (len(a.text) >= JOIN_MIN_CHARS and a.text[-1] not in SENTENCE_END and abs(a.size - b.size) < 0.5
            and a.align == b.align == "left" and not (a.vertical or b.vertical or a.rotated or b.rotated))


def merge_text_pages(pages: List[PageContent]) -> List[tuple]:
    """Group consecutive text-only source pages so they flow as one text without a forced page break in between (the zhuyin makes lines taller,
    so one source page often needs more than one output page, and the rest of the last one used to be left blank).
    A paragraph cut by the page break is joined. Pages with images or tables, and spreads, keep one source page -> own page(s).
    Returns [(PageContent, index of the first source page in the group)]."""
    out, i = [], 0
    while i < len(pages):
        if not _plain_text_page(pages[i]):
            out.append((pages[i], i))
            i += 1
            continue
        j = i
        texts = list(pages[i].texts)
        while j + 1 < len(pages) and _plain_text_page(pages[j + 1]) and pages[j].fill >= PAGE_FULL_FRACTION:
            nxt = list(pages[j + 1].texts)
            if _continues(texts[-1], nxt[0]):
                a = texts[-1]
                texts[-1] = TextBlock(text=a.text + nxt[0].text, size=a.size, align=a.align, bbox=a.bbox)
                nxt = nxt[1:]
            texts.extend(nxt)
            j += 1
        if j == i:
            out.append((pages[i], i))
        else:
            first = pages[i]
            out.append((PageContent(texts=texts, images=[], width=first.width, src_no=first.src_no, kind=first.kind, flow=None), i))
        i = j + 1
    return out


@dataclass
class Line:
    tokens: list
    size: float
    align: str
    height: float          # includes paragraph spacing
    image: object = None   # not a text line but an image kept in reading order (a bordered table)
    img_w: float = 0.0
    img_h: float = 0.0


@dataclass
class Token:
    kind: str          # han / punct / word / space / other
    text: str
    zy: str
    width: float


class Typesetter:
    def __init__(self, painter, annotate: Callable[[str], List[dict]], options: LayoutOptions = None):
        """annotate(text) -> [{"char":..., "zy":...}, ...], one entry per character of text."""
        self.opts = options or LayoutOptions()
        self.painter = painter
        self.annotate = annotate

    # ---- text -> tokens ----
    def _tokens(self, text: str, size: float) -> List[Token]:
        items = self.annotate(text)
        toks: List[Token] = []
        i = 0
        while i < len(items):
            ch, zy = items[i]["char"], items[i]["zy"]
            if zy:
                toks.append(Token("han", ch, zy, self.painter.cell_width(size) + self.opts.char_gap))
            elif ch in FULLWIDTH_PUNCT:
                toks.append(Token("punct", ch, "", size + self.opts.char_gap))
            elif ch.isascii() and ch.isalnum():
                j = i
                while j + 1 < len(items) and items[j + 1]["char"].isascii() and items[j + 1]["char"].isalnum() and not items[j + 1]["zy"]:
                    j += 1
                word = "".join(it["char"] for it in items[i:j + 1])
                toks.append(Token("word", word, "", pdfmetrics.stringWidth(word, REGULAR, size) + size * 0.1))
                i = j
            elif ch == " ":
                toks.append(Token("space", ch, "", size * 0.3))
            else:
                toks.append(Token("other", ch, "", pdfmetrics.stringWidth(ch, REGULAR, size) + size * 0.08 + self.opts.char_gap))
            i += 1
        return toks

    @staticmethod
    def _break_lines(tokens: List[Token], avail: float, size: float) -> List[List[Token]]:
        lines: List[List[Token]] = [[]]
        w = 0.0
        for t in tokens:
            closing = t.kind == "punct" and t.text in CLOSING
            if w + t.width > avail and lines[-1] and not (closing and w + t.width <= avail + size):
                carry: List[Token] = []
                while lines[-1] and lines[-1][-1].kind == "punct" and lines[-1][-1].text in OPENING:
                    carry.insert(0, lines[-1].pop())      # an opening bracket doesn't end a line
                if closing and not carry:                 # nor does a closing mark start one (「…走吧！」: 吧！ goes down with 」)
                    while lines[-1] and lines[-1][-1].kind == "punct" and lines[-1][-1].text in CLOSING:
                        carry.insert(0, lines[-1].pop())
                    if len(lines[-1]) > 1:
                        carry.insert(0, lines[-1].pop())
                lines.append(carry)
                w = sum(x.width for x in carry)
            if t.kind == "space" and not lines[-1]:
                continue
            lines[-1].append(t)
            w += t.width
        return [ln for ln in lines if ln]

    # ---- one PageContent -> one or more output pages ----
    def _lines(self, flow, body, content_w, pc_width, avail) -> List[Line]:
        lines: List[Line] = []
        for e in flow:
            if isinstance(e, ImageBlock):        # Image kept in reading order (table): enlarged proportionally (up to 1.5x) to page width, never distorted
                w = min(content_w, e.width_pt * INLINE_IMAGE_MAX_ENLARGE)
                h = w * e.height_pt / e.width_pt
                if h > avail * 0.9:
                    w, h = w * avail * 0.9 / h, avail * 0.9
                lines.append(Line([], self.opts.body_pt, "left", h + self.opts.body_pt * 0.4, image=e, img_w=w, img_h=h))
                continue
            ratio = min(SIZE_RATIO_MAX, max(SIZE_RATIO_MIN, e.size / body))
            size = self.opts.body_pt * ratio
            if ratio > 1:
                size = min(size, max(self.opts.body_pt, HEADING_MAX_PT))
            block = self._break_lines(self._tokens(e.text, size), content_w, size)
            for k, ln in enumerate(block):
                annotated = any(t.kind == "han" for t in ln)
                h = size * (self.opts.line_height if annotated else self.opts.line_height * LINE_HEIGHT_PLAIN / LINE_HEIGHT_ANNOTATED)
                if k == len(block) - 1:
                    h += size * 0.7
                lines.append(Line(ln, size, e.align, h))
        return lines

    @staticmethod
    def _paginate(lines: List[Line], first_cap: float, cap: float) -> List[List[Line]]:
        pages: List[List[Line]] = [[]]
        used, limit = 0.0, first_cap
        for ln in lines:
            if used + ln.height > limit and pages[-1]:
                pages.append([])
                used, limit = 0.0, cap
            pages[-1].append(ln)
            used += ln.height
        # Don't leave the last page with only one or two lines: borrow lines from the end of the previous page
        while len(pages) > 1 and len(pages[-1]) < MIN_LINES_LAST_PAGE and len(pages[-2]) > 1:
            pages[-1].insert(0, pages[-2].pop())
        return pages

    def render(self, pages: List[PageContent], out_path: str, progress=None) -> List[int]:
        """Return how many output pages each source page produced; when text-only pages are merged the group's pages are counted on its first source page."""
        register_fonts()
        body = body_font_size(pages)
        W, H = A4
        content_w = W - 2 * MARGIN
        avail = H - 2 * MARGIN
        gap = self.opts.body_pt * 0.6
        c = canvas.Canvas(out_path, pagesize=A4)
        counts = [0] * len(pages)

        groups = list(merge_text_pages(pages))
        for gi, (pc, first) in enumerate(groups):
            if progress:
                progress("write", gi, len(groups))
            lines = self._lines(pc.flow if pc.flow is not None else pc.texts, body, content_w, pc.width, avail)
            text_h = sum(l.height for l in lines)

            # Image: scaled proportionally from its source size; natural height capped at 60% of the available height
            sized = []
            for im in pc.images:
                w = content_w * min(1.0, max(0.2, im.width_pt / pc.width))
                sized.append([im, w, w * im.height_pt / im.width_pt])
            nat_h = sum(h for _, _, h in sized) + gap * max(0, len(sized) - 1)
            if nat_h > avail * IMAGE_MAX_HEIGHT_FRACTION and not lines:
                cap_h = avail            # image-only page: may use the whole page
            else:
                cap_h = avail * IMAGE_MAX_HEIGHT_FRACTION
            img_h = min(nat_h, cap_h)
            sep = gap if sized and lines else 0.0

            first_cap = avail - (img_h + sep if sized else 0)
            if sized and lines and text_h > first_cap:
                # Doesn't fit: shrink the image first (down to 1/3 of the page height; no shrinking if it is naturally smaller)
                floor = min(img_h, H * IMAGE_MIN_HEIGHT_FRACTION)
                want = max(floor, avail - sep - text_h)
                img_h = min(img_h, want)
                first_cap = avail - img_h - sep
                chunks = self._paginate(lines, first_cap, avail)
                # Overflow is small -> to avoid a page with only one or two lines, shrink the image further to squeeze back onto the same page
                if len(chunks) > 1 and sum(len(ch) for ch in chunks[1:]) < MIN_LINES_LAST_PAGE:
                    if avail - sep - text_h >= H * IMAGE_SQUEEZE_FLOOR:
                        img_h = avail - sep - text_h
                        first_cap = avail - img_h - sep
                        chunks = self._paginate(lines, first_cap, avail)
            else:
                chunks = self._paginate(lines, first_cap, avail) if lines else [[]]

            scale = (img_h / nat_h) if (sized and nat_h > 0) else 1.0
            y = H - MARGIN
            for im, w, h in sized:
                w, h = w * scale, h * scale
                c.drawImage(ImageReader(io.BytesIO(im.jpeg)), MARGIN + (content_w - w) / 2, y - h, w, h)
                y -= h + gap * scale
            for ci, chunk in enumerate(chunks):
                if ci > 0:
                    c.showPage()
                    y = H - MARGIN
                self._draw_lines(c, chunk, y, content_w)
            counts[first] = len(chunks)
            c.showPage()
        c.save()
        if progress:
            progress("write", len(groups), len(groups))
        return counts

    def _draw_lines(self, c, lines: List[Line], y: float, content_w: float) -> None:
        for ln in lines:
            if ln.image is not None:
                c.drawImage(ImageReader(io.BytesIO(ln.image.jpeg)), MARGIN + (content_w - ln.img_w) / 2, y - ln.img_h, ln.img_w, ln.img_h)
                y -= ln.height
                continue
            size = ln.size
            line_w = sum(t.width for t in ln.tokens)
            x = MARGIN + ((content_w - line_w) / 2 if ln.align == "center" else 0)
            base = y - size * 1.1
            for t in ln.tokens:
                c.setFont(REGULAR, size)
                c.setFillColor(colors.black)
                if t.kind == "han":
                    c.drawString(x, base, t.text)
                    self.painter.draw(c, x, base, size, t.zy)
                elif t.kind != "space":
                    c.drawString(x, base, t.text)
                x += t.width
            y -= ln.height
