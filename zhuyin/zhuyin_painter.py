"""注音的畫法（直式，放在字的右邊）。

排版（layout.py）只透過 cell_width() 和 draw() 這兩個方法使用這個類別。
之後要換成注音字型（方案 B），只要換一個有同樣兩個方法的類別。

聲調符號位置目前是暫定值（見下方常數），等臺灣國語課本的照片對照後再調。
"""
import os
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.lib import colors

_FONT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fonts")
REGULAR = "NotoSansTC-Regular"
MEDIUM = "NotoSansTC-Medium"


def register_fonts():
    for name in (REGULAR, MEDIUM):
        if name not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(TTFont(name, os.path.join(_FONT_DIR, f"{name}.ttf")))


class StackedZhuyinPainter:
    """直式注音，依教育部《國語注音符號手冊》：
    - 比例（漢字 = 1）：直式注音整組 高 1.0 × 寬 0.5；單一符號約 0.3 × 0.3
    - 一聲不標；二、三、四聲標在「最後一個注音符號的右上方」；輕聲點標在「整組注音的上方」
    """
    SYMBOL_SIZE = 0.30        # 單一符號（9:30）
    GROUP_HEIGHT = 1.0        # 整組高度（30:30）
    GROUP_WIDTH = 0.5         # 整組寬度（15:30），含聲調欄
    GAP_AFTER_CHAR = 0.08     # 漢字與注音之間
    PAD_AFTER = 0.18          # 注音後面、下一個字之前的留白（避免聲調看起來像下一個字的一部分）
    # 以下是「視覺微調」參數（單位：符號字級），因字型的聲調字形位置而異
    TONE_RAISE = 0.30         # 聲調符號相對最後一個符號基線再往上
    TONE_GAP = 0.04           # 聲調符號與符號欄的水平間距（以漢字字級計）
    DOT_GLYPH_OFFSET = 0.65   # 輕聲點字形中心高於其基線的量（符號字級單位，依字型而定）
    COLOR = colors.HexColor("#222222")

    def cell_width(self, size: float) -> float:
        return size * (1 + self.GAP_AFTER_CHAR + self.GROUP_WIDTH + self.PAD_AFTER)

    @staticmethod
    def split(zy: str):
        neutral = zy.startswith("˙") or zy.endswith("˙")
        z = zy.replace("˙", "")
        tone = z[-1] if z and z[-1] in "ˊˇˋ" else ""
        symbols = list(z[:-1] if tone else z)
        return symbols, tone, neutral

    def draw(self, c, x: float, y: float, size: float, zy: str) -> None:
        """x：漢字左緣；y：漢字基線。注音整組與漢字方框等高、垂直對齊。"""
        symbols, tone, neutral = self.split(zy)
        zs = size * self.SYMBOL_SIZE
        col_x = x + size * (1 + self.GAP_AFTER_CHAR)
        center_y = y + size * 0.38                      # 漢字方框中心（Noto 的 em 方框中心約在基線上 0.38 em）
        top = center_y + len(symbols) * zs / 2          # 符號直排、在整組方框內垂直置中
        c.setFont(MEDIUM, zs)
        c.setFillColor(self.COLOR)
        baselines = []
        for i, sym in enumerate(symbols):
            base = top - (i + 1) * zs + zs * 0.12
            baselines.append(base)
            c.drawString(col_x + (zs - c.stringWidth(sym, MEDIUM, zs)) / 2, base, sym)
        if tone and baselines:
            c.drawString(col_x + zs + size * self.TONE_GAP, baselines[-1] + zs * self.TONE_RAISE, tone)
        if neutral and baselines:
            # 輕聲點：在整組注音上方（整組方框頂端附近；符號較多時在符號頂端之上）
            dot_center = max(center_y + size * self.GROUP_HEIGHT / 2 - size * 0.08, top + size * 0.08)
            dot_w = c.stringWidth("˙", MEDIUM, zs)
            c.drawString(col_x + (zs - dot_w) / 2, dot_center - zs * self.DOT_GLYPH_OFFSET, "˙")
