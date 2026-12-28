"""Text extraction on a page where /ActualText tags pile characters up on one spot (a Word export)."""
import fitz

from zhuyin import pdf_service as ps


def _raw(xs, widths, text):
    chars = [{"c": c, "origin": (x, 100), "bbox": (x, 90, x + w, 102)} for c, x, w in zip(text, xs, widths)]
    return {"blocks": [{"lines": [{"spans": [{"chars": chars}]}]}]}


class FakePage:
    def __init__(self, plain, ignored):
        self.plain, self.ignored = plain, ignored

    def get_text(self, kind, flags=None):
        return self.ignored if flags and flags & fitz.TEXT_IGNORE_ACTUALTEXT else self.plain


def test_piled_up_characters_are_read_glyph_by_glyph():
    piled = _raw([10, 22, 34, 34, 34, 34], [12, 12, 12, 0, 0, 0], "學員如有不當")
    spread = _raw([10, 22, 34, 46, 58, 70], [12] * 6, "學員如有不當")
    assert ps._stacked(piled) and not ps._stacked(spread)
    assert ps.page_text(FakePage(piled, spread), "rawdict") is spread


def test_the_tags_stay_when_without_them_the_characters_cant_be_read():
    piled = _raw([10, 22, 34, 34, 34, 34], [12, 12, 12, 0, 0, 0], "學員如有不當")
    garbled = _raw([10, 22, 34, 46, 58, 70], [12] * 6, "學員")
    assert ps.page_text(FakePage(piled, garbled), "rawdict") is piled


def test_an_ordinary_page_is_read_as_before():
    spread = _raw([10, 22, 34], [12] * 3, "小狐狸")
    page = FakePage(spread, None)
    assert ps.page_text(page, "rawdict") is spread
