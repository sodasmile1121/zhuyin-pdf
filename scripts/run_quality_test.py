#!/usr/bin/env python3
"""Local quality-evaluation script.

Usage (from the repo root):
    .venv/bin/python scripts/run_quality_test.py

Input: eval/ (original test sets, under version control: 02-08 and the answer keys)
       and test_pdfs/ (copyrighted readings, never committed: 01). Skipped when test_pdfs/ is missing or empty.
Output (all in test_output/):
    <original name>.pdf       the zhuyin version
    polyphone_report.csv      polyphone report
    run_summary.csv           run record for each PDF
    accuracy_errors_NN.csv    wrong answers per dataset
    summary.md                human-readable summary (accuracy, special cases)
"""
import csv
import json
import io
import re
import sys
import time
import traceback
import unicodedata
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import fitz  # noqa: E402
from pypinyin import pinyin, Style  # noqa: E402

from zhuyin.pipeline import convert_pdf  # noqa: E402
from zhuyin.nlp_service import get_pinyin  # noqa: E402
from zhuyin.pdf_service import extract_text_from_pdf, clean_text  # noqa: E402

EVAL_DIR = ROOT / "eval"
TEST_DIR = ROOT / "test_pdfs"
PRIVATE_DIR = ROOT / "eval_private"   # The final validation set (09) lives here: not in git, not public
OUT_DIR = ROOT / "test_output"
ANSWER_KEY_CANDIDATES = [EVAL_DIR / "06_polyphone_answer_key.csv"]


def all_pdfs():
    """All PDFs in eval/ and test_pdfs/, sorted by name (test_pdfs/ is skipped if missing)."""
    return sorted([p for d in (EVAL_DIR, PRIVATE_DIR, TEST_DIR) if d.is_dir() for p in d.glob("*.pdf")],
                  key=lambda p: p.name)


def find_pdf(name):
    for d in (EVAL_DIR, PRIVATE_DIR, TEST_DIR):
        if (d / name).exists():
            return d / name
    return None
CONTEXT = 5
BOPOMOFO_RE = re.compile(r"[㄀-ㄯㆠ-ㆿˇˊˋ˙]")


def is_cjk(ch):
    return 0x4E00 <= ord(ch) <= 0x9FFF


def norm_zy(s):
    """pypinyin writes the neutral tone as ㄌㄜ˙ while the answer keys write ˙ㄌㄜ; normalise to the dot first."""
    s = s.strip()
    if s.endswith("˙"):
        s = "˙" + s[:-1]
    return s


# ---------- 1 + 3: batch conversion and run records ----------
def convert(pdf_path: Path, pages=None):
    rec = {"file": pdf_path.name, "success": False, "reason": "", "pages": 0,
           "total_sec": 0.0, "sec_per_page": 0.0, "output": ""}
    try:
        with fitz.open(pdf_path) as d:
            rec["pages"] = len(d)
            if d.is_encrypted:
                rec["reason"] = "encrypted"
                return rec
    except Exception as e:
        rec["reason"] = f"cannot open as PDF: {e}"
        return rec

    suffix = "" if not pages else "_p" + re.sub(r"[^0-9A-Za-z]+", "_", pages).strip("_")
    out_path = OUT_DIR / (pdf_path.stem + suffix + ".pdf")
    if out_path.exists():
        out_path.unlink()
    start = time.perf_counter()
    log = io.StringIO()
    try:
        # same as worker.run_translation_pipeline
        with redirect_stdout(log):
            convert_pdf(str(pdf_path), str(out_path), pages=pages)
        rec["total_sec"] = time.perf_counter() - start
        rec["sec_per_page"] = rec["total_sec"] / max(rec["pages"], 1)
        if not out_path.exists():
            rec["reason"] = ("worker reported success but produced no output file (the generator returned early on empty content, "
                             "log: " + log.getvalue().strip().replace("\n", " ") + ")")
        else:
            rec["success"] = True
            rec["output"] = str(out_path.relative_to(ROOT))
    except Exception as e:
        rec["total_sec"] = time.perf_counter() - start
        rec["sec_per_page"] = rec["total_sec"] / max(rec["pages"], 1)
        rec["reason"] = f"{type(e).__name__}: {e}"
        traceback.print_exc()
    return rec


# ---------- 2: polyphone report ----------
def polyphone_rows(pdf_path: Path):
    """Detect polyphones with pypinyin(heteronym=True): list a character if it has two or more readings.
    The reading the system chose comes from the worker's get_pinyin (identical to the output PDF)."""
    pages = extract_text_from_pdf(str(pdf_path))
    zy_pages = get_pinyin(pages)
    rows = []
    for pno, (text, items) in enumerate(zip(pages, zy_pages), start=1):
        for i, it in enumerate(items):
            if not it["zy"]:
                continue
            readings = pinyin(it["char"], style=Style.BOPOMOFO, heteronym=True, errors="ignore")
            readings = readings[0] if readings else []
            if len(set(readings)) < 2:
                continue
            ctx = f"{text[max(0, i - CONTEXT):i]}[{it['char']}]{text[i + 1:i + 1 + CONTEXT]}"
            rows.append([pdf_path.name, pno, it["char"], it["zy"], " / ".join(readings), ctx])
    return rows


