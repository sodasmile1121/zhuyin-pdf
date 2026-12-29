# CLAUDE.md: Zhuyin PDF product version

Everything in the repo except the website UI is written in English. The website UI, the user-facing error messages, and the Chinese test data and word tables stay in Traditional Chinese.

## What this is

A user uploads an existing PDF (a children's book, worksheet or article) and gets back a **re-laid-out PDF with zhuyin (Bopomofo) added**.

- **Target users**: parents and teachers of lower-grade primary pupils in Taiwan; overseas Taiwanese immigrant families; Chinese schools run by Taiwanese people
- **Differentiation**: existing tools (波波注音, ToneOZ, Word's phonetic guide) all make users type or paste text themselves. This product works on the **existing PDF**, which removes the whole chore of copying text, cleaning up line breaks and pasting images separately
- **Positioning**: a niche iLovePDF. Do one thing well; no sign-up; works as soon as the page opens
- **Usage: desktop browser first** (upload a PDF, download, print). Phones are not a priority and no feature is designed specially for them; at narrow widths the page only needs to not break and not scroll horizontally
- **Three layouts** (author's decision 2026-12-24; earlier the product only re-laid pages out and never advertised the original layout): **保留原頁** (keep the original page, the default) writes the zhuyin text back onto the original page; **圖上文下** (picture on top, zhuyin text below, the earlier layout); **純文字** (the text only, no pictures); and since 2026-12-28 **字旁注音** (every character stays in its place, smaller, its zhuyin beside it: for tests and worksheets, author's decision; all four are kept). Text that is part of a picture (e.g. a title drawn as artwork) can't get zhuyin in any layout

## Relationship to the original project

- The original project (Go gateway + Redis Streams + Python worker + Postgres + S3) was an **architecture showcase**. It is frozen: **do not modify it**
- This repo is the **product version**: driven by market needs, aiming to ship and iterate as fast as possible
- The zhuyin conversion and PDF handling come from the original project's Python worker and have been heavily rewritten here; the rest of that architecture is not reused

## How we work together

- The author does not review code line by line. You implement, and after each phase explain in a few sentences what you did, why, and what the risks are
- For decisions affecting **cost, privacy, security or licensing**, stop and ask instead of deciding yourself
- **Any change that affects zhuyin judgement** (new rules, new packages, edits to word tables) must be confirmed with the author first
- Ask before installing a new package
- Prefer simple, maintainable solutions. Don't introduce components that aren't needed yet

## Licensing and open source

- The project uses **PyMuPDF (AGPL-3.0)**, so this repo is **open source under AGPL-3.0**
- The site footer must carry a **source-code link** (AGPL's requirement for network services)
- Before the repo is made public:
  - Scan the **whole git history** with a tool such as gitleaks to confirm there are no keys or passwords
  - Confirm that `test_pdfs/`, `test_output/` and any copyrighted reading were **never committed**
  - Put the AGPL-3.0 `LICENSE` in the repo root
  - Ship the licence text for the font (Noto, OFL)
- Before adding any package, check that its licence is compatible with AGPL

## Directory layout (after phase 1)

- `zhuyin/`: the conversion library (extraction, layout, zhuyin painting, zhuyin rules, word tables in `data/`, fonts in `fonts/`)
- `app/`: the FastAPI service (`main`, `runner` for subprocess conversion, `limits`, `storage`, `log`, `config`)
  - Backends: results in a local folder (development) or a private Cloud Storage bucket (`GcsStorage`); daily counters in memory (development) or Firestore (`FirestoreLimiter`). Chosen by environment variables (see `app/config.py`)
  - With `ZHUYIN_ENV=production` (set in the `Dockerfile`) the app refuses to start unless GCS, Firestore, non-zero daily limits, `ZHUYIN_TRUST_PROXY=1` and `ZHUYIN_IP_SECRET` are all set
  - `app/pages/legal.html` is served at `/legal` (terms, privacy, takedown contact, source link); the contact email (`ZHUYIN_CONTACT_EMAIL`) and the operator's name (`ZHUYIN_OPERATOR_NAME`, optional) come from the environment, never from the repo; the page works without them
  - `POST /internal/purge` (bearer token) deletes expired results; Cloud Scheduler calls it hourly
  - An unexpected error in the conversion child logs `event=conversion_crash` with the error's type and the lines of our own code it went through (`runner._log_crash`), never its message or anything of the file (2026-12-29: four server errors on one user's file could not be traced)
- `Dockerfile`, `.dockerignore`, `DEPLOY.md`: container image and the step-by-step Cloud Run setup (not yet run against a real project)
- `static/`: a single page. **Desktop (900 px and wider) is an open book of two equal pages** (author's choices 2026-12-25). Left page: only what a user who keeps the defaults needs (a big upload box that takes the spare height, 「只轉換部分頁面」, a big convert button, then the result). Right page, **a fixed size that a result on the left never changes**: the preview (page arrows and the white-backing checkbox inside its box, at the foot), the four layout buttons (no 「版面」 heading; each with a one-line description in small grey type under its name: 繪本・字可調大 / 考卷・版面不動 / 版面複雜時用 / 不要圖片, author's choice 2026-12-28, replacing the muted hint line under the preview; the buttons are 56 px tall and the preview pane gives way, so the rows stay level; phones put them two a row), and the numbers (name above each box) with a smaller 「還原預設值」 button. Before a conversion the rows match: the preview is as tall as the upload box, the layout buttons level with the page selection, and the numbers (name top to box bottom) level with the 68 px convert button. The preview and the settings only appear once a file is chosen (before that the desktop right page is empty apart from a faint line, keeping its size; phones hide it). **On a desktop window at least 600 px tall the whole page fits without scrolling** whenever its content can (the page box with range buttons plus an error, or a result on a short window, may add a little scrolling rather than overlap; the upload box shrinks to its text first) (the card takes the height under the logo; the logo is 2.2rem there, with one line under it 「上傳 PDF，自動加上注音・免費、不用註冊」, page at most 1080 px wide). Before a file is chosen the empty right page shows a before/after example (`static/example.jpg`, our own picture book 〈小狐狸的麵包店〉, sized to the room left; review 2026-12-28, replacing the earlier "no comparison image"). **Narrower screens get one column**: file, pages, convert, result, then preview and settings (once a file is chosen; the convert button right under the file, review 2026-12-28); there the feedback button sits at the foot of the page instead of floating over the preview. No horizontal scrolling allowed.
- **The result belongs to the settings it was made with** (review 2026-12-28): once the layout, a number, the backing or the page selection changes, the download button is hidden and an amber note asks for a new conversion (「設定改過了，請再按一次「轉換成注音版」，下載的才會是新的版本」); changing back shows it again
- The result on the page is the download button (slate blue #4f6d86, unlike the green convert button; white text at 5.4:1 contrast), then 「轉換完成，共 N 頁」 (output pages), the notes (plain text, one per line, no box) and the polyphone reminder; no box, no thumbnail and no 24-hour line (the footer says files are deleted after 24 hours) (the preview beside it already shows the result; author's choice 2026-12-25). After a successful conversion the backend still renders the first output page to a thumbnail (JPEG), now unused by the page with PyMuPDF and stores it next to the result PDF under the same rules (private, expires and is deleted after 24 hours; `GET /api/thumbnail/{id}`). The web page never re-lays-out zhuyin in HTML
- **Layout choice**: four buttons 保留原頁 / 字旁注音 / 圖上文下 / 純文字 above the layout numbers (in that order, author's choice 2026-12-28: the two that keep the page side by side; **the 保留原頁 button reads 「原頁大字」** since 2026-12-28, author's choice, so it is not confused with 字旁注音, which keeps the page too; this file keeps calling the layout 保留原頁, `mode=keep` unchanged), each with its description; `mode=keep|reflow|text|inline` on `/api/convert` and `/api/preview` (default keep; anything else -> 422 `invalid_options`). With 字旁注音 the numbers and 「還原預設值」 are hidden and two centred lines take their place: 「字留在原位、旁邊加注音，版面不會跑掉」 / 「字會縮小一點，建議放大列印（例如 B4、A3）」. The preview's note puts one sentence a line (「掃描檔的字是電腦辨識的，可能有錯字」 / 「這一頁轉換後變成 N 頁，這是其中第 k 頁」); the page counter reads 「原檔共 N 頁」 (or 「選了 N 頁」), so the two kinds of pages are not confused
- **Layout numbers with a live preview** (the preview sits on the right page on desktop and under the layout buttons on phones; the numbers are under 「字體、行距、字間」): font size (10-40 pt, default 18), line height (1.3-4.0 times the font size, default 1.95) and character gap (0-20 pt extra after every character, default 0; ranges widened by the author 2026-12-25). Plain numbers, not sliders; the ranges live in `zhuyin/layout.py` (`LayoutOptions`, `*_RANGE`) and are enforced by the API (`font_pt`, `line_height`, `char_gap` query parameters of `/api/convert` and `/api/preview`; out of range or not a number -> 422 `invalid_options`). The preview shows **one source page at a time** (arrow buttons or a typed page number; page numbers are always the original ones). When 「只轉換部分頁面」 holds a valid selection the preview follows it: the counter reads 「選了 N 頁」 instead of 「共 N 頁」, the arrows step through the chosen pages only, a typed page outside the selection is still shown with the note 「第 N 頁沒有選，不會轉換」, and changing the selection jumps to its first page when the page on show is no longer in it. The browser reads the page count as soon as a file is chosen (pdf-lib, shared with the preview), so a selection past the last page is flagged under the page box and on the button (「頁碼超出範圍：這份 PDF 只有 N 頁，但你選了第 M 頁」) before anything is uploaded: the browser cuts that page out with pdf-lib, posts it to `POST /api/preview` and gets a JPEG back (header `X-Output-Pages` says how many output pages the page needs; only the first is shown). Previews **do not count against the daily conversion quota**; the page sent for preview is kept in the instance's memory only (never on disk or in storage) for up to 10 minutes, at most 200 MB in all, found by the SHA-256 of its bytes (`PageCache`, response header `X-Page-Id`), so new numbers on the same page are asked with `?page=<id>` and no body; `409 page_needed` when that instance no longer has it, and the page sends it again (author's decision 2026-12-25, privacy notice on `/legal` updated). The server stops a preview whose page went away (`run_conversion(cancel=)`; the security headers are a plain ASGI middleware because `@app.middleware("http")` hides the disconnect), but measured on Cloud Run (2026-12-25) the front end does not pass a client's disconnect on, so there the page itself keeps the server's queue short: one preview request on its way at a time (changing the numbers while one is on its way waits for it, then sends only the latest), and the next page is fetched ahead only after the numbers have stayed put for 1.2 s. Otherwise previews store nothing; the only guard is a wide per-IP, per-instance cap of 200 an hour in memory. The page never re-lays-out zhuyin itself. The CSP allows `blob:` images for this. Preview pictures are remembered per page, output page and settings (going back is instant), and the picture "next" will show is fetched quietly while the user looks at the current one (picture-book pages can take seconds to upload; 2026-12-25). On desktop the note (picture-only page, page not chosen, page made into N pages) sits under the picture, never on it. A click on the preview (or Enter) enlarges it over the page, as wide as the window allows (at most 1100 px) and scrolled to read; a click anywhere, × or Esc closes it; a small 「點圖放大」 badge sits in the preview's top corner; previews are rendered at 150 dpi so the zhuyin stays sharp when enlarged (2026-12-28). While a preview is made a spinner covers it (「產生預覽中⋯」, after 3 s 「還在處理中⋯掃描檔或照片要先辨識文字，大約要 5 到 10 秒」). An encrypted PDF that pdf-lib cannot read is explained from its permission flags: modifying or copying forbidden -> 「這份 PDF 的出版者設定了禁止修改或複製，所以沒辦法加注音」, otherwise the password message (the server refuses such files too, whatever their size: error `restricted`, 400, same message; author's decision 2026-12-25; the terms page says so) Headings grow with the body size but stop at 36 pt (`HEADING_MAX_PT`, never below the body size) so a 32 pt body doesn't break titles mid-word; the default output is unchanged
- Page-selection UI: the page-number box appears only when "convert only some pages" is ticked; over 30 pages it is ticked automatically and offers buttons such as "pages 1-30". Choosing another file always starts afresh (unticked, no page numbers, no range buttons; the layout settings on the right go back to the defaults too: 保留原頁, 18 pt, 1.95, 0, white backing ticked (author's choice 2026-12-25); the 「還原預設值」 button resets the numbers and the backing but keeps the chosen layout); it is then ticked again only if the new file is over 20 MB or, as soon as the browser has read its page count, over 30 pages (with the range buttons at once)
- **Big files (over 20 MB) are converted only in part**: the browser uses pdf-lib (MIT, vendored in `static/vendor/`; licence and origin in `NOTICE`) to slice out the selected pages and uploads just those (the other pages never leave the user's computer). What is uploaded is a new file with pages 1..k; the front end maps the numbers back to the original pages for display. If the slice is still over 20 MB, report an error. For a big file that must be converted whole, ask the user to compress it first (the site has no compression feature)
- **Conversion progress, page by page** (2026-12-25): the page asks `/api/convert?...&progress=1`; once the file has passed the checks (and the daily quota was spent) the answer is a stream of JSON lines (`application/x-ndjson`): `{"progress": {"stage": "start"|"read"|"write", "done", "total"}}` while the pages are worked on (the conversion child reports each page, at most every 0.15 s), then `{"status": ..., "body": ...}` with what the plain answer would have been (the result, or an error such as `scanned_pdf`). Anything refused before the checks pass keeps its plain status and JSON. Without `progress=1` the answer is unchanged. The page shows 「上傳中 N%」, then 「正在讀取頁面：第 k / N 頁」 and 「正在加注音：第 k / N 頁」 on the bar (reading is about 35% of the work in 保留原頁, 70% in the other layouts). Still synchronous, still one request: no job state, no WebSocket
- The API upload is "the request body is the PDF" (`POST /api/convert?pages=...`, Content-Type: application/pdf), not multipart, which saves a package

## Architecture principles

- **One Python service** (e.g. FastAPI) that handles both the upload API and conversion. No Go gateway, Redis or separate worker
- **Deploy on a platform that scales to zero** (e.g. Google Cloud Run), so there is no compute cost when nobody is using it
- **Processing is synchronous.** Measured: an image-heavy picture book takes about 0.34 s per page, 30 pages about 10 s; pure text is almost instant. Measured on Cloud Run (asia-east1, 2 vCPU, 2 GiB, 2026-12-21): a synthetic 30-page picture book (10.8 MB in, 23 MB out) took about 17 s on the server and 18-21 s end to end including the upload, with no memory problems; a 2-page file takes about 1 s; the first request after an idle instance is shut down takes about 5.5 s (cold start). An uptime check every 10 minutes keeps an instance warm at no cost (idle instances are not billed with request-based billing). Capacity (author's decision 2026-12-29, the first day of real traffic, when users were told 「目前使用的人比較多」 while one instance ran): two conversion slots an instance (`ZHUYIN_CONCURRENCY`), Cloud Run concurrency 2 to match (with 4 it sent work to a full instance instead of starting another), at most 5 instances (was 3), and a request waits up to 30 s for a slot (`busy_wait_sec`, was 5 s) before 503 `busy`
- **No WebSocket.** If processing ever becomes asynchronous, progress is always by polling (every 2 to 3 seconds). Reasons: a long-lived WebSocket keeps the instance awake and billed; conversions are short, so polling latency is unnoticeable; polling needs no reconnect handling
- **File storage**: uploads and results live in object storage (e.g. Cloud Storage), **never public**, downloadable only through time-limited links; a lifecycle rule **deletes them after 24 hours**
- **No database in the MVP**:
  - synchronous processing needs no job state
  - **Exception: the per-IP daily limit needs shared state.** Counts cannot live in memory. Before implementing, compare two approaches and explain the trade-offs: (a) a small store with a free tier (e.g. Firestore); (b) platform-level rate limiting
- **Dependency version**: PyMuPDF is pinned to **1.27.2.2** (requirements.txt); `apply_redactions`, used to delete text, has been verified only on this version

## Zhuyin judgement pipeline (settled)

Executed in this order:

1. **OpenCC character-by-character traditional-to-simplified** (`opencc-python-reimplemented`, t2s; character-level only, no word-level conversion, so the length is unchanged and each reading maps back to the original character). Reason: pypinyin's dictionary is mostly simplified, so traditional phrases don't match
2. **"著" rule**: unless the word is in the protected list where it reads ㄓㄨˋ, convert it to "着" first and then look up the reading
   - Protected words: 著作、著名、顯著、名著、原著、巨著、土著、著稱、卓著、昭著、編著、專著
   - **"論著" was removed** (it wrongly hit "討論著" and "談論著")
3. **pypinyin on whole segments** (segments split at punctuation, so phrase-level judgement works)
4. **Taiwan readings table** `taiwan_readings.json`: "差" meaning "difference" -> ㄔㄚ (差不多、差點、差一點、差很多、差太多、差得多); the 傍 of 傍晚 -> ㄅㄤ; "夕" -> ㄒㄧˋ; the 著 of 著急 -> ㄓㄠ; "髮" -> ㄈㄚˇ; the 模 of 模樣 -> ㄇㄛˊ. A systematic check of every character OpenCC changes (2026-12-22, approved by the author, verified against the MOE concise dictionary) added single-character entries: 績, 跡, 蹟 -> ㄐㄧ; 馴 -> ㄒㄩㄣˊ; 槓 -> ㄍㄤˋ; 桿 -> ㄍㄢˇ; 髒 -> ㄗㄤ; 籲 -> ㄩˋ; 餾 -> ㄌㄧㄡˋ; 紮 -> ㄓㄚˊ; 僕 -> ㄆㄨˊ; 寂 -> ㄐㄧˊ (寂寞, 寂靜; approved 2026-12-25); and 乾 -> ㄍㄢ **only when the reading is the wrong ㄍㄢˋ** (an entry may carry `only_when`; 乾坤 and 乾隆 keep ㄑㄧㄢˊ). Extend by adding entries; the later ones came from user reports and were checked against the MOE dictionary. **Single-reading characters** (`single_chars`, 2026-12-28, approved by the author): 135 characters the MOE 《國語一字多音審訂表》 reads one way only and for which pypinyin gives a reading the MOE dictionary does not have at all (驟 ㄗㄡˋ, 息 ㄒㄧˊ, 擊 ㄐㄧˊ, 危 ㄨㄟˊ, 綜 ㄗㄨㄥˋ, 垃 ㄌㄜˋ, 菌 ㄐㄩㄣˋ ...), plus 誰 ㄕㄟˊ, 酪 ㄌㄨㄛˋ, 柏 ㄅㄛˊ; applied everywhere unless the reading is already a neutral tone. A character whose dictionary entry also lists pypinyin's reading is left alone (似 stays for 似的 ㄕˋ). Word rules from the same comparison: 期 ㄑㄧˊ and 質 ㄓˊ (only replacing ㄑㄧ / ㄓˋ; 人質 ㄓˋ), 識 ㄕˋ (replacing ㄕˊ; 認識 ㄖㄣˋ ˙ㄕ), 長針 / 短針, 相差 / 還差 / 只差 / 差幾 / 差多少 / 差額 ㄔㄚ, 卷 ㄐㄩㄢˋ (replacing ㄐㄩㄢˇ; 海苔卷, 蛋卷, 春卷, 花卷 keep ㄐㄩㄢˇ), 壓軸 ㄓㄡˊ, 照片 / 相片 ㄆㄧㄢˋ, 叔叔 ㄕㄨˊ, 垃圾 ㄌㄜˋ ㄙㄜˋ; fixed words 玉子燒, 蘇打, 蛤蜊, 脫落, 分別, 著數 (指著數字), 電子 原子 分子 粒子 質子 中子 因子 (ㄗˇ). Source of all: the 數學考卷 set (below), each reading checked against the MOE revised dictionary (moedict.tw)
5. **Fixed-readings word table** `fixed_readings.json`: words pypinyin gets wrong; the reading of the whole word is specified directly (`zy` corresponds to the word character by character, `null` means leave alone). Currently: 處理 -> ㄔㄨˇ ㄌㄧˇ; 這種/那種/哪種 -> 種 ㄓㄨㄥˇ; 睡不著/找不著 -> 著 ㄓㄠˊ; 大夫 -> ㄉㄞˋ ˙ㄈㄨ; 隻 -> ㄓ (OpenCC turns 隻 into 只, which pypinyin reads ㄓˇ); 姊姊 -> ㄐㄧㄝˇ ˙ㄐㄧㄝ (pypinyin reads 姊 as ㄗˇ)
   - **Kept separate from `taiwan_readings.json`**: the Taiwan table holds cross-strait reading differences (the mainland reading is right, Taiwan differs); this one holds pypinyin errors (unrelated to the strait, e.g. 處理 is chǔlǐ on the mainland too). Keeping them apart shows which entries are Taiwan-specific and which are fixes, and stops the Taiwan table from becoming a junk drawer
   - Every entry carries a `_source`; **words may be added only from the dev sets (06, 07, 08) or user reports, never from errors on the 09 final validation set**
6. **"地" and "得" particle rules** (`zhuyin/de_rules.py`; the word lists come from general knowledge of Chinese, **not from test sentences**)
   - **"地"** (`apply_de_particle`; only changes ㄉㄧˋ to ˙ㄉㄜ, never other readings)
   - Rule A: reduplication (AA, AABB, ABAB) + 地 -> ˙ㄉㄜ; not applied when followed by 圖、球、區、方、震、理、址、位、板、毯、點、帶
   - Rule B: whitelist of common adjectives/adverbs (about 250, e.g. 開心、認真、和藹、突然、仔細) + 地 + whitelist of common verbs -> ˙ㄉㄜ
   - Principle: better to miss than to misjudge
   - **"得"** (`apply_de_complement`; only touches a 得 that pypinyin gave ㄉㄜˊ):
     - verb or adjective + 得 -> ˙ㄉㄜ, whatever follows (畫得很漂亮, 跑得比我快, 難過得差點哭出來, 高興得跳起來); the "V得了" potential complement also makes the 了 ㄌㄧㄠˇ (吃得了). Approved by the author 2026-12-22 (earlier the rule needed a degree word after 得)
     - verb + 得 + 下/完/動/起/了/到 (potential complement) -> ˙ㄉㄜ (吃得完, 搬得動, 放得下, 扭得到; 他得到第一名 stays ㄉㄜˊ); 多得 / 少得 + a number stays ㄉㄜˊ (多得 3 分)
     - personal pronoun or 還/就/總/都/也/非 + 得 + verb -> ㄉㄟˇ (我們得回家, 非得你來; time words / adverbs such as 今天, 早, 先 may sit between the pronoun and 得)
     - fixed words left alone: 得到、得了、得意、覺得、記得、值得、曉得、懂得、捨得、顯得、免得
     - rule order: complements first (1, 2), then "must" (3)
7. **Measure word "個" -> neutral tone** (`zhuyin/measure_words.py`; approved by the author 2026-12-22): "個" after a numeral (零〇一二兩三四五六七八九十百千萬 or a digit), 幾, 半, 每, 整, 這, 那 or 哪 -> ㄍㄜ˙ (一個人, 兩個蘋果, 每個孩子). Spaces may stand between (「3 個」), and a blank where the number goes counts as a numeral (「有（　　）個」, 「＿＿個」; 2026-12-28). Other uses keep ㄍㄜˋ (個別, 個性, 各個, 高個子). Other measure words (張, 本, 位, 隻 ...) keep their own tones, so this is deliberately limited to 個. Cases such as 是個好學生 are not handled (better to miss than to misjudge)
8. **Verb "數" (to count) -> ㄕㄨˇ** (`zhuyin/shu_verb.py`; approved by the author 2026-12-22): a "數" that pypinyin read as ㄕㄨˋ becomes ㄕㄨˇ when followed by 了, 到, 錢, 也, 遍, 起, 過, 一數, 一下, 不清, 不完 or 不盡 (他數了這個數, 數一數, 我會數到一百); the second 數 of 數一數 and 數了數 too. Skipped after the end of a compound noun (人數, 次數, 多數, 總數 ...); the noun uses (數學, 數量, 數字, 這個數, 數十年) stay ㄕㄨˋ
9. **"背" meaning to carry on the back -> ㄅㄟ** (`zhuyin/bei_carry.py`; approved by the author 2026-12-22; the MOE concise dictionary lists ㄅㄟ and ㄅㄟˋ): a "背" that pypinyin read as ㄅㄟˋ becomes ㄅㄟ when followed, directly or after 著 / 起, by 書包, 背包, 包包, 行李, 書袋, 水壺, 籃子 or 竹簍 (小熊背著書包). Other uses stay ㄅㄟˋ (背後, 背景, 背誦, 背叛, 背著手). People are deliberately not included (背著媽媽走 and 背著媽媽偷偷出門 look alike)
10. **Reduplicated kinship terms -> second character neutral** (`zhuyin/kin_terms.py`; approved by the author 2026-12-22): 媽媽, 爸爸, 哥哥, 姐姐, 姊姊, 弟弟, 妹妹, 奶奶, 爺爺, 公公, 婆婆, 姑姑, 叔叔, 伯伯, 舅舅, 嬸嬸, 嫂嫂, 太太 (the MOE concise dictionary was checked for 媽媽, 爸爸, 哥哥, 姊姊, 弟弟, 妹妹, 奶奶, 爺爺, 伯伯, 太太). Not included: 星星 (the dictionary lists both readings), ordinary reduplications (慢慢, 天天, 看看), 寶寶 and 娃娃, and the idiom 婆婆媽媽 (an AABB adjective that keeps its tones)
11. **Context rules for 還, 長, 了** (`zhuyin/context_rules.py`; approved by the author 2026-12-22): 還 at the end of a clause (記得還, 要還) or before 了 + end of clause (借的書還了) -> ㄏㄨㄢˊ (還是, 還有, 他還在 stay ㄏㄞˊ); 長 after 很 好 太 真 最 更 特 較, or 多長 at a clause end or before 的 (有多長？), unless followed by a growth word (大 高 出 成 ...), and 又長又 -> ㄔㄤˊ (很長, 太長了, 又長又寬; 長大, 好好長大, 又長了一歲 stay ㄓㄤˇ); the 了 of "V不了" -> ㄌㄧㄠˇ (吃不了). Also in the word tables: 種子 -> ㄓㄨㄥˇ ㄗˇ (MOE), 不得了 -> ㄅㄨˋ ㄉㄜˊ ㄌㄧㄠˇ; and verb 數 before 日子, 星星, 羊, 鈔票, 硬幣, 銅板, 糖果, 珠子, 石頭 -> ㄕㄨˇ
12. **More verb and measure-word readings** (`zhuyin/context_rules.py`, the word tables and `tone_sandhi.py`; author's list 2026-12-22, checked against the MOE concise dictionary):
    - 種 as a verb (to plant) -> ㄓㄨㄥˋ: before 著 了 過 下 在 出 起 滿 進 or a planted thing (種花, 種菜, 河邊種著花), and 播種; after a numeral or determiner (兩種花, 這種, 各種, 一種, 每種) it is the noun "kind" -> ㄓㄨㄥˇ (pypinyin got 兩種花 / 三種花 / 幾種花 wrong). 種子 ㄓㄨㄥˇ ㄗˇ. 多種花 is left to pypinyin (it can mean either); also right after 可以 會 要 想 能 自己 一起 親手 去 來 再 愛 喜歡 打算 準備 開始 幫忙 unless 子 類 族 樣 follows (自己種的菜, 可以種更多; 要種子 stays the noun; approved 2026-12-25)
    - 調 meaning to adjust -> ㄊㄧㄠˊ before 高 低 大 小 快 慢 亮 暗 and in 調得低 (調整, 調節, 調味 were already right); 調動, 調查, 音調 stay ㄉㄧㄠˋ
    - 得 after more change verbs (變得更好, 調得低, 換得很快, 轉得快, 表現得) and colour / taste adjectives is neutral (the verb and adjective character lists in `de_rules.py` were extended); 流 joined the verb list 2026-12-25 (流得好快)
    - A一A with a measure word follows the normal sandhi (一盞一盞 -> ㄧˋ, 一朵一朵, 一根一根): more measure words were added to `MEASURE_WORDS`; verbs keep the neutral 一 (看一看)
    - 場 -> ㄔㄤˇ always (the MOE concise dictionary has only ㄔㄤˇ: 一場音樂會, 一場雨, 一場夢; the mainland ㄔㄤˊ is replaced)
    - 一會兒 -> ㄧˋ ㄏㄨㄟˇ ㄦ˙ (MOE: ㄧ ㄏㄨㄟˇ ㄦ; 會 is third tone, so 一 becomes ㄧˋ)
12b. **倒: fall over ㄉㄠˇ, pour / upside down ㄉㄠˋ** (`zhuyin/context_rules.py` `apply_dao_fall`, and 倒楣 / 倒霉 ㄉㄠˇ ㄇㄟˊ, 倒是 ㄉㄠˋ in the word table; author's request 2026-12-25, MOE concise dictionary): a 倒 read ㄉㄠˋ becomes ㄉㄠˇ after a knocking-over verb (吹 推 撞 絆 跌 摔 昏 累 病 滑 颳 刮 打 嚇 踢 碰 撲 壓 砍 拉 弄 震 醉 餓 凍 難 擊 扳; also with 不/得 between: 難不倒), before 地 or 塌, and in 倒在 / clause-final 倒了 unless 把/將 earlier in the clause or a cup, bowl or pot after 倒在 says something is poured (他倒在沙發上, 大樹倒了; 把水倒在杯子裡, 倒在碗裡, 我倒了一杯水 stay ㄉㄠˋ). The other way round, ㄉㄠˇ becomes ㄉㄠˋ with 把/將 earlier and 在 進 入 掉 after (把杯子裡的水倒在地上), unless a knocking-over verb comes first (把他推倒在地)
12c. **覺 and 教** (`zhuyin/context_rules.py`; review 2026-12-28, approved by the author; MOE: 覺 ㄐㄧㄠˋ "a sleep", 教 ㄐㄧㄠ "to teach, to make someone"): 覺 after 好 / 懶 (睡個好覺, 睡懶覺; not before 得) -> ㄐㄧㄠˋ; 教 right before the people taught (我 你 他 她 大家 小朋友 學生 同學 孩子 ...) or 書 -> ㄐㄧㄠ (教我寫字, 教書; 教育, 教室 stay ㄐㄧㄠˋ)
13. **"一" and "不" tone sandhi** (`tone_sandhi.py`, always last; judged by the base tone of the next character, which for a single character in the Taiwan readings table is its Taiwan tone: 不寂寞 -> ㄅㄨˋ, 一夕 -> ㄧˊ)
   - "不": before tone 4 -> ㄅㄨˊ; otherwise -> ㄅㄨˋ; 差不多 -> ˙ㄅㄨ. **A不A is no special case** (changed by the author 2026-12-22; earlier it was ˙ㄅㄨ): 好不好 -> ㄏㄠˇ ㄅㄨˋ ㄏㄠˇ, 是不是 -> ㄕˋ ㄅㄨˊ ㄕˋ; the 07 answer key was changed to match
   - "一": before tones 1, 2, 3 -> ㄧˋ; before tone 4 -> ㄧˊ; in a reduplicated verb (看一看) -> ˙ㄧ; reduplicated measure words (一個一個) change tone as usual
   - "一" keeps its base tone ㄧ in: 統一、唯一、萬一、十一、之一、專一、單一、劃一; 第一、一月、一號、一樓、星期一、週一、禮拜一、一年級; digits read one by one

**Rules deliberately not implemented**
- **Conjunction "和" -> ㄏㄢˋ: not done.** ㄏㄜˊ is acceptable in Taiwan, but reading 和尚 or 柔和 as ㄏㄢˋ would be a real error, so the risk outweighs the benefit
- **jieba segmentation and part-of-speech tagging: not installed for now**

**Accuracy record** (**06, 07 and 08 are dev sets**: use them to find problems and design rules; **09 is the final validation set, measured once, and the public accuracy figure is 09's**)

| Stage | 06 (83 chars) | 07 (99 chars) | 08 (75 chars) |
|---|---|---|---|
| Original worker | 66.3% | not measured | not measured |
| + OpenCC traditional-to-simplified | 78.3% | not measured | not measured |
| + "著" rule, Taiwan readings table | 84.3% | not measured | not measured |
| + "地" rule, 一/不 tone sandhi | 85.5% | 83.8% (83/99) | not measured |
| + fixed-readings word table | 90.4% | 85.9% (85/99) | not measured |
| + "得" rule, extended "地" whitelist, "差" in the Taiwan table | 92.8% (77/83) | 90.9% (90/99) | **93.3% (70/75)** (first measurement, not tuned for it) |
| + 個 neutral tone, 隻, 12 OpenCC-collision characters, verb 數 (2026-12-22) | 94.0% (78/83) | 91.9% (91/99) | 93.3% (70/75) |
| + 背 (carry) -> ㄅㄟ | 95.2% (79/83) | 91.9% (91/99) | 93.3% (70/75) |
| + 得 after any verb or adjective, 還, 長, V得了, 種子, 數 + object | 96.4% (80/83) | 94.9% (94/99) | 94.7% (71/75) |
| + 倒 fall / pour (2026-12-25) | 97.6% (81/83) | 94.9% (94/99) | 94.7% (71/75) |
| + single-reading characters, 個 after blanks, 長 after 較 / 多, words from the 數學考卷 set (2026-12-28) | 97.6% (81/83) | 94.9% (94/99) | 96.0% (72/75) |
| + 覺 of sleep, 教 "to teach" (review, 2026-12-28) | 98.8% (82/83) | 94.9% (94/99) | 96.0% (72/75) |

**Final validation set 09 (measured once, on 2026-12-17): 96.4% (80/83)**, using the pipeline of that date (rules added later, such as 個, 隻, the OpenCC-collision characters, verb 數 and 背, were not re-measured on 09 except once more on 2026-12-22 after all but 背, which gave the same 96.4%; the public figure is still that one) (the MOE dictionary is not adopted). Do not tune rules for it again; a new setting needs a new validation set.

**Extra comparison on 09 (requested by the author, so 09 is no longer a clean validation set)**: adding the MOE dictionary (concise edition, keeping our word tables) = 97.6% (81/83), one more character correct than the current 96.4% (80/83) (the 差 of 時差, ㄔㄚ). The sample is too small for the difference to be statistically meaningful.

Note: the errors in 06 and 07 took part in rule design, so those numbers are **inflated**; 08 was first measured without prior tuning and is closer to reality. The public figure is 09's alone (final validation set, measured once).

**The answer keys were corrected against the MOE dictionary (confirmed by the author)**: 著 of 「著急」 -> ㄓㄠ (06), 「髮」 -> ㄈㄚˇ, 模 of 「模樣」 -> ㄇㄛˊ (08); the Taiwan table gained the same three entries. After the correction the 06, 07 and 08 scores did not change (the current pipeline was changed to match).

## Layout: 保留原頁 (default, `zhuyin/overlay_layout.py`)

- Every output page shows the **original page as the background** (same page size) with the rewritten text removed by `apply_redactions` (pictures and line art kept). The text is written back with zhuyin straight on the background; **a white backing (82% opaque) is drawn only where the text lands on a dark or busy part of the background**, and only while the user leaves the checkbox 「字看不清楚時加白底」 ticked (inside the preview section, under the page arrows and above the layout numbers; shown only for 保留原頁, ticked by default, reset by 還原預設值; `backing=0` turns it off) (author's choice 2026-12-25; judged on a 30 dpi grey sample under the text: mean grey below 175 or standard deviation above 28)
- Each text block gets a region grown from its original box to the right (to the edge of its half of a spread, the next block or a picture beside it) and down (to the next block or picture below the grown width; a picture the text already sits on, such as a full-page illustration, is no obstacle). On a page with two text columns a block grows only inside its own column, and the flowing rest runs column by column too (left column below the last text in place, then the right column from just below a spanning title), so the page keeps its two columns at every size (author's choice 2026-12-25: 保留原頁 always keeps the columns, like a newspaper; a reader who wants one column picks 圖上文下). A centred title is recognised as centred (`_align`) and grows on both sides; a block that shares its left edge but not its right edge with another block is body text, not a centred title (a paragraph's one long line near the middle of the page, as HTML or Word exports produce; 2026-12-25). A bordered table is an obstacle like a picture: text in place and the flow never run onto it (a "table" covering over 40% of the page, or overlapping text we rewrite, is a frame find_tables mistook for one and is ignored; `TABLE_OBSTACLE_MAX`). The flowing rest starts at the page's own left margin (that of its left-aligned text) so its lines line up with the text in place, unless that costs an extra page, when it may use the full width as before Sizes follow the layout numbers (body at the chosen size, headings capped at 36 pt)
- A block whose first line would already run into the text or picture right below it (e.g. a poem's close lines at a large size) does not stay in place but moves on with the flow, so lines are never written over each other (`INK_HEIGHT`; a block that ends at the page edge keeps the old behaviour). A block that runs over by at most 3 lines is shrunk (down to 75%) to stay in place. Otherwise the blocks stay in place up to that block, and **the rest flows on in reading order**: in one column (each half of a spread on its own), in the vertical bands no sizeable picture covers, first below the last text in place, then on **extra pages with the same background**. A page that is (nearly) all picture gets the flowing text on top of the picture
- **Bordered tables get zhuyin in their cells** (author's request 2026-12-27): each cell's text (PDF: the lines whose centre is in the cell, from `find_tables` cells; scan: the recognised lines in the cells found from the table's ruled lines, hairlines of 0.1 pt included, `_grid_cells`) is covered and written back in its cell, centred if it was centred, else from where it started, at its own vertical centre. One size for the whole table where it can (the biggest at which every cell takes its text, down to `TABLE_MIN_SCALE` 0.5), else cell by cell; a cell that can't take its text even at half size stays as it is, and only then is the table counted in `tables_kept_as_image` (note 「有些表格格子的字太多放不下，維持原樣沒有加注音」). The body size comes from the text outside tables (theirs is often smaller). A "table" that is no obstacle (a frame find_tables mistook for one) is left alone as before. 圖上文下 and 純文字 still keep tables as pictures
- A block that overflows by at most 3 lines shrinks (75%, scans 60%) also when not even one line fits above the text below it (2026-12-27: a heading over a table moved to the end of the page)
- More layout rules (2026-12-27, all PDFs and scans): when most blocks of one size on a page had to shrink, by different amounts (a tightly set list), they all take the smallest of those sizes; a paragraph cut short in place runs on at its own line pitch (no paragraph gap inside it); boxes drawn with lines (an illustration placeholder, a dashed caption box; `_drawn_frames`) are obstacles like pictures, also on the extra pages; lines stored as separate blocks are not joined when the next starts a list item (「5.」) or is a centred line wider on both sides (a poem), and are joined when the previous stopped short only because the next characters could not start a line (「……最快樂的一」 / 「天。」」); punctuation that starts a block (a paragraph running on below a picture) goes back to the end of the block before it; a short centred line is not taken for body text because another centred line starts at the same place (`_align`)
- Left as they are on the background (no zhuyin): rotated text, arcs, multi-column vertical text, single-column vertical text. Pages with a picture but no text are copied as they are (reported as picture-only pages, unless the page has a bordered table or a region left as it is: then it is reported as such, 2026-12-25); blank pages are left out; a file with no text at all is a scan
- Measured 2026-12-24 on 23 PDFs: a 24-page picture book gives 24 pages (圖上文下: 36); text-heavy pages give about as many pages as 圖上文下

## Scanned pages (`zhuyin/scan_ocr.py`, author's decision 2026-12-26)

- **Which pages**: a selected page with no text layer whose pictures cover at least 30% of it (`needs_ocr`); only in 保留原頁 and 純文字. The page is rendered at 200 dpi (grey JPEG) and sent to Cloud Vision `images:annotate` (DOCUMENT_TEXT_DETECTION, hint zh-Hant), synchronous, up to 6 pages at a time, from the conversion child
- **Cost cap**: site-wide pages a month (`ZHUYIN_OCR_MONTHLY_PAGES`, default 950, inside Vision's 1000 free pages; the live service has 10000 since 2026-12-27, author's decision, paid from the free-trial credit until 2027-03-22, at most about USD 13.5 a month; Firestore document `ocr-YYYYMM` in production, memory locally). The parent sets aside what the child says it needs after validation and takes back what was not sent. Pages over the cap stay pictures (note 「這個月的掃描檔辨識額度用完了…」; a file with nothing else: `ocr_quota` 429)
- **Cache**: what was read is kept in the instance's memory for 10 minutes by the SHA-256 of the picture sent (`OcrCache`), so preview and conversion of the same page send it once; nothing on disk or in storage. Privacy notice on `/legal`: Google's Data Usage FAQ says synchronous Vision requests are processed in memory, not stored, not used for training
- **From the answer to text**: Vision paragraphs become blocks of a `get_text("dict")`-like structure (`text_dict`), so reading order, columns, alignment and both layouts work unchanged; half-width punctuation next to Chinese becomes full-width; a blank between brackets comes back as ideographic spaces (「（　　　）」); a piece starting with closing punctuation joins the line on its left; a line starting with a list marker starts a block; a column of single characters is vertical text
- **The scan** (`analyse_scan`, 36/72 dpi with Pillow): the paper colour is read around the text; ink is what differs from it by more than 24; ink pieces are grouped (union-find); a thin-line frame around text in rows and columns is a **table** (its text left as it is, like bordered tables), around other text a **frame** (speech bubble, answer box: text inside stays inside), anything else an **obstacle** (pictures, answer lines); ink within 18 pt of the edge is the scanner's edge. A paragraph is written back when the band just outside its (widened) text area is calm: no more than 12% of neighbouring pixels differ (white paper, a plain sky with a cloud, a speech bubble, a dark band; lines and frames don't count, a dashed box changes at every dash); on a busy picture, with zhuyin already (at least two zhuyin letters), or in a table it is left as it is. On a scanned page black text on a dark background always gets the white backing, even with 「字看不清楚時加白底」 off. Noise (2026-12-26, from a batch of 38 fake scans in five qualities: clean, tilted, photocopied, yellowed, low resolution): specks of a few pt are ignored; a sparse frame touching the paper's edge (a copier's dark strip, the corners a straightened page shows) is not a table or frame; a tone mark with no zhuyin letter beside it is a speck the service read as one and is dropped; a lone ㄧ among characters is 一; the text area is widened by 0.3 of a character height (a bold copy's strokes spill past the boxes)
- **Tilted scans are straightened** (author's request 2026-12-26): the tilt is the median slope of the recognised lines (`skew_angle`, 0.3-10 degrees); the page is rendered at 200 dpi, turned straight (`straighten_pages`) and the recognised boxes turned with it, so the result is level and covering a line no longer eats the answer line next to it
- **Fill-in templates stay as they are** (「＿＿愈＿＿愈＿＿。」, author's report 2026-12-26): characters sitting on an answer line that runs on past them (an unbroken line under them from just left to just right) were drawn to fit that line at their own size; rewritten bigger they would no longer sit on it. A label beside its blank (「姓名：＿＿」) is not a template and gets zhuyin
- **Pieces of one paragraph**: lines of one recognised paragraph that sit side by side (labels on one row, two columns read as one) become separate blocks; widely spaced lines the service cut into separate paragraphs are joined back (the previous runs to its column's right edge, the next starts at the same left edge, similar size, at most two lines below); a scanned block counts its lines when columns are looked for (`TextBlock.lines`)
- **A label's blank follows the label** (「姓名：＿＿」, author's report 2026-12-26): the old line at the foot of the small label would cross the bigger label written back, so it is covered and drawn again from the new label's end, at its foot, about as long as before but never into the next label. A lone dash before a heading is 「一、」 (the service reads 一 as a dash and drops the 、); a dash between two characters is 一; a piece of one or two characters read on its own just left of a line on its row (「四、」 before 「閱讀測驗」) takes that line's character height (`_short_heads`; a flat 四 measured alone came out at half the heading's size, 2026-12-28)
- **Picture-book pages** (author's decision 2026-12-26): a scanned page whose picture runs to the page's edges (at least 30% of a band along the edges is picture) is treated like a picture-book PDF, where the illustration is one big picture: the text is written on it, with the backing where needed, instead of keeping clear of every cloud and tree found in the scan (the spread picture book had its right-hand text moved under the left-hand text because a cloud stopped the left text growing). White-paper pages (worksheets, articles) keep clear of their pictures and answer lines
- **Recognition is tried once more** when a call fails (20 s each, within the 90 s conversion limit); a lone 「。」」 on a row of its own is sometimes not recognised and stays on the background (rare: typesetting keeps closing punctuation off a line's start)
- **Quotes**: a paragraph that opens more 「『（ than it closes gets the missing closers at its end (the service sometimes misses a closing quote at a paragraph's end) and its last line is covered a character further right, so the quote left on the scan does not stay there on its own. Line breaking (all layouts, all PDFs, 2026-12-26): a closing mark never starts a line; when the one-character hang is used up, the character before it goes down with it (「…一起走」 / 「吧！」」, and 「地表逕流」。」 no longer leaves 。 at a line start)
- **Read marks checked against the scan** (2026-12-27): character heights within 10% of the page's usual one are that size (a poem's lines no longer come out at 17.2 / 18 / 18.4 pt); lines of one paragraph centred on one axis but starting at different places are separate lines; zhuyin typed in the text keeps its spaces and its tone marks (ㄅㄚ' -> ㄅㄚ˙); marks the service missed are looked for right after the line first (as far as a bracket's blank only after an opening or closed-up bracket), then, for a paragraph left open, on a row below it; dark marks on a cloud or bubble and the dots of an ellipsis (「啦.」 -> 「啦……」) are found at 144 dpi; a 「。」 after a heading that the scan does not show (a copier's speck) is dropped; `analyse_scan` works on copies of the lines (it runs twice on them)
- **Phone photos made into a PDF** (2026-12-27, the author's test): such a page is 3024 x 4032 pt (one pt per pixel), far too big a picture for the service at 200 dpi; a scanned page longer than A3 is first scaled to A4's length (`fit_pages`, its picture kept as it is), so recognition works and the text is set at a sensible size. A line that stops well short of its column's right edge, with a line under it, ends there (a poem's or a song's lines); a slash between two readings read as a tone mark or skipped is put back (「（ㄓㄠˊ／ㄓㄜ）」)
- **Covering**: each covered rect is filled with what lies just above and below it, blended top to bottom (yellowed paper and uneven light change colour across a page; a flat colour showed as a box). All the patches of a page go in as one picture (colours as a JPEG, the shape as a separate mask: given one picture with transparency PyMuPDF blackens the transparent part and every patch showed a grey outline): inserted one by one, each made PyMuPDF look at every picture already on the page, and a scanned test in 字旁注音 (two thousand patches a page) took 50-220 s and timed out (2026-12-29/30, 10 scanned tests from the melances.com test bank: now 2-46 s, 3-11 s for most). `analyse_scan` remembers its fill-in template and in-table checks per line, picks the pieces on a line's row once when it looks for unread marks, and makes the lines' boxes once (a test full of tables took 130 s in those checks; the output identical to the pixel). 字旁注音 cuts out no unread mark with no width (a scanned test crashed on one)
- **保留原頁**: the rewritten lines are covered with the paper colour around them, then written back like any other text; the obstacles and frames replace the page's images in `_grow` / `_free_bands`; on scans only, a thin line beside a label (its blank, on the label's own row) stops it growing neither to the right nor downwards, and a block that overflows by at most 3 lines may shrink to 60% (75% elsewhere): scanned worksheets are set tight around their own small print
- **Local development**: `ZHUYIN_OCR=vision ZHUYIN_GCP_PROJECT=<project> ZHUYIN_OCR_TOKEN_CMD="gcloud auth print-access-token"` (the token command is refused in production, where the service account is used)
- Errors: `scan_needs_keep` 422, `ocr_quota` 429, `ocr_failed` 503, `scan_no_plain_text` 422; all of them and `scanned_pdf` give the daily quota back
- Measured on 12 original pages made into clean and rough scans (2026-12-26): Vision read 99.9% / 99.7% of the characters with none read wrongly (RapidOCR 100% / 99.9% but gave Simplified characters and took zhuyin for characters, and needs about 1.4 GB); about 0.7 s a page

## Layout: 字旁注音 (`mode=inline`, `zhuyin/inline_layout.py`, 2026-12-28)

- Every character stays where it is: each Chinese character is covered and drawn again smaller, centred with its zhuyin on its old centre, so brackets, blanks, answer lines, tables, numbers and pictures never move (tests and worksheets came apart in 保留原頁). PDFs and scans (scans after recognition, straightening and the A4 scaling of photos, like 保留原頁); output pages = source pages
- Size: the room of a character is the distance between neighbouring Chinese characters' centres on its line (the tightest step that is not far below the line's usual one); a paragraph keeps one scale, and text of one size on a page (within 12%) takes the smallest scale its paragraphs need. A character set tighter than its line shrinks a little more on its own; text too tight for any zhuyin at 45% (`MIN_SCALE`) stays as it is (counted as a region left as it is). Dense text comes out at about 50-60% of its size: the note suggests printing larger
- The character comes first, the zhuyin helps (author's choice 2026-12-28): the character keeps the size its room allows (`CHAR_KEEP` 1.0) and the zhuyin is about 0.3 of it, brought up towards 2.5 pt (`MIN_ZY_PT`) only with room left free. Floors tried that day (zhuyin at least 3.5 pt; the character giving up 10%) shrank a test's 12 pt characters to about 5 and 7.5 pt; now about 8 pt with 2.1-2.5 pt zhuyin
- Digits, punctuation, brackets and circled numbers are drawn again at the same scale (a line keeps one proportion); the marks of a blank (＿ _ — ─) stay as they are. On a scan, marks the service did not read (a 「）。」 left out, a missed closing quote) are cut from the scan and pasted back smaller in their place
- Each character keeps its colour and weight (bold spans use the Medium font); on a scan, light text on a dark band (the ground around the line read on the page itself, below 0.45) is drawn white with white zhuyin
- The layout numbers do not apply (hidden in the page)
- When no paragraph of the file gets zhuyin, the child logs `event=inline_nothing` with counts of why paragraphs were skipped (`skipped_tight`, `skipped_zhuyin`, `skipped_mismatch`, `skipped_no_han`, `skipped_pages_without_text`; only when a paragraph was skipped, never any text), and if some were too tight the answer is `inline_too_tight` 422 (quota given back): 「這份 PDF 的字排得太密，字旁放不下注音，請改用「原頁大字」」 instead of the scan message (2026-12-29: a 769 KB file 原頁大字 converted came back from 字旁注音 as 「可能是純圖片」)
- Speed (2026-12-29, first day of real traffic): the characters to take away from a PDF page are marked one thin line per run of characters, not one dot per character (each redaction mark makes PyMuPDF look at all the page's marks, so time grew with the square of the characters: an 11-page exam took 37 s, a 28-page file ran past the 90 s limit); now 10-30 times faster, the output identical to the pixel (`_erase_runs`). Since 2026-12-29 characters alone on their line that stack in one column (vertical text) are joined by one vertical mark too (vertical 國語 tests took 12-34 s, one over 15 minutes with zhuyin-font text skipped; now 1-2 s, identical to the pixel), and no mark may touch the box of a character not drawn again (rotated brackets, text in a zhuyin font): a run that would is marked character by character at a free spot of each box. Vertical text gets zhuyin beside each character but at a cautious 63% of its size (the room between columns is not measured yet)

## Layout: 純文字 (`mode=text`)

- The 圖上文下 engine with every picture left out (bordered tables stay, they hold content); picture-only pages disappear and the fallback regions are left out too

## Layout: 圖上文下 (option A, drawn directly with reportlab)

**Module split** (to move to a zhuyin-font approach, only `zhuyin_painter` needs replacing)
- `document_extractor.py`: extracts content, with text paragraphs and images in reading order
- `layout.py`: line breaking, pagination, image placement
- `zhuyin_painter.py`: how zhuyin is drawn. Layout uses it only through `cell_width()` and `draw()`

**Page rules**
- **One source page -> one output page**: the page's images are scaled proportionally and placed on top; the text, with zhuyin, is set below using the **full page width** (the original text-box width is not reused)
- **Text-only pages flow into each other** (approved by the author 2026-12-22): consecutive source pages with no images, no tables and no spread are laid out as one continuous text, so the zhuyin's taller lines don't leave the rest of an output page blank before the next source page. A paragraph cut by the page break (the last block is at least 15 characters long, has no sentence-ending punctuation and the next block has the same size and alignment) is joined. A page break is kept when the page before stops early (its text doesn't reach 80% of the page height: a cover, the end of a chapter, a single worksheet). Pages with images or tables keep "one source page -> its own page(s)". Implemented in `layout.merge_text_pages`
- If it doesn't fit, shrink the images first (down to 1/3 of the page height) and only then continue on the next page; when the overflow is small, shrink further to 15% to pull it back onto the same page and avoid a page with just one or two lines
- **Reading order** is by position (top to bottom, left to right), not the order recorded inside the PDF. **Two text columns side by side are read one after the other** (left column first; a title spanning both comes first), also when the PDF keeps both columns' lines interleaved in one block (`_split_line_columns`, `_ordered_paragraphs`; a column needs at least 3 lines and lines at least 30% of the region wide, so label / blank rows are not taken for columns). Only what lies beside the other side counts as column text: a title or byline above where the other column starts is read before the columns (2026-12-25: a magazine page's titles above the left column hid its two columns and the lines were interleaved). A drop cap (a paragraph's first character set large, as its own block, with the first lines beside it) rejoins the start of its line at that line's size (`_absorb_drop_caps`, at least 1.8x the text beside it). Before 2026-12-25 lines at the same height in two columns were interleaved and joined into one paragraph
- **Spreads** (landscape pages with text on both halves):
  - **A big image crossing the midline** (at least 10% of the page area) -> **do not split**: the whole image goes on top, then the left-half text, then the right-half text
  - **No spread-wide image** -> split at the midline into a left and a right page, left first
  - Text on only one side -> treat as a normal page, no split
- **Vertical text**: single-column, vertically adjacent single-character blocks are merged into one line
- **Fallback rule: keep regions we don't understand as they are.** A text region whose reading order can't be determined is **not extracted**; the whole region is kept as an image (no zhuyin, but no garbled output). Current criteria:
  - **Rotated text**: the text direction isn't horizontal (PyMuPDF line dir is not (1, 0))
  - **Arcs / scattered characters**: three or more horizontally adjacent small blocks of at most 2 characters
  - **Multi-column vertical text**: two or more vertical columns whose centres are less than 3 characters apart and whose vertical ranges overlap
  - A region already inside an image is kept with that image (the text is not deleted); otherwise it is cropped into an image of its own
  - Two adjacent small blocks are still merged into one text line (not counted as not understood)
- **Duplicate-text merging**: to make bold or shadow (or to overlay a zhuyin font layer), the source PDF draws the same text twice. Handling:
  - on one page, lines with identical content and an offset of at most 4 pt keep only one copy
  - two blocks whose text (punctuation removed) is identical or part of the other and whose positions overlap by more than 50% -> keep the longer text (usually the one with punctuation)
  - within one block, a "one character per line" layer that together spells the other lines' text is dropped
- **Bordered tables are kept as they are**: PyMuPDF's `find_tables()` finds tables with borders and at least 2 rows x 2 columns; the whole table region is kept as an image (the fallback rule applies) and the text inside is not extracted, so characters in a table get **no zhuyin**; everything outside the table is annotated as usual. **The table image stays in its original reading order**, arranged with the surrounding text by its original vertical position (illustrations still go at the top of the page). **A table image may only be enlarged proportionally (at most 1.5x) up to the page width and never distorted**; it is rendered at a higher resolution (up to 300 dpi, 1800 px wide) to avoid blur, and the vertical spacing is reduced. Tables without borders are not detected and not handled
- **Isolated digits** at the top and bottom page edges (page numbers, prices, barcodes) are filtered out; digits in the body text stay
- **Spaces** (review 2026-12-28): one space is kept between two words or numbers and between a word or number and Chinese (「apple 蘋果」, 「有 3 個」); other whitespace goes
- **One sentence a line stays apart** (`_split_short_lines`, review 2026-12-28, all layouts): within a PDF text block, a row that stops more than two and a half characters short of the block's right edge, with more below it, ends its paragraph; and when some rows are short and every row ends a sentence (。！？」), every row is its own paragraph
- **Word exports with /ActualText** (all layouts, `pdf_service.page_text`, 2026-12-28, a user's report): on a page where MuPDF piles three or more characters on one spot with no width (the text of an ActualText tag standing for glyphs drawn one by one; the tail of the line then also came a second time), the page's text is read glyph by glyph (`TEXT_IGNORE_ACTUALTEXT`), unless that gives more unreadable characters (private-use codes, U+FFFD). 字旁注音 had left such paragraphs without zhuyin. Of 1,414 local test pages only that page triggers it
- **Text in a zhuyin font stays as it is** (all layouts, `pdf_service.is_zhuyin_font`, 2026-12-29: font names with 注音, ZhuYin, Bpmf or Bopomofo). Schools set text in fonts that draw each character with its zhuyin (文鼎標楷注音, 書法中楷（注音一）, BpmfZihiSans) or draw only the zhuyin (文鼎注音窄字 / 寬字, ZhuYinEX, 書法居中（注音一）): the text layer holds 「聖」 while the page shows 「ㄕㄥˋ」, a 國字注音 question, and drawing it again printed the answer. 字旁注音 skips such characters one by one (and never erases their boxes); the other layouts keep a block or table cell with such text as it is (a fallback region, reason 「注音字型」). Of 32 school tests from the melances.com test bank, more than half used such fonts
- **Rare simplified forms** (2026-12-29): where OpenCC's t2s gives a character outside the basic plane (藷 -> 𫉄, 蟳 -> 𫊻), the original character is read instead, and if pypinyin still drops a reading the segment is read character by character: a dropped reading shifted every later one and the conversion crashed (`IndexError`, a server error; 甘藷 in a science test)
- **Chinese punctuation stays full-width**; it must not be turned half-width by NFKC; the same goes for the ideographic space and full-width low line that make worksheet blanks (「（　　　）」, 「＿＿＿」, never collapsed), circled numbers ①–⑳, fractions such as ½ and ℃ (`pdf_service.KEEP_FULLWIDTH`, 2026-12-25)
- Zhuyin symbols already in the source must display normally (not become ■) and must not be annotated again

**How zhuyin is drawn**
- Vertical, to the right of each character; leave enough space between the zhuyin and the next character
- Characters use Regular and zhuyin uses Medium (static files instanced from a variable font); **do not use Thin**
- **Tone-mark positions follow the MOE 《國語注音符號手冊》 (2000 edition)**:
  - tones 2, 3, 4: at the **upper right of the last zhuyin symbol**
  - tone 1: not marked
  - neutral-tone dot: above the **whole zhuyin group**
  - proportions for reference: character 30:30; a vertical zhuyin group 30 (high) : 15 (wide); a single symbol about 9:9
  - the above is compiled from secondary sources; if the handbook itself or textbook photos become available, they take precedence
  - implemented in `StackedZhuyinPainter`: proportions and positions are class constants; the vertical fine-tuning of tone marks and the dot (`TONE_RAISE`, `DOT_GLYPH_OFFSET`) depends on where the font puts its glyphs

## Supported scope

| Case | Behaviour |
|---|---|
| Ordinary text PDFs, children's stories, picture books (including spreads) | Supported |
| Password-protected PDFs, and PDFs whose publisher forbade modifying or copying them (open without a password, permission flags) | Refused: 「這份 PDF 有密碼保護，請先解除密碼再上傳」 / 「這份 PDF 的出版者設定了禁止修改或複製，所以沒辦法加注音」 (`encrypted` / `restricted`, author's decision 2026-12-25) |
| Scanned files (no text layer) | **Read with Google Cloud Vision** in 保留原頁 and 純文字 (author's decision 2026-12-26, see "Scanned pages" below); 圖上文下 refuses them with `scan_needs_keep`. A file with no text even after recognition: `scanned_pdf` 「這份 PDF 沒有找到可以加注音的文字（可能是純圖片）」 (or `scan_no_plain_text` when all its text is on pictures, in tables or already has zhuyin). With `ZHUYIN_OCR=off` scans are refused as before. The 「希望支援掃描檔」 button is gone |
| A file that mixes text pages with scanned or pure-picture pages | The text pages get zhuyin; the picture-only pages are copied into the output as they are, and the result page says so by kind, without page numbers (author's choice 2026-12-25): 「掃描檔或純圖片頁不會加注音，其餘頁面已加好」; with bordered tables too 「表格、掃描檔或純圖片頁都不會加注音，其餘頁面已加好」; tables alone 「表格內的文字不會加注音」; skipped blank pages 「空白頁已略過」. `notes.image_only_pages` still lists the pages. A file with no text at all still gets the scanned-file error |
| Bordered tables | 保留原頁: **zhuyin in each cell** (shrunk to fit; a cell too full stays as it is). 圖上文下 / 純文字: kept as is (as an image), no zhuyin |
| Tables without borders | Not supported; just output as ordinary text with no special logic |
| Arcs, rotated text; multi-column vertical text (e.g. author names on covers, QR captions) | **Kept as is (as an image)**, no zhuyin, but no garbled output |

## Baselines to hold before launch (report each one when done)

### Security
- API keys and passwords must not appear in code or git history; always use environment variables or a secret manager
- Storage must not be public
- Uploaded files must be verified to really be PDFs, and malicious or corrupt files must not be able to crash the service

### Cost control
- A file-size limit (e.g. 20 MB) and a page limit (e.g. 30 pages)
- A per-IP daily conversion limit
- A cloud **budget alert** (e.g. notify when a month exceeds 10 USD)

### Privacy and copyright
- The site states that files are used only for conversion, deleted automatically after 24 hours, and not used for anything else
- Terms of use: users must confirm they have the right to use the content they upload
- **Never store, publish or share** any user's converted content; no sample galleries, public share links or the like
- Provide a **contact method** on the site so rights holders can request action
- **Promotional material may use original content only** (e.g. the test story 〈小熊的大雨傘〉), never conversions of any copyrighted reading
- The service **stays free with no ads**. Any change must be discussed with the author first (legal advice needed first)

### Analytics

The MVP builds no back office of its own and uses ready-made tools, aiming at a **monthly cost close to 0**:

| Data | Tool | Cost |
|---|---|---|
| Site traffic, unique users, return rate, funnel | **Umami Cloud free Hobby plan** (no cookies; built-in funnel and retention analysis) | Free |
| Conversion success/failure, failure reasons, processing time | **Google Cloud Logging**: the backend writes one structured log entry per conversion; log-based metrics feed a Cloud Monitoring dashboard | First 50 GiB per project per month free |
| Error notifications | **Cloud Monitoring alerts**: email the author on service errors or an abnormal failure rate | About 0.10 USD per alert condition per month |

Events tracked (funnel: visit -> upload -> success -> download):

| Event | Sent to | Content |
|---|---|---|
| Page visit | Umami | automatic |
| Upload started | Umami custom event | page-count range (no file name) |
| Conversion success/failure | backend log + Umami custom event | result, failure reason (scan, encrypted, too many pages, ...), page count, seconds taken |
| Click on "希望支援掃描檔" | Umami custom event | none |
| Result downloaded | Umami custom event | none |

**Returning users** (author's decision 2026-12-29): the page keeps the date of the first successful conversion in the browser's localStorage (`zhuyin.firstConverted`, no ID, never sent; nothing with Do Not Track on) and adds `returning: true|false` to `upload_start` and `convert_success` (true only on a later day than that date). Umami's own visitor hash is reset every month and changes with the IP, so it undercounts returns. The privacy notice on `/legal` describes the flag.

Principle: **never record file contents or file names**, and collect no personal data.

## Text the website must show

(The site itself is in Traditional Chinese; this lists what it must say.)

- "Polyphonic characters may have a few errors; please have a parent or teacher check" (「破音字可能有少數錯誤，請家長或老師確認」)
- The three layouts (保留原頁 writes the zhuyin text back onto the original page, with extra pages of the same background when it doesn't fit; 圖上文下; 純文字) and that text drawn as part of a picture gets no zhuyin
- Not supported for now: scanned files, tables without borders
- **Tables are kept as they are, but the characters in them get no zhuyin**
  (Both notices live on the terms page `/legal` and in the result and error messages, not in the home page footer: the author removed them from the footer to keep it short.)
- Files are deleted automatically after 24 hours
- Users are responsible for the copyright of what they upload
- A source-code link (AGPL)
- A contact method
- The feedback form collects what users write and an optional contact (never files or file names)

## Testing

**Division of test files**
- `eval/` (**under version control**, all original content): `02_story.pdf`, `03_long_article.pdf`, `04_worksheet.pdf`, `05_scanned.pdf`, `06_polyphone_test.pdf`, `06_polyphone_answer_key.csv`, `07_polyphone_holdout.pdf`, `07_polyphone_holdout_answer_key.csv`, `08_polyphone_dev2.pdf`, `08_polyphone_dev2_answer_key.csv`
- `eval_private/` (**never commit, never publish**; already in `.gitignore`): holds the **final validation set 09** (`09_polyphone_final.pdf`, `09_polyphone_final_answer_key.csv`), kept only on the author's machine so nobody can tune against it once it is public. When the folder is missing, `--final` skips it
- `test_pdfs/` (**never commit**; already in `.gitignore`): copyrighted readings, currently only `01_storyhasdrawings.pdf` (a picture book from Taiwan's Ministry of Health and Welfare). When the folder is missing or empty, the scripts skip it
- `test_pdfs/數學考卷/` (**never commit**; user-supplied 2026-12-28 from a public Google Drive folder): maths review papers of three publishers, plain and 注音版 editions made with a Bopomofo IVS font. `scripts/compare_zhuyin_editions.py` reads the readings marked in the 注音版 files (IVS selector -> reading order of the bpmfvs table) and compares them with ours character by character. A dev set like 06-08 (find problems, design general rules). First comparison: 13,380 characters, 665 different; after the fixes of 2026-12-28, 444, of which about 345 are conventions (一 / 不 tone sandhi, which those files mark inconsistently, and 和 ㄏㄢˋ, which we deliberately don't use) and many of the rest are their errors (姐姐, 便宜, 空白, 高麗菜 ...)
- `test_output/`: all output; **never commit**

**Test scripts (in `scripts/`, run from the repo root with `.venv/bin/python scripts/...`)**

| Script | Purpose |
|---|---|
| `scripts/run_quality_test.py` | Batch-converts every PDF in eval/ and test_pdfs/; from 2026-12-22 `summary.md` also lists, per dev set, every item that changed since the previous run (wrong -> right, right -> wrong); the final set 09 is never itemised; produces the polyphone report, the run record, the 06, 07 and 08 accuracy and wrong-answer lists (with a rough classification, e.g. `test_output/accuracy_errors_07.csv`), and a summary of the scanned-file and 04 special cases (`test_output/summary.md`). `--only name --pages "1-3, 10"` converts only the given file and pages; `--final` is the only way to measure the final validation set 09 (once only) |
| `scripts/report_layout.py [name]` | Lists how each source page was classified (normal / spread unsplit / spread split), how many output pages each produced, and the fallback regions and bordered tables kept as images; for 01 it also checks the reading order |
| `scripts/make_font_size_samples.py` | Uses the first page of 02 to make one PDF each at body sizes 18, 20 and 22 pt, in `test_output/font_size_samples/` |
| `scripts/show_feedback.py` | Shows user feedback received locally as a readable list |
| `scripts/compare_zhuyin_editions.py [folder]` | Compares our readings with zhuyin editions made with a Bopomofo IVS font (default `test_pdfs/數學考卷`), character by character |

(The experiment scripts comparing "MOE dictionary vs the current pipeline" and "OpenCC vs whole-sentence conversion" were deleted; their conclusions and numbers are recorded in the "Accuracy record" above.)

**Rules for using 06, 07, 08 and 09**
- **06, 07 and 08 are dev sets**: use them to find problems, design rules and add words (but rules must be general, not valid only for one sentence)
- **09 is the final validation set**: use it only just before launch, **measure once** (`run_quality_test.py --final`); **the public accuracy figure is 09's**. Until then, never look at 09's contents or errors, and never add any rule or word for it; **never use 09 to compare two settings** (compare on 06, 07 and 08; measure 09 once after a setting is chosen)
- If 09's result shows a general problem, tell the author first and let the author decide; never go back and tune rules to raise 09's score (once tuned, it is no longer a validation set)
- Answer-key columns: 句號 (sentence no.), 句子 (sentence), 詞 (word), 目標字 (target character), 正確讀音 (correct reading), 可接受讀音 (acceptable readings, from 07 on), 備註 (note). A system reading that matches either the correct reading or an acceptable reading counts as correct; a 06 note saying "讀ㄏㄜˊ亦可接受" (ㄏㄜˊ is also acceptable) counts too
- A bracketed note after the word column is an annotation: "數數（第二字）" means the second 數; "垃圾（垃）" means the target character is 垃
- Check sentences (e.g. the author's sentence groups for 得, 地, 一 and 不) are only for confirming that a rule took effect, **never for tuning rules**

**Unit tests** (`tests/`, run from the repo root with `.venv/bin/python -m pytest`): `test_pipeline.py`; `test_page_selection.py` (page selection, duplicate text, bordered tables); `test_image_only_pages.py` (scanned pages inside a text file); `test_de_rules.py` (得, 地, 差); `test_measure_words.py` (個, 隻); `test_taiwan_chars.py` (績, 跡, 乾 ...); `test_shu_verb.py` (數); `test_bei_carry.py` (背); `test_kin_terms.py` (媽媽 ...); `test_context_rules.py` (得, 了, 還, 長, 種子); `test_more_readings.py` (種, 調, 場, 一會兒 ...); `test_dao.py` (倒); `test_exam_readings.py` (single-reading characters, 個 after blanks, 長, 得到); `test_api.py` (FastAPI: success flow, error codes, rate limits, timeouts, subprocess crashes); `test_scan_ocr.py` (scanned pages, with a fake Vision built from the text layer of the page the scan was made from); `test_exam_fonts.py` (rare simplified forms, zhuyin fonts, the eraser).

**Rule**: after every change to zhuyin judgement or layout, rerun `run_quality_test.py` and report whether the 06, 07 and 08 accuracy regressed.

## MVP scope

In scope:
- Upload a PDF -> convert -> download the zhuyin PDF
- **Choosing which pages to convert** (`convert_pdf(..., pages=)`; logic in `zhuyin/page_selection.py`):
  - input format "1-5, 8, 10-12", spaces allowed; full-width digits, commas and hyphens are accepted too (enumeration commas and semicolons count as commas)
  - page numbers refer to the original PDF; output follows the original page order regardless of input order ("8, 1-3" outputs 1, 2, 3, 8); a repeated page counts once
  - nothing specified: convert everything if the PDF has at most 30 pages; over 30 pages, return an error asking the user to choose pages
  - **the 30-page limit counts the selected pages**, not the total pages of the original PDF
  - error messages (shown directly to the user): page out of range, unreadable format, reversed range (5-3), page numbers start at 1, more than 30 pages selected, nothing specified and over 30 pages
  - a selected page that is part of a spread follows that page's normal spread rules
- A single-page front end (upload, progress, download, all the notices)
- **Feedback**: a fixed "意見回饋" (Feedback) button at the bottom-right of the page that opens a small panel attached to the button (not a modal, does not block the page). Kinds: wrong zhuyin / problem / feature request / other. For "wrong zhuyin" the user fills in the word (a short sentence may be pasted) and optionally the correct reading (zhuyin, pinyin or "第三聲" all work), with optional extra detail; other kinds need 5-2000 characters; optional contact; the user may tick to attach the error code, request ID and browser info. **No screenshots** (to avoid receiving uploaded content, and for privacy and storage reasons). Every conversion has an 8-character random request ID (in the response and the logs); a user who attaches it lets us find that conversion in the logs. A "wrong zhuyin" report is an already-labelled test case that can be folded into the dev sets. `POST /api/feedback`; every entry is stored as one JSON line (locally `feedback/feedback.jsonl`, never committed; in the cloud it is also written to the structured log and collected by Cloud Logging). **No files, file names or IPs are collected**; there is a honeypot field, length limits and a per-IP daily limit. Feedback text and contact details are personal data, and the privacy notice must say so
- All the baselines above

Out of scope (until users ask):
- Accounts, login, payment, ads
- Batch conversion, online editing of zhuyin, pinyin output
- OCR for scanned files, table support
