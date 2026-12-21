#!/usr/bin/env python3
"""List how each source page was classified (normal page / spread), how many pages each produced, and check the reading order of 01.
Usage (from the repo root)：.venv/bin/python scripts/report_layout.py [檔名.pdf]"""
import collections, re, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import fitz
from scripts.run_quality_test import find_pdf
from zhuyin.document_extractor import extract_document
from zhuyin.layout import Typesetter
from zhuyin.nlp_service import get_pinyin
from zhuyin.zhuyin_painter import StackedZhuyinPainter

name = sys.argv[1] if len(sys.argv) > 1 else "01_storyhasdrawings.pdf"
log = []
pcs = extract_document(str(find_pdf(name)), log)
TMP = str(Path(tempfile.mkdtemp()) / "report.pdf")
counts = Typesetter(StackedZhuyinPainter(), lambda t: get_pinyin([t])[0]).render(pcs, TMP)
by = collections.OrderedDict()
for pc, n in zip(pcs, counts):
    by.setdefault(pc.src_no, []).append((pc.kind, n, len(pc.images), len(pc.texts)))
print("source page -> classification / output pages / images / text blocks")
for k, v in by.items():
    print(f"  {k:>2}: " + "；".join(f"{kind} {n} pages, {im} images, {tx} text" for kind, n, im, tx in v))
print("total output pages", sum(counts))
print("fallback regions (kept as images as is):", len(log))
for r in log:
    print(f"  source page {r['src_no']} [{r['reason']}] bbox={r['bbox']} inside_image={r['inside_image']} text={r['text'][:30]!r}")
d = fitz.open(TMP)
txt = "".join(re.sub(r"[ㄅ-ㄩˊˇˋ˙ \n]", "", p.get_text()) for p in d)
def pos(s): return txt.find(s)
if name.startswith("01"):
    for a, b in (("明天就要開學了", "媽媽聽了，要他們別難過"), ("我國於民國103年", "讓孩子們瞭解對於")):
        print(f"order check: '{a}' @{pos(a)} comes before '{b}' @{pos(b)} ->", 0 <= pos(a) < pos(b))