# ---------- 4: accuracy ----------
# Accuracy datasets: 06, 07, 08 are dev sets (usable to find problems and design rules); 09 is the final validation set (measure once, never add rules for it)
DATASETS = [
    ("06 dev set", "06_polyphone_test.pdf", "06_polyphone_answer_key.csv"),
    ("07 dev set", "07_polyphone_holdout.pdf", "07_polyphone_holdout_answer_key.csv"),
    ("08 dev set", "08_polyphone_dev2.pdf", "08_polyphone_dev2_answer_key.csv"),
]
# 09 is the final validation set: measured only once, so it is not in the default list; it runs only with --final
FINAL_DATASET = ("09 final set", "09_polyphone_final.pdf", "09_polyphone_final_answer_key.csv")


def load_key(name="06_polyphone_answer_key.csv"):
    p = next((d / name for d in (EVAL_DIR, PRIVATE_DIR) if (d / name).exists()), EVAL_DIR / name)
    if not p.exists():
        raise FileNotFoundError(f"{name} not found")
    with open(p, encoding="utf-8-sig", newline="") as f:
        return p, list(csv.DictReader(f))


def locate_target(sentence, word, target, label):
    """Return the index of the target character in the sentence. Handles notes such as "數數（第一字）"."""
    nth = 0
    m = re.match(r"^(.*?)（(.*?)）$", word)          # bracketed note after the word, e.g. "數數（第二字）" or "垃圾（垃）"
    if m:
        word = m.group(1)
        mm = re.match(r"第(.)字", m.group(2))
        if mm:
            nth = {"一": 0, "二": 1}.get(mm.group(1), 0)
    w_at = sentence.find(word)
    if w_at < 0:
        return None
    hits = [i for i, c in enumerate(word) if c == target]
    if not hits:
        return None
    return w_at + hits[min(nth, len(hits) - 1)]


def accuracy(pdf_path: Path, key_name: str = "06_polyphone_answer_key.csv"):
    key_path, key = load_key(key_name)
    pages = extract_text_from_pdf(str(pdf_path))
    zy_pages = get_pinyin(pages)
    flat_text = "".join(pages)
    flat_items = [it for p in zy_pages for it in p]
    assert len(flat_text) == len(flat_items)

    correct, wrong, unmatched, detail = 0, [], [], []
    for row in key:
        sent = clean_text(row["句子"])  # same normalisation as the worker (keeps full-width punctuation)
        s_at = flat_text.find(sent)
        if s_at < 0:
            unmatched.append((row, "sentence not found in the PDF text"))
            continue
        t_at = locate_target(sent, row["詞"], row["目標字"], row)
        if t_at is None:
            unmatched.append((row, "word/target character not found in the sentence"))
            continue
        item = flat_items[s_at + t_at]
        if item["char"] != row["目標字"]:
            unmatched.append((row, f"alignment error: got '{item['char']}'"))
            continue
        got = norm_zy(item["zy"])
        accepted = {norm_zy(row["正確讀音"])}
        for alt in re.split(r"[、,，;；/\s]+", row.get("可接受讀音", "") or ""):   # the "acceptable readings" column added from 07 on
            if alt:
                accepted.add(norm_zy(alt))
        if "亦可接受" in row["備註"]:
            # Note example: "臺灣教科書慣用ㄏㄢˋ；讀ㄏㄜˊ亦可接受" -> take the zhuyin between "讀" and "亦可接受"
            m = re.search(r"讀([ㄅ-ㄩ˙ˊˇˋ]+)亦可接受", row["備註"])
            if m:
                accepted.add(norm_zy(m.group(1)))
        if got in accepted:
            correct += 1
        else:
            wrong.append([row["句號"], row["詞"], row["目標字"], row["正確讀音"], item["zy"], row["備註"]])
        detail.append({"句號": row["句號"], "詞": row["詞"], "目標字": row["目標字"], "系統": item["zy"], "對": got in accepted})
    return key_path, len(key), correct, wrong, unmatched, detail


def classify_error(target, note):
    """Roughly classify wrong answers: particle (得, 地) / tone sandhi (一, 不) / Taiwan reading / other. Review "other" by hand."""
    if target in "得地":
        return "particle (得, 地)"
    if target in "一不":
        return "tone sandhi"
    if "臺灣" in note:
        return "Taiwan reading"
    return "other"


