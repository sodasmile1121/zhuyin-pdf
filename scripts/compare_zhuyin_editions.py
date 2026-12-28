"""Compare the readings in zhuyin editions made with a Bopomofo IVS font (字嗨注音體 and the like: the base character
shows its first reading, U+E01E0+n after it selects reading n+1) with ours for the same text, character by character.

Usage (from the repo root): .venv/bin/python scripts/compare_zhuyin_editions.py [folder]   (default test_pdfs/數學考卷)
Reads every *注音版.pdf in the folder. The reading order of each character comes from the bpmfvs project's
phonetic/phonic_table_Z.txt (Apache-2.0), downloaded once into test_output/ (never committed).
Writes the differences, most frequent first, and test_output/edition_diffs.json."""
import collections, glob, json, os, re, subprocess, sys
sys.path.insert(0, ".")
import fitz
from zhuyin.nlp_service import get_pinyin

TABLE = "test_output/phonic_table_Z.txt"
if not os.path.exists(TABLE):
    os.makedirs("test_output", exist_ok=True)
    subprocess.run(["curl", "-s", "-o", TABLE,
                    "https://raw.githubusercontent.com/ButTaiwan/bpmfvs/master/phonetic/phonic_table_Z.txt"], check=True)
FOLDER = sys.argv[1] if len(sys.argv) > 1 else "test_pdfs/數學考卷"
T = {}
for line in open(TABLE, encoding="utf-8"):
    p = line.rstrip("\n").split("\t")
    if len(p) >= 4:
        T[p[0]] = p[3:]
HAN = re.compile(r"[㐀-鿿]")
VS = lambda c: 0xE01E0 <= ord(c) <= 0xE01EF


def norm(z):
    z = z or ""
    return ("˙" + z.replace("˙", "")) if "˙" in z else z


rows, total, same = [], 0, 0
for f in sorted(glob.glob(os.path.join(FOLDER, "*注音版.pdf"))):
    name = f.split("/")[-1][:12]
    for pno, page in enumerate(fitz.open(f)):
        for b in page.get_text("rawdict")["blocks"]:
            seq = []                                   # [char, font, vs]
            for l in b.get("lines", []):
                for s in l["spans"]:
                    for ch in s["chars"]:
                        c = ch["c"]
                        if VS(c):
                            if seq:
                                seq[-1][2] = ord(c) - 0xE01E0
                            continue
                        seq.append([c, s["font"], 0])
            text = "".join(c for c, _f, _v in seq)
            if not text.strip():
                continue
            ours = get_pinyin([text])[0]
            if len(ours) != len(text):
                print("length mismatch", name, text[:30]); continue
            for i, (c, font, vs) in enumerate(seq):
                if not HAN.match(c) or "JhengHei" in font or c not in T:
                    continue
                theirs = T[c][vs] if vs < len(T[c]) else "?"
                mine = norm(ours[i]["zy"])
                total += 1
                if norm(theirs) == mine:
                    same += 1
                else:
                    ctx = text[max(0, i - 8):i] + "【" + c + "】" + text[i + 1:i + 8]
                    rows.append((name, pno + 1, c, norm(theirs), mine, ctx.replace("\n", " ")))
print(f"compared {total} characters, same {same}, different {len(rows)}")
kinds = collections.Counter((r[2], r[3], r[4]) for r in rows)
for (c, th, mi), n in kinds.most_common():
    ex = next(r for r in rows if (r[2], r[3], r[4]) == (c, th, mi))
    print(f"{n:3d}  {c}  他們:{th:6s} 我們:{mi:6s}  例：{ex[5]}  ({ex[0]} p{ex[1]})")
json.dump(rows, open("test_output/edition_diffs.json", "w"), ensure_ascii=False)
