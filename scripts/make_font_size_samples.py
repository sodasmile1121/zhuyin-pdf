#!/usr/bin/env python3
"""以 02_story 第一頁，用內文 18、20、22 pt 各產生一份 PDF，方便印出來比較（不改預設字級）。
用法（在 repo 根目錄）：.venv/bin/python scripts/make_font_size_samples.py"""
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
    print(f"{pt} pt（注音 {pt * StackedZhuyinPainter.SYMBOL_SIZE:.1f} pt）→ 輸出 {sum(n)} 頁")
layout.BODY_PT = default