def compare_runs(previous, current):
    """Items whose result changed since the previous run: [(label, 'wrong -> right' | 'right -> wrong' | 'reading changed', ...)]."""
    if not previous:
        return None
    key = lambda d: (d["句號"], d["詞"], d["目標字"])
    old = {key(d): d for d in previous}
    out = []
    for d in current:
        o = old.get(key(d))
        if o is None or (o["對"] == d["對"] and o["系統"] == d["系統"]):
            continue
        kind = "wrong -> RIGHT" if d["對"] and not o["對"] else "RIGHT -> WRONG" if o["對"] and not d["對"] else "reading changed"
        out.append((kind, d["句號"], d["詞"], d["目標字"], o["系統"], d["系統"]))
    return out


# ---------- 5: special cases ----------
def check_scanned(rec):
    pdf = find_pdf("05_scanned.pdf")
    if not pdf:
        return "(05_scanned.pdf not found)"
    with fitz.open(pdf) as d:
        chars = sum(len(p.get_text().strip()) for p in d)
        imgs = sum(len(p.get_images()) for p in d)
    lines = [f"- Input: {rec['pages']} pages, text-layer characters = {chars}, images = {imgs}",
             f"- Conversion result success={rec['success']}, output file exists={bool(rec['output'])}",
             f"- Message/reason: {rec['reason'] or '(none)'}"]
    return "\n".join(lines)


def check_worksheet():
    pdf = find_pdf("04_worksheet.pdf")
    out = OUT_DIR / "04_worksheet.pdf"
    if not pdf:
        return "(04_worksheet.pdf not found)"
    pages = extract_text_from_pdf(str(pdf))
    in_text = "".join(pages)
    in_bpmf = BOPOMOFO_RE.findall(in_text)
    lines = [f"- Input text layer: {len(in_text)} characters, of which {len(in_bpmf)} are zhuyin symbols/tone marks"]
    # find the "character + zhuyin" pattern
    ex = re.findall(r"[一-鿿][㄀-ㄯˇˊˋ˙]+", in_text)[:8]
    lines.append(f"- Examples of a character immediately followed by zhuyin in the input: {ex}")
    if not out.exists():
        lines.append("- Output file does not exist; cannot check")
        return "\n".join(lines)
    with fitz.open(out) as d:
        out_text = "".join(p.get_text() for p in d)
        out_bpmf = BOPOMOFO_RE.findall(out_text)
        fonts = {}
        for p in d:
            for b in p.get_text("dict")["blocks"]:
                for l in b.get("lines", []):
                    for s in l["spans"]:
                        if re.search(r"[ㄅ-ㄩ]", s["text"]):
                            fonts[s["font"]] = fonts.get(s["font"], 0) + 1
    lines.append(f"- Zhuyin symbols/tone marks in the output text layer: {len(out_bpmf)} (input: {len(in_bpmf)}; "
                 f"difference = zhuyin added by the system)")
    lines.append(f"- Fonts used by text spans containing zhuyin symbols: {fonts or 'none'}")
    # whether the existing zhuyin was treated as ordinary characters
    sample = [it for it in get_pinyin(pages)[0] if BOPOMOFO_RE.match(it["char"])][:5]
    lines.append(f"- Result of get_pinyin on the existing zhuyin symbols (char->zy): {[(s['char'], s['zy']) for s in sample]}")
    lines.append("- Visual check: see _check_04_worksheet_out.png. Existing zhuyin symbols should display normally (not ■); bordered tables are kept whole as images")
    return "\n".join(lines)


def render_check_pngs():
    """Render the first page of the 04 input/output to PNG for manual viewing."""
    for name in ("04_worksheet",):
        for tag, path in (("in", find_pdf(f"{name}.pdf") or Path("/nonexistent")), ("out", OUT_DIR / f"{name}.pdf")):
            if path.exists():
                with fitz.open(path) as d:
                    d[0].get_pixmap(dpi=80).save(str(OUT_DIR / f"_check_{name}_{tag}.png"))


