# Zhuyin PDF

Upload an existing PDF (a children's book, a worksheet, an article) and get back a **re-laid-out PDF with zhuyin (Bopomofo) annotations**. Each page is rearranged into a reading edition: **images on top, annotated text below**. No sign-up, free to use.

It is built for parents and teachers of young learners of Taiwanese Mandarin, including Taiwanese families and Chinese schools overseas. Unlike tools that make you paste text in, it works directly on the PDF you already have.

> **Status: in development.** It runs locally. Cloud deployment and the other items required before a public launch are tracked in [CLAUDE.md](CLAUDE.md).

## What it does

- Keeps the images and places them above the text on each page.
- Adds vertical zhuyin to the right of each character, following the Taiwan Ministry of Education conventions for tone marks (second, third and fourth tones on the last symbol; the neutral-tone dot above the group).
- Chooses readings for polyphonic characters with a pipeline of rules and word tables tuned for Taiwan Mandarin (see [CLAUDE.md](CLAUDE.md) for the details and the accuracy history).
- Lets you convert only some pages, for example `1-5, 8, 10-12` (up to 30 pages per run).
- Handles two-page spreads, bordered tables (kept as images, without zhuyin) and text it cannot order reliably (also kept as images).

**Not supported:** scanned PDFs without a text layer, and tables without borders.

**Accuracy:** polyphonic characters can be wrong. Please have a parent or teacher check the result.

## Run it locally

Requires Python 3.11.

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m uvicorn app.main:app --port 8080
```

Then open http://127.0.0.1:8080.

## Tests

```bash
.venv/bin/python -m pytest                      # unit tests
.venv/bin/python scripts/run_quality_test.py    # convert everything in eval/ and measure polyphone accuracy
```

How the test sets are divided, and how accuracy is reported, is described in the "Testing" section of [CLAUDE.md](CLAUDE.md).

## Project layout

| Path | Contents |
|---|---|
| `zhuyin/` | Conversion library: content extraction, layout, zhuyin painter, reading rules and word tables |
| `app/` | FastAPI service |
| `static/` | Single-page front end |
| `tests/` | Unit tests |
| `eval/` | Original development test files and answer keys (safe to publish). The final validation set is not in the repository |
| `scripts/` | Quality evaluation and small tools |

## Privacy

Uploaded files are used only for the conversion and are meant to be deleted within 24 hours. Feedback sent through the in-page form contains only what the user writes (plus an optional contact address); uploaded files and file names are never attached.

## License

Released under the **AGPL-3.0** (see [LICENSE](LICENSE)), because it uses PyMuPDF, which is AGPL-3.0. Third-party components and fonts keep their own licenses; see [NOTICE](NOTICE).

Copyrighted books used for local testing are **not** part of this repository and must never be committed; keep them in `test_pdfs/`, which is git-ignored.
