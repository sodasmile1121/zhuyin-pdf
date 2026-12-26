"""Layout numbers chosen by the user (font size, line height, character gap) and the preview endpoint."""
import fitz

import tests.test_api as t
from zhuyin.layout import LayoutOptions
from zhuyin.pipeline import convert_pdf

LONG = "小熊撐著一把又大又紅的雨傘，慢慢地走回家。" * 12


def _pages(tmp_path, **opts):
    src = tmp_path / "in.pdf"
    doc = fitz.open()
    page = doc.new_page()
    for i in range(30):                                   # 30 short paragraphs, enough to fill about two output pages
        page.insert_text((50, 40 + i * 24), "小熊撐著一把又大又紅的雨傘，慢慢地走回家。", fontname="china-t", fontsize=14)
    src.write_bytes(doc.tobytes())
    out = tmp_path / "out.pdf"
    convert_pdf(str(src), str(out), options=LayoutOptions(**opts) if opts else None, mode="reflow")
    return fitz.open(str(out))


def test_defaults_unchanged(tmp_path):
    a, b = _pages(tmp_path), _pages(tmp_path, body_pt=18, line_height=1.95, char_gap=0)
    assert len(a) == len(b) and a[0].get_text() == b[0].get_text()
    assert a[0].get_pixmap(dpi=40).samples == b[0].get_pixmap(dpi=40).samples


def test_bigger_font_or_spacing_needs_more_room(tmp_path):
    base = len(_pages(tmp_path))
    assert len(_pages(tmp_path, body_pt=28)) > base
    assert len(_pages(tmp_path, line_height=3.0)) > base
    assert len(_pages(tmp_path, char_gap=10)) > base
    assert len(_pages(tmp_path, body_pt=14, line_height=1.5)) <= base


def test_validate_ranges():
    for bad in (dict(body_pt=9), dict(body_pt=41), dict(line_height=1.2), dict(line_height=4.1), dict(char_gap=-1), dict(char_gap=21), dict(body_pt=float("nan"))):
        try:
            LayoutOptions(**bad).validate()
        except ValueError:
            continue
        raise AssertionError(bad)
    LayoutOptions().validate()
    LayoutOptions(body_pt=10, line_height=1.3, char_gap=0).validate()
    LayoutOptions(body_pt=40, line_height=4.0, char_gap=20).validate()


class TestApi(t.ApiTest):
    def test_convert_with_options_and_bad_options(self):
        ok = self.client.post("/api/convert?font_pt=24&line_height=2.4&char_gap=3", content=t.make_pdf(1), headers=t.PDF)
        assert ok.status_code == 200, ok.text
        for q in ("font_pt=99", "line_height=abc", "char_gap=-2"):
            r = self.client.post("/api/convert?" + q, content=t.make_pdf(1), headers=t.PDF)
            assert r.status_code == 422 and self.error_code(r) == "invalid_options", (q, r.text)

    def test_preview_returns_jpeg_and_skips_quota(self):
        settings = t.Settings(storage_dir=self.settings.storage_dir, mp_start="fork", daily_limit_per_ip=1, daily_limit_global=0)
        client = t.TestClient(t.create_app(settings))
        for _ in range(4):                                   # more previews than the daily quota would allow
            r = client.post("/api/preview?font_pt=22", content=t.make_pdf(1), headers=t.PDF)
            assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg" and r.content[:2] == b"\xff\xd8"
            assert int(r.headers["x-output-pages"]) >= 1
        assert client.post("/api/convert", content=t.make_pdf(1), headers=t.PDF).status_code == 200   # quota still intact

    def test_preview_errors(self):
        assert self.client.post("/api/preview?font_pt=5", content=t.make_pdf(1), headers=t.PDF).status_code == 422
        assert self.error_code(self.client.post("/api/preview", content=b"hello", headers=t.PDF)) == "not_pdf"
        blank = fitz.open(); blank.new_page()
        assert self.error_code(self.client.post("/api/preview", content=blank.tobytes(), headers=t.PDF)) == "blank_page"
        r = self.client.post("/api/preview", content=t.make_scanned(), headers=t.PDF)      # a picture-only page is shown as it is
        assert r.status_code == 200 and r.headers["x-image-only"] == "1" and r.content[:2] == b"\xff\xd8"
        assert self.error_code(self.client.post("/api/preview?pages=9", content=t.make_pdf(1), headers=t.PDF)) == "page_selection_invalid"


def test_headings_stop_growing_at_36pt(tmp_path):
    out = tmp_path / "out.pdf"
    convert_pdf("eval/02_story.pdf", str(out), options=LayoutOptions(body_pt=32, line_height=3, char_gap=10), mode="reflow")
    sizes = [s["size"] for p in fitz.open(str(out)) for b in p.get_text("dict")["blocks"] for l in b.get("lines", []) for s in l["spans"]]
    assert max(sizes) <= 36.01 and 32 in [round(x) for x in sizes]


def test_a_closing_mark_never_starts_a_line():
    from zhuyin.layout import Typesetter, CLOSING
    from zhuyin.zhuyin_painter import StackedZhuyinPainter
    ts = Typesetter(StackedZhuyinPainter(), lambda text: [{"char": c, "zy": ""} for c in text], LayoutOptions())
    toks = ts._tokens("小熊笑著說：「我們一起走吧！」", 18)
    for avail in range(150, 330, 7):
        lines = ts._break_lines(toks, avail, 18)
        assert all(ln[0].text not in CLOSING for ln in lines[1:]), avail
