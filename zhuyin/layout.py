"""排版：斷行、換頁、圖片位置。不管注音怎麼畫（交給 painter）。"""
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
LINE_HEIGHT_ANNOTATED = 1.95
LINE_HEIGHT_PLAIN = 1.5
IMAGE_MAX_HEIGHT_FRACTION = 0.6   # 圖片區自然大小的上限（佔可用高度）
IMAGE_MIN_HEIGHT_FRACTION = 1 / 3  # 為了擠進同一頁，圖片最小縮到頁高的 1/3
IMAGE_SQUEEZE_FLOOR = 0.15         # 只為避免「只剩一兩行字的頁面」時，才允許縮到這個比例
MIN_LINES_LAST_PAGE = 3
INLINE_IMAGE_MAX_ENLARGE = 1.5     # 留在閱讀順序裡的圖片（表格）最多放大幾倍


@dataclass
class Line:
    tokens: list
    size: float
    align: str
    height: float          # 含段落間距
    image: object = None   # 不是文字行，而是留在閱讀順序裡的圖片（有框線的表格）
    img_w: float = 0.0
    img_h: float = 0.0


@dataclass
class Token:
    kind: str          # han / punct / word / space / other
    text: str
    zy: str
    width: float


class Typesetter:
    def __init__(self, painter, annotate: Callable[[str], List[dict]]):
        """annotate(text) -> [{"char":..., "zy":...}, ...]，與 text 逐字對應。"""
        self.painter = painter
        self.annotate = annotate

    # ---- 文字 → token ----
    def _tokens(self, text: str, size: float) -> List[Token]:
        items = self.annotate(text)
        toks: List[Token] = []
        i = 0
        while i < len(items):
            ch, zy = items[i]["char"], items[i]["zy"]
            if zy:
                toks.append(Token("han", ch, zy, self.painter.cell_width(size)))
            elif ch in FULLWIDTH_PUNCT:
                toks.append(Token("punct", ch, "", size))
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
                toks.append(Token("other", ch, "", pdfmetrics.stringWidth(ch, REGULAR, size) + size * 0.08))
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
                    carry.insert(0, lines[-1].pop())      # 開括號不放行尾
                lines.append(carry)
                w = sum(x.width for x in carry)
            if t.kind == "space" and not lines[-1]:
                continue
            lines[-1].append(t)
            w += t.width
        return [ln for ln in lines if ln]

    # ---- 一份 PageContent → 一到多個輸出頁 ----
    def _lines(self, flow, body, content_w, pc_width, avail) -> List[Line]:
        lines: List[Line] = []
        for e in flow:
            if isinstance(e, ImageBlock):        # 留在閱讀順序裡的圖片（表格）：等比例放大（最多 1.5 倍）到頁寬，不變形
                w = min(content_w, e.width_pt * INLINE_IMAGE_MAX_ENLARGE)
                h = w * e.height_pt / e.width_pt
                if h > avail * 0.9:
                    w, h = w * avail * 0.9 / h, avail * 0.9
                lines.append(Line([], BODY_PT, "left", h + BODY_PT * 0.4, image=e, img_w=w, img_h=h))
                continue
            ratio = min(SIZE_RATIO_MAX, max(SIZE_RATIO_MIN, e.size / body))
            size = BODY_PT * ratio
            block = self._break_lines(self._tokens(e.text, size), content_w, size)
            for k, ln in enumerate(block):
                annotated = any(t.kind == "han" for t in ln)
                h = size * (LINE_HEIGHT_ANNOTATED if annotated else LINE_HEIGHT_PLAIN)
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
        # 最後一頁不要只剩一兩行：從前一頁尾端借行
        while len(pages) > 1 and len(pages[-1]) < MIN_LINES_LAST_PAGE and len(pages[-2]) > 1:
            pages[-1].insert(0, pages[-2].pop())
        return pages

    def render(self, pages: List[PageContent], out_path: str) -> List[int]:
        """回傳每份 PageContent 實際輸出的頁數。"""
        register_fonts()
        body = body_font_size(pages)
        W, H = A4
        content_w = W - 2 * MARGIN
        avail = H - 2 * MARGIN
        gap = BODY_PT * 0.6
        c = canvas.Canvas(out_path, pagesize=A4)
        counts: List[int] = []

        for pc in pages:
            lines = self._lines(pc.flow if pc.flow is not None else pc.texts, body, content_w, pc.width, avail)
            text_h = sum(l.height for l in lines)

            # 圖片：依來源大小等比例縮放，自然高度上限為可用高度的 60%
            sized = []
            for im in pc.images:
                w = content_w * min(1.0, max(0.2, im.width_pt / pc.width))
                sized.append([im, w, w * im.height_pt / im.width_pt])
            nat_h = sum(h for _, _, h in sized) + gap * max(0, len(sized) - 1)
            if nat_h > avail * IMAGE_MAX_HEIGHT_FRACTION and not lines:
                cap_h = avail            # 只有圖片的頁面：可以用滿一頁
            else:
                cap_h = avail * IMAGE_MAX_HEIGHT_FRACTION
            img_h = min(nat_h, cap_h)
            sep = gap if sized and lines else 0.0

            first_cap = avail - (img_h + sep if sized else 0)
            if sized and lines and text_h > first_cap:
                # 放不下：先把圖片縮小（最小到頁高 1/3，自然就更小則不縮）
                floor = min(img_h, H * IMAGE_MIN_HEIGHT_FRACTION)
                want = max(floor, avail - sep - text_h)
                img_h = min(img_h, want)
                first_cap = avail - img_h - sep
                chunks = self._paginate(lines, first_cap, avail)
                # 溢出很少 → 為了避免只剩一兩行字的頁面，優先把圖片縮得更小擠回同一頁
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
            counts.append(len(chunks))
            c.showPage()
        c.save()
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
