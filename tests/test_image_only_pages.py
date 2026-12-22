"""Pages that are only a picture (scans) are copied as they are and reported in the notes."""
import os
import tempfile
import unittest

import fitz

from zhuyin.pipeline import convert_pdf


def make_pdf(path, kinds):
    pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 300, 420), False)
    pix.set_rect(pix.irect, (225, 225, 225))
    d = fitz.open()
    for i, kind in enumerate(kinds):
        p = d.new_page()
        if kind in ("text", "both"):
            p.insert_text((72, 500 if kind == "both" else 100), f"這是第{i + 1}頁，小熊走在路上。", fontname="china-t", fontsize=16)
        if kind in ("image", "both"):
            p.insert_image(p.rect if kind == "image" else fitz.Rect(72, 60, 300, 300), pixmap=pix)
    d.save(path)


class ImageOnlyPagesTest(unittest.TestCase):
    def convert(self, kinds, **kw):
        with tempfile.TemporaryDirectory() as t:
            src, out = os.path.join(t, "in.pdf"), os.path.join(t, "out.pdf")
            make_pdf(src, kinds)
            return convert_pdf(src, out, **kw)

    def test_mixed_file_reports_the_scanned_pages_and_converts_the_rest(self):
        r = self.convert(["text", "image", "image", "text"])
        self.assertEqual(r["status"], "success")
        self.assertEqual(r["notes"]["image_only_pages"], [2, 3])
        self.assertEqual(r["output_pages"], 4)

    def test_pages_with_text_are_never_listed(self):
        r = self.convert(["text", "both", "text"])           # a picture book page: image and text
        self.assertEqual(r["notes"]["image_only_pages"], [])

    def test_text_only_file(self):
        self.assertEqual(self.convert(["text", "text"])["notes"]["image_only_pages"], [])

    def test_page_selection_is_respected(self):
        r = self.convert(["text", "image", "text", "image"], pages="1-3")
        self.assertEqual(r["notes"]["image_only_pages"], [2])


if __name__ == "__main__":
    unittest.main()
