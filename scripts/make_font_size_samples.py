#!/usr/bin/env python3
"""Using the first page of 02_story, produce one PDF each at body sizes 18, 20 and 22 pt, to print and compare (the default size is unchanged).
Usage (from the repo root)：.venv/bin/python scripts/make_font_size_samples.py"""
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import zhuyin.layout as layout
from zhuyin.document_extractor import extract_document
from zhuyin.nlp_service import get_pinyin
from zhuyin.zhuyin_painter import StackedZhuyinPainter

OUT = ROOT / "test_output" / "font_size_samples"
OUT.mkdir(parents=True, exist_ok=True)
default = layout.BODY_PT
pages = extract_document(str(ROOT / "eval" / "02_story.pdf"), pages="1")
for pt in (18, 20, 22):
    layout.BODY_PT = pt
    n = layout.Typesetter(StackedZhuyinPainter(), lambda t: get_pinyin([t])[0]).render(pages, str(OUT / f"02_p1_{pt}pt.pdf"))
    print(f"{pt} pt (zhuyin {pt * StackedZhuyinPainter.SYMBOL_SIZE:.1f} pt) -> {sum(n)} pages")
layout.BODY_PT = default
