"""How zhuyin is drawn (vertical, to the right of the character).

Layout (layout.py) uses this class only through cell_width() and draw().
To switch to a zhuyin font later (option B), just swap in a class with the same two methods.

Tone-mark positions are provisional (see the constants below) until compared against photos of Taiwanese textbooks.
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
    """Vertical zhuyin, following the MOE "國語注音符號手冊" (Mandarin Phonetic Symbols Handbook):
    - Proportions (character = 1): a vertical zhuyin group is 1.0 high x 0.5 wide; a single symbol is about 0.3 x 0.3
    - First tone unmarked; tones 2, 3, 4 go at the upper right of the last symbol; the neutral-tone dot goes above the whole group
    """
    SYMBOL_SIZE = 0.30        # single symbol (9:30)
    GROUP_HEIGHT = 1.0        # group height (30:30)
    GROUP_WIDTH = 0.5         # group width (15:30), including the tone column
    GAP_AFTER_CHAR = 0.08     # between the character and the zhuyin
    PAD_AFTER = 0.18          # space after the zhuyin, before the next character (so the tone mark doesn't look like part of the next character)
    # The following are visual fine-tuning parameters (unit: symbol font size); they depend on where the font puts its tone glyphs
    TONE_RAISE = 0.30         # tone mark raised above the baseline of the last symbol
    TONE_GAP = 0.04           # horizontal gap between tone mark and symbol column (in character font size)
    DOT_GLYPH_OFFSET = 0.65   # height of the neutral-dot glyph's centre above its baseline (symbol font size units; font-dependent)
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

    def draw(self, c, x: float, y: float, size: float, zy: str, zsize: float = None) -> None:
        """x: left edge of the character; y: its baseline. The zhuyin group is as tall as the character box and vertically aligned.
        zsize: the zhuyin's own size when it must not follow the character's (字旁注音 keeps it readable beside a small character)."""
        symbols, tone, neutral = self.split(zy)
        zs = zsize or size * self.SYMBOL_SIZE
        col_x = x + size * (1 + self.GAP_AFTER_CHAR)
        center_y = y + size * 0.38                      # centre of the character box (Noto's em-box centre is about 0.38 em above the baseline)
        top = center_y + len(symbols) * zs / 2          # symbols stacked vertically, centred in the group box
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
            # Neutral dot: above the whole group (near the top of the group box; above the top symbol when there are many)
            dot_center = max(center_y + size * self.GROUP_HEIGHT / 2 - size * 0.08, top + size * 0.08)
            dot_w = c.stringWidth("˙", MEDIUM, zs)
            c.drawString(col_x + (zs - dot_w) / 2, dot_center - zs * self.DOT_GLYPH_OFFSET, "˙")