def main():
    """Usage: run_quality_test.py [--only name.pdf] [--pages "1-3, 10"]
    With --only / --pages it only converts, with no report or accuracy (used to verify page selection)."""
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", help="only process this file name (in eval/ or test_pdfs/)")
    ap.add_argument("--pages", help="source PDF pages to convert, e.g. \"1-5, 8, 10-12\"")
    ap.add_argument("--final", action="store_true", help="also measure the final validation set (09). Only once! Never tune rules for it")
    args = ap.parse_args()
    OUT_DIR.mkdir(exist_ok=True)
    if args.only or args.pages:
        for p in ([find_pdf(args.only)] if args.only else all_pdfs()):
            r = convert(p, args.pages)
            print(f"{p.name}: {'success' if r['success'] else 'failure'} output={r['output']} {r['reason']}")
        return
    pdfs = all_pdfs()
    if not pdfs:
        sys.exit("no PDFs in eval/ or test_pdfs/")

    records = []
    for p in pdfs:
        print(f"Converting {p.name} ...", flush=True)
        records.append(convert(p))

    with open(OUT_DIR / "run_summary.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["file", "success", "failure reason", "pages", "total seconds", "seconds per page", "output file"])
        for r in records:
            w.writerow([r["file"], "success" if r["success"] else "failure", r["reason"], r["pages"],
                        f"{r['total_sec']:.2f}", f"{r['sec_per_page']:.2f}", r["output"]])

    poly = []
    for p in pdfs:
        try:
            poly += polyphone_rows(p)
        except Exception as e:
            print(f"Polyphone report skipped {p.name}: {e}")
    with open(OUT_DIR / "polyphone_report.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["file", "page", "character", "reading chosen", "all possible readings", "context (5 characters each side, [ ] marks the character)"])
        w.writerows(poly)

    results, flips = {}, {}
    for label, pdf_name, key_name in DATASETS + ([FINAL_DATASET] if args.final else []):
        pdf = find_pdf(pdf_name)
        if not pdf:
            continue
        key_path, total, correct, wrong, unmatched, detail = accuracy(pdf, key_name)
        results[label] = (pdf_name, key_path, total, correct, wrong, unmatched)
        tag = label[:2]
        with open(OUT_DIR / f"accuracy_errors_{tag}.csv", "w", encoding="utf-8-sig", newline="") as f:
            w = csv.writer(f)
            w.writerow(["sentence no.", "word", "target character", "correct reading", "system reading", "note", "category"])
            w.writerows([r + [classify_error(r[2], r[5])] for r in wrong])
        detail_path = OUT_DIR / f"accuracy_detail_{tag}.json"
        if label != FINAL_DATASET[0]:       # never list individual items of the final validation set
            flips[label] = compare_runs(json.loads(detail_path.read_text(encoding="utf-8")) if detail_path.exists() else None, detail)
        detail_path.write_text(json.dumps(detail, ensure_ascii=False, indent=1), encoding="utf-8")

    render_check_pngs()
    by_name = {r["file"]: r for r in records}
    md = ["# Test summary\n", "## Results per file\n",
          "| file | result | pages | total sec | sec per page | note |", "|---|---|---|---|---|---|"]
    for r in records:
        md.append(f"| {r['file']} | {'success' if r['success'] else 'failure'} | {r['pages']} | "
                  f"{r['total_sec']:.2f} | {r['sec_per_page']:.2f} | {r['reason']} |")
    for label in sorted(results, reverse=True):          # newest datasets first
        pdf_name, key_path, total, correct, wrong, unmatched = results[label]
        md.append(f"\n## Accuracy: {label} ({pdf_name}, answer key: {key_path.relative_to(ROOT)})\n")
        md.append(f"- Correct {correct} / {total} = **{correct / total:.1%}** (denominator = rows in the answer key; {len(unmatched)} alignment failures count as wrong)")
        for row, why in unmatched:
            md.append(f"  - Alignment failure: sentence {row['句號']} {row['詞']}: {why}")
        md.append("\nWrong answers:\n")
        md.append("| sentence no. | word | correct reading | system reading | category |\n|---|---|---|---|---|")
        for sn, word, tchar, right, got, note in wrong:
            md.append(f"| {sn} | {word} | {right} | {got} | {classify_error(tchar, note)} |")
    md.append("\n## Changes since the previous run (dev sets only)\n")
    for label, rows in flips.items():
        if rows is None:
            md.append(f"- {label}: no previous run to compare with")
        elif not rows:
            md.append(f"- {label}: no item changed")
        else:
            md.append(f"- {label}: {sum(1 for r in rows if r[0] == 'wrong -> RIGHT')} fixed, {sum(1 for r in rows if r[0] == 'RIGHT -> WRONG')} broken")
            for kind, sn, word, tchar, o, n in rows:
                md.append(f"  - [{kind}] sentence {sn} {word} ({tchar}): {o} -> {n}")
    md.append("\n## Special case: 05_scanned.pdf (scanned file)\n")
    md.append(check_scanned(by_name.get("05_scanned.pdf", {"pages": 0, "success": False, "output": "", "reason": ""})))
    md.append("\n## Special case: 04_worksheet.pdf (already has zhuyin)\n")
    md.append(check_worksheet())
    md.append(f"\n## Polyphone report\n\n{len(poly)} rows; see polyphone_report.csv")
    (OUT_DIR / "summary.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print("\n".join(md))


if __name__ == "__main__":
    main()
