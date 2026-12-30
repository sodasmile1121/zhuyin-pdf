"use strict";
const $ = (id) => document.getElementById(id);
const MAX_MB = 20;
const MAX_PAGES = 30;
const DEFAULT_MODE = "inline";   // 字旁注音 first and chosen at the start (author's choice 2026-12-30: most users pick it)
let chosen = null;
let convertStarted = 0;   // performance.now() when the current conversion started (for the timing event)

/* ---------- Analytics (Umami): only counts and reasons, never file names or contents ---------- */
function track(name, data) {
  try { if (window.umami && window.umami.track) window.umami.track(name, data); } catch (e) { /* analytics must never break the page */ }
}
// Returning users (author's decision 2026-12-29): the date of the first successful conversion is kept in this browser only
// (no ID, never sent); a conversion on a later day is marked returning. Nothing is kept with Do Not Track on.
const FIRST_KEY = "zhuyin.firstConverted";
const today = () => new Date().toISOString().slice(0, 10);
const noTrack = navigator.doNotTrack === "1" || window.doNotTrack === "1";
function firstConverted() { try { return localStorage.getItem(FIRST_KEY); } catch (e) { return null; } }
function isReturning() { const d = firstConverted(); return !!d && d !== today(); }
function rememberConverted() {
  if (noTrack || firstConverted()) return;
  try { localStorage.setItem(FIRST_KEY, today()); } catch (e) { /* private mode: nothing kept */ }
}
function pageBucket(n) { return n <= 5 ? "1-5" : n <= 15 ? "6-15" : "16-30"; }

const show = (id, on) => { $(id).hidden = !on; };
function resetMessages() { show("status", false); show("error", false); show("result", false); }

/* ---------- Page-number input: live format check (the server has the final say) ---------- */
function normalizeSpec(s) {
  return s.normalize("NFKC").replace(/[、，;；]/g, ",").replace(/[–—－‐‑‒―~～ー]/g, "-").replace(/\s+/g, "");
}
function checkPagesFormat(raw) {
  const spec = normalizeSpec(raw);
  if (!spec) return { ok: false, empty: true, msg: "請輸入要轉換的頁碼，例如 1-5, 8, 10-12" };
  const seen = new Set();
  for (const token of spec.split(",")) {
    if (!/^\d+(-\d+)?$/.test(token)) return { ok: false, msg: `頁碼格式看不懂：「${token || "（空白）"}」，只能有數字、逗號和連字號` };
    const [a, b] = token.includes("-") ? token.split("-").map(Number) : [Number(token), Number(token)];
    if (a > b) return { ok: false, msg: `頁碼範圍顛倒：「${token}」，請寫成「${b}-${a}」` };
    if (a < 1) return { ok: false, msg: "頁碼要從 1 開始" };
    for (let p = a; p <= b && seen.size <= MAX_PAGES; p++) seen.add(p);
    if (seen.size > MAX_PAGES) return { ok: false, msg: `你選了超過 ${MAX_PAGES} 頁，一次最多轉換 ${MAX_PAGES} 頁` };
  }
  return { ok: true, count: seen.size, list: [...seen].sort((a, b) => a - b) };
}

function refresh() {
  const partial = $("partial").checked;
  show("pages-box", partial);
  const input = $("pages"), msg = $("pages-msg");
  let pagesOk = true, pagesWhy = "";
  if (partial) {
    const r = checkPagesFormat(input.value);
    const beyond = r.ok && pv.total ? r.list.find((p) => p > pv.total) : 0;    // the page count is known once the file has been read in the browser
    if (beyond) Object.assign(r, { ok: false, msg: `頁碼超出範圍：這份 PDF 只有 ${pv.total} 頁，但你選了第 ${beyond} 頁` });
    pagesOk = r.ok;
    pagesWhy = r.ok ? "" : (r.empty ? "請輸入要轉換的頁碼" : r.msg);
    const showErr = !r.ok && !r.empty;
    input.classList.toggle("bad", showErr);
    msg.classList.toggle("bad", showErr);
    setText(msg, r.ok ? `會轉換 ${r.count} 頁` : (r.empty ? "可以用逗號分開多段，用連字號表示範圍" : r.msg));
  }
  // why the button can't be pressed: shown on hover, and on a tap or click on the greyed-out button
  const why = $("go").dataset.busy === "1" ? "正在轉換中，請稍候" : !chosen ? "請先選擇 PDF 檔案" : pagesWhy;
  $("go").disabled = !!why;
  setText($("go-why"), why);
  if (!why) $("go-wrap").classList.remove("tell");
  pvOnSelection();                                     // the preview follows the chosen pages
  resultSync();
}

$("go-wrap").addEventListener("click", () => {      // the disabled button itself gets no clicks (pointer-events: none), its wrapper does
  if (!$("go").disabled) return;
  const wrap = $("go-wrap");
  wrap.classList.add("tell");
  clearTimeout(wrap._t);
  wrap._t = setTimeout(() => wrap.classList.remove("tell"), 3000);
  if (!chosen) $("drop").focus();
  else if ($("partial").checked) $("pages").focus();
});

function setFile(f) {
  resetMessages();
  chosen = f || null;
  $("drop").classList.toggle("has-file", !!f);
  $("file-hint").classList.toggle("warn", !!f && f.size > MAX_MB * 1048576);
  if (!f) {
    setText($("file-label"), "按這裡選擇 PDF，或把檔案拖到這裡");
    setText($("file-hint"), `檔案大小上限 ${MAX_MB} MB`);
  } else {
    $("file-label").textContent = f.name;
  }
  // A new file starts afresh: the page selection belonged to the previous one (it may have been ticked for a long or big file)
  $("partial").checked = false;
  $("pages").value = "";
  $("chips").textContent = "";
  resetLayout(true);                   // and so do the layout settings on the right: back to the defaults
  if (f) {
    setText($("file-hint"), `${(f.size / 1048576).toFixed(1)} MB．按一下可以換檔案`);
    if (f.size > MAX_MB * 1048576) {      // big file: upload only the pages the user selected
      setText($("file-hint"), `${(f.size / 1048576).toFixed(1)} MB，超過 ${MAX_MB} MB，請在下面選要轉換的頁碼`);
      $("partial").checked = true;
    }
  }
  pvReset();
  refresh();
}

// Put a message into an element so that, when it has to wrap, it breaks only after a comma, a bracket or a closing quote (never in the middle of a phrase)
function setText(el, text) {
  el.textContent = "";
  String(text).split(/(?<=[，、；：。？！）」』])(?![，、；：。？！）」』])|(?=（)/).forEach((part) => {
    if (!part) return;
    const s = document.createElement("span");
    s.className = "clause";
    s.textContent = part;
    el.appendChild(s);
  });
}

function showError(err) {
  lastErrorCode = err.code || "";
  if (err.request_id) lastRequestId = err.request_id;
  show("status", false);
  $("go").dataset.busy = "0";
  setText($("error-text"), err.message || "發生了預期之外的錯誤，請稍後再試");
  show("error", true);
  if (err.code === "expired") track("download_expired");        // (not a failed conversion: counted on its own)
  else track("convert_fail", { reason: err.code || "client" });
  if (err.code === "too_many_pages" && err.details && err.details.total_pages) {
    offerRanges(err.details.total_pages, err.details.max_pages || MAX_PAGES);
    $("pages").focus();
  }
  refresh();
}

/* Over the page limit: tick "convert only some pages" automatically and offer ranges such as 第 1–30 頁 */
function offerRanges(total, max) {
  $("partial").checked = true;
  const chips = $("chips");
  chips.textContent = "";
  for (let a = 1; a <= total; a += max) {
    const b = Math.min(a + max - 1, total);
    const btn = document.createElement("button");
    btn.type = "button";
    btn.textContent = `第 ${a}–${b} 頁`;
    btn.addEventListener("click", () => { $("pages").value = `${a}-${b}`; refresh(); });
    chips.appendChild(btn);
  }
}

/* [2, 3, 4, 7] -> "2–4、7" */
let resultExpires = 0;   // when the result on show is deleted (ms); a click after that explains instead of opening an error
function showResult(body) {
  show("status", false);
  resultExpires = Date.parse(body.expires_at || "") || 0;
  const n = body.source_pages.length;
  $("result-text").textContent = `轉換完成，共 ${body.output_pages} 頁`;      // no thumbnail: the preview beside it already shows the result
  const notes = [];
  // what got no zhuyin, by kind only (no page numbers: the preview shows the pages; author's choice 2026-12-25)
  // pages that stayed a picture: in 保留原頁 and 純文字 a scan has been read, so those are pictures without text (or scans
  // the month's recognition didn't cover); 圖上文下 doesn't read scans
  const tables = !!body.notes.tables_kept_as_image, pictures = (body.notes.image_only_pages || []).length > 0;
  const reflow = body.mode === "reflow";
  const pic = reflow ? "掃描檔或純圖片頁" : "純圖片頁";
  // 保留原頁 writes zhuyin into table cells: a table counted there had a cell too full for its text
  const tableNote = body.mode === "keep" ? "有些表格格子的字太多放不下，維持原樣沒有加注音" : "表格內的文字不會加注音";
  if (tables && pictures && body.mode !== "keep") notes.push(`表格和${pic}都不會加注音，其餘頁面已加好`);
  else if (tables && pictures) { notes.push(`${pic}不會加注音，其餘頁面已加好`); notes.push(tableNote); }
  else if (pictures) notes.push(`${pic}不會加注音，其餘頁面已加好`);
  else if (tables) notes.push(tableNote);
  if (reflow && pictures) notes.push("掃描頁要加注音，請改用「原頁大字」、「字旁注音」或「純文字」");
  if ((body.notes.scanned_pages || []).length) notes.push("掃描頁的字是電腦辨識出來的，可能有錯字，請家長或老師確認");
  if ((body.notes.ocr_over_budget || []).length) notes.push("這個月的掃描檔辨識額度用完了，有些掃描頁沒有加注音");
  if ((body.notes.ocr_failed || []).length) notes.push("有些掃描頁辨識失敗，沒有加注音，請稍後再試一次");
  if (body.notes.regions_kept_as_image) notes.push("少數看不懂的區域（例如封面的弧形文字）保留原樣");
  if (body.notes.blank_pages_skipped.length) notes.push("空白頁已略過");
  const box = $("result-note");                           // one note per line, each broken only between clauses
  box.textContent = "";
  notes.flatMap((t) => t.split("\n")).forEach((t) => { const line = document.createElement("span"); line.className = "note-line"; setText(line, t); box.appendChild(line); });
  $("result-note").hidden = notes.length === 0;
  $("download").href = body.download_url;
  resultSig = pendingSig;
  $("download").hidden = false;
  $("result-stale").hidden = true;
  track("convert_success", { pages: pageBucket(body.source_pages.length), seconds: Math.round((performance.now() - convertStarted) / 1000), returning: isReturning() });
  rememberConverted();
  show("result", true);
  $("result").scrollIntoView({ behavior: "smooth", block: "nearest" });
}

/* ---------- Big files: slice the selected pages in the browser, then upload ---------- */
function loadPdfLib() {
  if (window.PDFLib) return Promise.resolve();
  return new Promise((resolve, reject) => {
    const s = document.createElement("script");
    s.src = "/static/vendor/pdf-lib.min.js";
    s.onload = resolve;
    s.onerror = () => reject({ message: "載入切頁工具失敗，請重新整理頁面再試一次" });
    document.head.appendChild(s);
  });
}

/* pdf-lib cannot read an encrypted PDF. Most such files open without a password: the publisher only forbade editing or copying.
   Say which it is, from the permission flags (/P) of the encryption dictionary: bit 4 = may modify, bit 5 = may copy. */
const PASSWORD_MSG = "這份 PDF 有密碼保護，請先解除密碼再上傳";
const RESTRICTED_MSG = "這份 PDF 的出版者設定了禁止修改或複製，所以沒辦法加注音";
async function encryptedMessage(bytes) {
  try {
    const d = await window.PDFLib.PDFDocument.load(bytes, { ignoreEncryption: true, updateMetadata: false });
    const enc = d.context.lookup(d.context.trailerInfo.Encrypt);
    const p = enc && enc.get(window.PDFLib.PDFName.of("P"));
    const perm = p && typeof p.asNumber === "function" ? p.asNumber() : -1;
    if (!(perm & 8) || !(perm & 16)) return RESTRICTED_MSG;
  } catch (e) { /* can't tell */ }
  return PASSWORD_MSG;
}

async function slicePages(file, spec) {
  await loadPdfLib();
  const { PDFDocument } = window.PDFLib;
  let src;
  try {
    src = await PDFDocument.load(new Uint8Array(await file.arrayBuffer()));
  } catch (e) {
    if (/encrypt/i.test(String(e && e.message))) throw { message: await encryptedMessage(new Uint8Array(await file.arrayBuffer())) };
    throw { message: "這個檔案在瀏覽器裡打不開，沒辦法先切出頁面，可能不是 PDF 或已經損壞" };
  }
  const total = src.getPageCount();
  const r = checkPagesFormat(spec);
  if (!r.ok) throw { message: r.msg };
  const bad = r.list.find((p) => p > total);
  if (bad) throw { message: `頁碼超出範圍：這份 PDF 只有 ${total} 頁，但你選了第 ${bad} 頁` };
  const out = await PDFDocument.create();
  (await out.copyPages(src, r.list.map((p) => p - 1))).forEach((p) => out.addPage(p));
  const bytes = await out.save();
  return { blob: new Blob([bytes], { type: "application/pdf" }), pages: r.list };
}

/* ---------- Layout numbers (font size, line height, character gap) and the one-page preview ---------- */
const OPTS = [
  { id: "o-font", q: "font_pt", name: "字體大小", min: 10, max: 40, def: 18 },
  { id: "o-line", q: "line_height", name: "行距", min: 1.3, max: 4, def: 1.95 },
  { id: "o-gap", q: "char_gap", name: "字間", min: 0, max: 20, def: 0 },
];
/* Returns {ok, msg, query, custom}: query is "font_pt=..&line_height=..&char_gap=.." (empty when everything is at the default) */
function readOptions() {
  const parts = [];
  let custom = false;
  for (const o of OPTS) {
    const el = $(o.id), raw = el.value.trim(), v = Number(raw);
    const bad = raw === "" || !Number.isFinite(v) || v < o.min || v > o.max;
    el.classList.toggle("bad", bad);
    if (bad) return { ok: false, msg: `${o.name}要在 ${o.min} 到 ${o.max} 之間` };
    if (v !== o.def) custom = true;
    parts.push(`${o.q}=${v}`);
  }
  const mode = document.querySelector('input[name="mode"]:checked').value;
  if (mode !== DEFAULT_MODE) custom = true;
  if (mode === "keep" && !$("backing").checked) { custom = true; parts.push("backing=0"); }   // the white backing only exists in the keep-page layout
  // the layout is always sent (the server's own default is 保留原頁; the page's is 字旁注音)
  const modePart = `mode=${mode}`;
  return { ok: true, custom, mode, query: custom ? parts.concat([modePart]).join("&") : modePart };
}
function showOptMsg(text) { const m = $("opt-msg"); if (text) setText(m, text); m.hidden = !text; }

// sub / subTotal: which of the output pages of the source page is on show (one source page can need several output pages)
const pv = { doc: null, file: null, total: 0, page: 1, sub: 1, subTotal: 1, timer: null, ctl: null, seq: 0, cache: new Map(), nOf: new Map(), ids: new Map(), prectl: null, preKey: "", net: null };
const PV_CACHE_MAX = 60;
// why a scanned page is shown as it is (the server says it in the X-Scan header)
const SCAN_NOTES = {
  scan_needs_keep: "掃描頁要用「原頁大字」、「字旁注音」或「純文字」才會加注音",
  ocr_quota: "這個月的掃描檔辨識額度用完了，這一頁會照原樣放進成品",
  ocr_failed: "這一頁的文字辨識失敗了，請稍後再試",
  scan_no_plain_text: "這一頁的字都在圖片上或已經有注音，會照原樣放進成品",
  scanned_pdf: "這一頁是純圖片，會照原樣放進成品，不加注音",
  inline_too_tight: "這一頁的字排得太密，字旁放不下注音，可以改用「原頁大字」",
  no_chinese: "這一頁沒有中文字，不需要加注音",
};
const PV_PREFETCH_DELAY = 1200;      // ms the numbers must stay put before the next page is fetched ahead
const PV_WAIT_SLOW = 3000;           // ms after which the spinner says that a scanned page takes a while
/* The spinner over the preview while one is being made; after a few seconds it says why it takes a while (a scanned page
   is read first) */
let pvWaitTimer = null;
function pvWait(on) {
  clearTimeout(pvWaitTimer);
  $("pv-wait").hidden = !on;
  if (!on) return;
  setText($("pv-wait-text"), "產生預覽中⋯");
  pvWaitTimer = setTimeout(() => setText($("pv-wait-text"), "還在處理中⋯掃描檔或照片要先辨識文字，大約要 5 到 10 秒"), PV_WAIT_SLOW);
}
function pvNote(text, bad) {
  const n = $("pv-note");
  n.textContent = "";
  String(text || "").split("\n").forEach((line) => {          // one sentence a line
    const d = document.createElement("span");
    d.className = "note-line";
    setText(d, line);
    n.appendChild(d);
  });
  n.classList.toggle("bad", !!bad);
  n.hidden = !text;
}
/* The pages the user chose to convert (original page numbers, within the file), or null when the whole file is converted */
function pvSelected() {
  if (!$("partial").checked) return null;
  const r = checkPagesFormat($("pages").value);
  if (!r.ok) return null;
  if (pv.total && r.list.some((p) => p > pv.total)) return null;      // a page past the end makes the selection invalid: preview the whole file
  return r.list.length ? r.list : null;
}
function pvCurrent() { return Math.floor(Number($("pv-page").value)) || pv.page; }
function pvNav() {
  const sel = pvSelected(), cur = pvCurrent();
  $("pv-prev").disabled = pv.sub <= 1 && (sel ? !sel.some((p) => p < cur) : cur <= 1);
  $("pv-next").disabled = pv.sub >= pv.subTotal && (sel ? !sel.some((p) => p > cur) : (!pv.total || cur >= pv.total));
  setText($("pv-total"), !pv.total ? "" : sel ? `選了 ${sel.length} 頁` : `原檔共 ${pv.total} 頁`);
  $("pv-page").max = pv.total || "";
}
/* The chosen pages changed: if the page on show is no longer among them, jump to the first chosen page */
function pvOnSelection() {
  if (!pv.total) return;
  const sel = pvSelected();
  if (sel && !sel.includes(pvCurrent())) {
    $("pv-page").value = sel[0];
    pv.sub = 1;
    pvSchedule(300);
  }
  pvNav();
}
function pvForget() {          // drop the remembered pictures (another file, or the oldest ones when there are many)
  if (pv.prectl) pv.prectl.abort();
  pv.cache.forEach((pr) => pr.then((e) => e.url && URL.revokeObjectURL(e.url), () => {}));
  pv.cache.clear();
  pv.nOf.clear();
  pv.ids.clear();
}
function pvReset() {           // a new file was chosen
  pvForget();
  pv.doc = null; pv.file = null; pv.total = 0; pv.page = 1; pv.sub = 1; pv.subTotal = 1; pv.shown = false;
  $("pv-page").value = 1;
  $("pv-img").hidden = true;
  pvNote(chosen ? "" : "選好 PDF 後，這裡會顯示轉換後的樣子");
  $("pv-pane").classList.toggle("idle", !chosen);       // no file yet: no page arrows, backing switch or layout settings to play with
  $("set-pane").classList.toggle("idle", !chosen);
  pvNav();
  if (chosen) pvLoad().then(() => {             // read the page count right away: page numbers past the end are caught before converting,
    if (pv.total > MAX_PAGES) offerRanges(pv.total, MAX_PAGES);   // and a long file gets its ranges at once (a big one too)
    refresh();
  }, () => {});
  if (chosen) pvSchedule(0);                       // the preview is always on show: what the result will look like, right away
}
function pvSchedule(ms) { clearTimeout(pv.timer); pv.timer = setTimeout(pvRender, ms); resultSync(); }

/* The result belongs to the settings it was made with: once the layout, the numbers, the backing or the pages change, the
   download gives way to a note asking for a new conversion (a parent would otherwise print the old file) */
var resultSig = null, pendingSig = null;   // (var: refresh() may run before this line on load)
function settingsSig() {
  const o = readOptions();
  return [o.ok ? o.query : "?", $("partial").checked ? $("pages").value.trim() : "all"].join("|");
}
function resultSync() {
  if ($("result").hidden || resultSig === null) return;
  const stale = settingsSig() !== resultSig;
  $("download").hidden = stale;
  $("result-stale").hidden = !stale;
}

async function pvLoad() {      // load the chosen PDF once in the browser (pdf-lib), to count its pages and cut single pages out of it
  if (pv.doc && pv.file === chosen) return pv.doc;
  if (pv.loading && pv.loadingFor === chosen) return pv.loading;          // already being read (the page count and the preview share one load)
  const f = chosen;
  pv.loadingFor = f;
  pv.loading = (async () => {
    await loadPdfLib();
    let doc;
    try {
      doc = await window.PDFLib.PDFDocument.load(new Uint8Array(await f.arrayBuffer()));
    } catch (e) {
      throw { message: /encrypt/i.test(String(e && e.message)) ? await encryptedMessage(new Uint8Array(await f.arrayBuffer())) : "這個檔案在瀏覽器裡打不開，沒辦法預覽" };
    }
    let count = 0;
    try { count = doc.getPageCount(); } catch (e) { count = 0; }      // a damaged file can load as an empty shell
    if (!count) throw { message: "這個檔案打不開，可能不是 PDF 或已經損壞" };
    if (chosen !== f) throw { message: "" };                         // another file was chosen meanwhile
    pv.doc = doc; pv.file = f; pv.total = count;
    pvNav();
    return doc;
  })();
  try { return await pv.loading; } finally { if (pv.loadingFor === f) pv.loading = null; }
}

/* One preview picture: cut the source page out in the browser, send it, get the JPEG back. Pictures are remembered by page, output
   page and settings, so going back to a page is instant, and the next page is fetched quietly while the user looks at this one
   (picture books have big pages: each one can take seconds to upload). */
function pvKey(page, sub, query) { return `${page}|${sub}|${query}`; }
function pvFetch(doc, page, sub, query, signal) {
  const key = pvKey(page, sub, query);
  if (pv.cache.has(key)) return pv.cache.get(key);
  const pr = (async () => {
    const url = `/api/preview?pages=1&out=${sub}` + (query ? "&" + query : "");
    let resp = null;
    const id = pv.ids.get(page);
    if (id) {             // the server keeps a page it has seen for a few minutes: new numbers need no new upload
      resp = await fetch(url + "&page=" + id, { method: "POST", headers: { "Content-Type": "application/pdf" }, signal });
      if (resp.status === 409) { pv.ids.delete(page); resp = null; }       // that server no longer has it: send it again
    }
    if (!resp) {
      const one = await window.PDFLib.PDFDocument.create();
      (await one.copyPages(doc, [page - 1])).forEach((p) => one.addPage(p));
      const body = new Blob([await one.save()], { type: "application/pdf" });
      resp = await fetch(url, { method: "POST", headers: { "Content-Type": "application/pdf" }, body, signal });
    }
    if (resp.headers.get("X-Page-Id")) pv.ids.set(page, resp.headers.get("X-Page-Id"));
    if (!resp.ok) {
      let msg = "預覽失敗了，請稍後再試";
      try { msg = (await resp.json()).error.message || msg; } catch (e) { /* not JSON */ }
      if (resp.status === 429 || resp.status >= 500) throw { message: msg };      // busy or too many: not remembered, try again later
      return { error: msg };
    }
    const n = Number(resp.headers.get("X-Output-Pages")) || 1;
    const got = Number(resp.headers.get("X-Output-Page")) || 1;          // the server clamps a request past the last page
    const entry = { url: URL.createObjectURL(await resp.blob()), n, sub: got, imageOnly: !!resp.headers.get("X-Image-Only"),
                    scanned: !!resp.headers.get("X-Scanned"), scan: resp.headers.get("X-Scan") || "" };
    pv.nOf.set(`${page}|${query}`, n);                                   // how many output pages this page makes, at these settings
    if (got !== sub && !pv.cache.has(pvKey(page, got, query))) pv.cache.set(pvKey(page, got, query), Promise.resolve(entry));
    return entry;
  })();
  pr.catch(() => { if (pv.cache.get(key) === pr) pv.cache.delete(key); });   // a failed or cancelled fetch is not remembered
  pv.cache.set(key, pr);
  pv.net = pr;                                     // the request now on its way: the server works on one at a time and can't be stopped
  pr.then(() => {}, () => {}).then(() => { if (pv.net === pr) pv.net = null; });
  while (pv.cache.size > PV_CACHE_MAX) {                                     // the oldest pictures go first
    const [k, old] = pv.cache.entries().next().value;
    pv.cache.delete(k);
    old.then((e) => { if (e.url && e.url !== $("pv-img").src) URL.revokeObjectURL(e.url); }, () => {});
  }
  return pr;
}
function pvNextKey(page, sub, n) {   // what "next" will show: the next output page of this page, or the next (chosen) source page
  if (sub < n) return [page, sub + 1];
  const sel = pvSelected();
  const next = sel ? sel.find((p) => p > page) : page + 1;
  return next && next <= pv.total ? [next, 1] : null;
}

async function pvRender() {
  if (!chosen) return;
  const o = readOptions();
  showOptMsg(o.ok ? "" : o.msg);
  if (!o.ok) return;
  const my = ++pv.seq;
  const ctl = (pv.ctl = new AbortController());
  pvNote("");
  pvWait(true);
  try {
    const doc = await pvLoad();
    if (my !== pv.seq) return;
    const want = Math.floor(Number($("pv-page").value));
    if (!(want >= 1)) { pvNote("頁碼要從 1 開始", true); return; }
    if (want > pv.total) { pvNote(`這份 PDF 只有 ${pv.total} 頁`, true); return; }
    pv.page = want; pvNav();
    const known = pv.nOf.get(`${want}|${o.query}`);                     // "previous" asks for the last output page: name it when known
    if (known && pv.sub > known) pv.sub = known;
    const key = pvKey(want, pv.sub, o.query);
    // One request at a time: the server finishes whatever it was sent even when the page no longer wants it, so while one is on
    // its way, wait for it, then send only the latest numbers (changing three numbers quickly costs two renders, not three)
    while (pv.net && !pv.cache.has(key)) {
      await pv.net.catch(() => {});
      if (my !== pv.seq) return;
    }
    const e = await pvFetch(doc, want, pv.sub, o.query, ctl.signal);
    if (my !== pv.seq) return;
    if (e.error) {
      $("pv-img").hidden = true;
      pv.sub = 1; pv.subTotal = 1; pvNav();
      pvNote(e.error, true);
      return;
    }
    pv.subTotal = e.n;
    pv.sub = e.sub;
    pvNav();
    $("pv-img").src = e.url; $("pv-img").hidden = false;
    pv.shown = true;
    const sel = pvSelected();
    $("pv-pane").classList.toggle("scan", e.scanned || !!e.scan);   // a scan can't use 圖上文下: the hint recommending it goes
    pvNote(sel && !sel.includes(want) ? `第 ${want} 頁沒有選，不會轉換`
      : e.scan ? (SCAN_NOTES[e.scan] || SCAN_NOTES.scanned_pdf)
      : e.imageOnly ? "這一頁是純圖片，會照原樣放進成品，不加注音"
      : e.scanned && e.n > 1 ? `掃描檔的字是電腦辨識的，可能有錯字\n這一頁轉換後變成 ${e.n} 頁，這是其中第 ${pv.sub} 頁`
      : e.scanned ? "掃描檔的字是電腦辨識的，可能有錯字"
      : e.n > 1 ? `這一頁轉換後變成 ${e.n} 頁，這是其中第 ${pv.sub} 頁` : "");
    // fetch what "next" will show while the user looks at this page, once the numbers have stayed put for a moment
    // (a fetch started while the user is still changing them would only make the next picture wait)
    const nx = pvNextKey(want, pv.sub, e.n);
    if (nx) setTimeout(() => {
      if (my !== pv.seq || pv.net || pv.cache.has(pvKey(nx[0], nx[1], o.query))) return;
      pv.prectl = new AbortController();
      pv.preKey = pvKey(nx[0], nx[1], o.query);
      pvFetch(doc, nx[0], nx[1], o.query, pv.prectl.signal).catch(() => {});
    }, PV_PREFETCH_DELAY);
  } catch (err) {
    if (err && err.name === "AbortError") return;
    $("pv-img").hidden = true;
    pvNote((err && err.message) || "預覽失敗了，請稍後再試", true);
  } finally {
    if (my === pv.seq) pvWait(false);         // (a newer preview that took over keeps its own spinner)
  }
}
OPTS.forEach((o) => $(o.id).addEventListener("input", () => pvSchedule(450)));
function syncMode() {
  const mode = document.querySelector('input[name="mode"]:checked').value;
  $("backing-row").hidden = mode !== "keep";
  // 字旁注音 (prototype): the characters keep their size and place from the original, so the numbers don't apply: the
  // note takes their place (the right page keeps its height)
  $("inline-msg").hidden = mode !== "inline";
  document.querySelector(".opt-grid").hidden = mode === "inline";
}
document.querySelectorAll('input[name="mode"]').forEach((r) => r.addEventListener("change", () => { syncMode(); pvSchedule(0); }));
$("backing").addEventListener("change", () => pvSchedule(0));
syncMode();
$("pv-page").addEventListener("input", () => { pv.sub = 1; pvSchedule(450); });
// The arrows step through the chosen pages only (all pages when the whole file is converted)
// The arrows first step through the output pages of the source page on show, then to the previous / next (chosen) source page
$("pv-prev").addEventListener("click", () => {
  if (pv.sub > 1) { pv.sub -= 1; pvNav(); pvSchedule(0); return; }
  const sel = pvSelected(), cur = pvCurrent();
  $("pv-page").value = sel ? (sel.filter((p) => p < cur).pop() || cur) : Math.max(1, cur - 1);
  pv.sub = 9999; pv.subTotal = 9999;                       // the last output page of that source page (the server clamps)
  pvNav(); pvSchedule(0);
});
$("pv-next").addEventListener("click", () => {
  if (pv.sub < pv.subTotal) { pv.sub += 1; pvNav(); pvSchedule(0); return; }
  const sel = pvSelected(), cur = pvCurrent();
  $("pv-page").value = sel ? (sel.find((p) => p > cur) || cur) : Math.min(pv.total || 9999, cur + 1);
  pv.sub = 1; pv.subTotal = 1;
  pvNav(); pvSchedule(0);
});
function resetLayout(withMode) {      // the numbers and the white backing; a new file also puts the layout back to 字旁注音
  OPTS.forEach((o) => { $(o.id).value = o.def; $(o.id).classList.remove("bad"); });
  $("backing").checked = true;
  showOptMsg("");
  if (withMode) { document.querySelector(`input[name="mode"][value="${DEFAULT_MODE}"]`).checked = true; syncMode(); }
}
$("opt-reset").addEventListener("click", () => { resetLayout(false); pvSchedule(0); });

async function convert() {
  if (!chosen) return;
  resetMessages();
  const lay = readOptions();
  if (!lay.ok) { showOptMsg(lay.msg); return; }
  pendingSig = settingsSig();
  let body = chosen, pagesParam = $("partial").checked ? $("pages").value.trim() : "", pageMap = null;
  convertStarted = performance.now();
  const sel = $("partial").checked ? checkPagesFormat(pagesParam) : null;
  track("upload_start", { pages: sel && sel.ok ? pageBucket(sel.count) : "all", big_file: chosen.size > MAX_MB * 1048576, custom_layout: lay.custom, mode: lay.mode, previewed: !!pv.shown, returning: isReturning() });
  if (chosen.size > MAX_MB * 1048576) {
    if (!$("partial").checked) {
      showError({ message: `檔案超過 ${MAX_MB} MB，請勾選「只轉換部分頁面」或先壓縮 PDF` });
      return;
    }
    $("go").dataset.busy = "1";
    refresh();
    $("status-text").textContent = "正在你的電腦上切出選的頁面⋯";
    $("bar").classList.add("indeterminate");
    show("status", true);
    try {
      const r = await slicePages(chosen, pagesParam);
      body = r.blob; pageMap = r.pages; pagesParam = "";
    } catch (err) {
      $("go").dataset.busy = "0";
      showError(err);
      return;
    }
    if (body.size > MAX_MB * 1048576) {
      $("go").dataset.busy = "0";
      showError({ message: `你選的頁面本身就超過 ${MAX_MB} MB（${(body.size / 1048576).toFixed(1)} MB），請少選幾頁，或先壓縮 PDF` });
      return;
    }
  }
  upload(body, pagesParam, pageMap, lay.query);
}

function upload(file, pagesParam, pageMap, layoutQuery) {
  $("go").dataset.busy = "1";
  refresh();
  const bar = $("bar"), text = $("status-text");
  bar.classList.remove("indeterminate"); bar.value = 0;
  text.textContent = "上傳中⋯";
  show("status", true);

  const xhr = new XMLHttpRequest();
  const qs = [pagesParam ? "pages=" + encodeURIComponent(pagesParam) : "", layoutQuery || "", "progress=1"].filter(Boolean).join("&");
  xhr.open("POST", "/api/convert" + (qs ? "?" + qs : ""));
  xhr.setRequestHeader("Content-Type", "application/pdf");
  xhr.upload.onprogress = (e) => { if (e.lengthComputable) { bar.value = Math.round(e.loaded / e.total * 100); text.textContent = `上傳中 ${bar.value}%`; } };
  xhr.upload.onload = () => { bar.classList.add("indeterminate"); setText(text, "轉換中，請不要關閉頁面⋯"); };
  // Once the file has passed the checks the server streams JSON lines: progress page by page, then the answer itself.
  // Finding the text ("read") is about a third of the work in 保留原頁 and about two thirds in the other layouts (they cut out
  // the pictures while reading), writing the pages with zhuyin ("write") the rest (measured 2026-12-25).
  const readShare = /(^|&)mode=keep(&|$)/.test(layoutQuery || "") || !/(^|&)mode=/.test(layoutQuery || "") ? 35 : 70;
  const streamed = () => (xhr.getResponseHeader("Content-Type") || "").includes("ndjson");
  let seen = 0, final = null, base = 0;          // base: the share of the bar the recognition of scanned pages took
  const eat = () => {
    const t = xhr.responseText;
    let nl;
    while ((nl = t.indexOf("\n", seen)) >= 0) {
      const line = t.slice(seen, nl);
      seen = nl + 1;
      let m = null;
      try { m = JSON.parse(line); } catch (e) { continue; }
      if (m.progress) {
        const { stage, done, total } = m.progress;
        if (!total) continue;
        const at = Math.min(done + 1, total);
        bar.classList.remove("indeterminate");
        // reading the text of scanned pages (a second or so a page) comes first and takes the first 40% of the bar
        const rest = (v) => base + (100 - base) * v / 100;
        if (stage === "ocr") { base = 40; bar.value = Math.round(40 * done / total); setText(text, `正在辨識掃描頁的文字：第 ${at} / ${total} 頁`); }
        else if (stage === "write") { bar.value = Math.round(rest(readShare + (100 - readShare) * done / total)); setText(text, `正在加注音：第 ${at} / ${total} 頁`); }
        else { bar.value = Math.round(rest(readShare * (stage === "read" ? done : 0) / total)); setText(text, `正在讀取頁面：第 ${at} / ${total} 頁`); }
      } else if ("status" in m) final = m;
    }
  };
  xhr.onprogress = () => { if (streamed()) eat(); };
  xhr.onerror = () => showError({ message: "網路連線中斷了，請檢查網路後再試一次" });
  xhr.onload = () => {
    $("go").dataset.busy = "0";
    let resp = null, status = xhr.status;
    if (streamed()) {
      eat();
      if (final) { resp = final.body; status = final.status; } else status = 0;    // the stream broke off before the answer
    } else {
      try { resp = JSON.parse(xhr.responseText); } catch (e) { /* not JSON */ }
    }
    if (resp && (resp.request_id || (resp.error && resp.error.request_id))) lastRequestId = resp.request_id || resp.error.request_id;
    if (status === 200 && resp && !resp.error) {
      if (pageMap) {   // the server saw the sliced small file (pages 1..k); map back to the original page numbers
        const orig = (p) => pageMap[p - 1];
        resp.source_pages = resp.source_pages.map(orig);
        resp.notes.blank_pages_skipped = resp.notes.blank_pages_skipped.map(orig);
        for (const k of ["image_only_pages", "scanned_pages", "ocr_over_budget", "ocr_failed"]) resp.notes[k] = (resp.notes[k] || []).map(orig);
      }
      resp.mode = ((layoutQuery || "").match(/(?:^|&)mode=(\w+)/) || [])[1] || DEFAULT_MODE;
      showResult(resp); refresh();
    } else showError((resp && resp.error) || { message: "發生了預期之外的錯誤，請稍後再試" });
  };
  xhr.send(file);
}

$("file").addEventListener("change", (e) => setFile(e.target.files[0]));
$("go").addEventListener("click", convert);
$("download").addEventListener("click", (ev) => {
  if (resultExpires && Date.now() > resultExpires - 30000) {      // deleted within the hour (or about to be)
    ev.preventDefault();
    show("result", false);
    resultSig = null;                     // (so refreshing the page's state doesn't bring the old result back)
    showError({ code: "expired", message: "這份成品已經過了保存時間，為了保護隱私已經刪除了，請再按一次「轉換成注音版」" });
    return;
  }
  track("download");
});
$("partial").addEventListener("change", () => { refresh(); if ($("partial").checked) $("pages").focus(); });
$("pages").addEventListener("input", refresh);
const drop = $("drop");
drop.addEventListener("dragover", (e) => { e.preventDefault(); drop.classList.add("over"); });
drop.addEventListener("dragleave", () => drop.classList.remove("over"));
drop.addEventListener("drop", (e) => {
  e.preventDefault(); drop.classList.remove("over");
  if (e.dataTransfer.files[0]) setFile(e.dataTransfer.files[0]);
});
// Clicking the upload box: the <label> already opens the file picker, so don't call click() yourself (that synthetic click
// bubbles back to the label and is cancelled by preventDefault, so the file picker would never open)
drop.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); $("file").click(); } });   // keyboard use: the click event is not cancelled

/* ---------- Feedback: bottom-right panel ---------- */
let lastErrorCode = "";   // error code of the latest failed conversion (attached only if the user ticks the box)
let lastRequestId = "";   // request ID of the latest conversion (success or failure), so we can find that conversion in the logs
const fb = { panel: $("fb-panel"), form: $("fb-form"), msg: $("fb-message"), err: $("fb-error"), send: $("fb-send"), btn: $("fb-open") };
const fbKind = () => document.querySelector('input[name="fb-kind"]:checked').value;

function fbSyncKind() {
  const z = fbKind() === "zhuyin";
  $("fb-zhuyin").hidden = !z;
  fb.msg.rows = z ? 2 : 4;
  fb.msg.placeholder = z ? "補充說明（選填，例如你覺得該怎麼念）" : "想說的話";
}
function fbOpen() {
  $("fb-done").hidden = true; fb.form.hidden = false; fb.err.hidden = true;
  fb.panel.hidden = false; fb.btn.setAttribute("aria-expanded", "true");
  fbSyncKind();
  (fbKind() === "zhuyin" ? $("fb-word") : fb.msg).focus();
}
function fbClose() { if (fb.panel.hidden) return; fb.panel.hidden = true; fb.btn.setAttribute("aria-expanded", "false"); fb.btn.focus(); }
function fbToggle() { fb.panel.hidden ? fbOpen() : fbClose(); }
function fbError(text) { setText(fb.err, text); fb.err.hidden = false; }

async function fbSubmit(e) {
  e.preventDefault();
  fb.err.hidden = true;
  const kind = fbKind(), message = fb.msg.value.trim(), word = $("fb-word").value.trim();
  if (kind === "zhuyin" && !word) { fbError("請貼上那一句，並用「」框出有問題的字"); $("fb-word").focus(); return; }
  if (kind !== "zhuyin" && message.length < 5) { fbError("請至少寫 5 個字，讓我們知道發生了什麼事"); fb.msg.focus(); return; }
  const body = { kind, message, contact: $("fb-contact").value.trim(), website: $("fb-website").value };
  if (kind === "zhuyin") { body.word = word; }
  if ($("fb-ctx").checked) { body.error_code = lastErrorCode; body.request_id = lastRequestId; body.ua = navigator.userAgent; }
  fb.send.disabled = true;
  try {
    const r = await fetch("/api/feedback", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    const resp = await r.json().catch(() => ({}));
    if (r.ok) {
      fb.form.hidden = true; $("fb-done").hidden = false;
      fb.msg.value = ""; $("fb-contact").value = ""; $("fb-word").value = "";
      setTimeout(fbClose, 1600);                       // after sending, the thank-you screen stays briefly and then closes itself
    } else {
      fbError((resp.error && resp.error.message) || "送出失敗，請稍後再試");
    }
  } catch (err) {
    fbError("網路連線中斷了，請檢查網路後再試一次");
  } finally {
    fb.send.disabled = false;
  }
}

fb.btn.addEventListener("click", fbToggle);
$("fb-close").addEventListener("click", fbClose);
fb.form.addEventListener("submit", fbSubmit);
document.querySelectorAll('input[name="fb-kind"]').forEach((r) => r.addEventListener("change", fbSyncKind));
document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !fb.panel.hidden) fbClose(); });

/* The preview enlarged: a click on it (or Enter) opens it over the page; a click anywhere, × or Esc closes it */
function zoomOpen() {
  const img = $("pv-img");
  if (img.hidden || !img.src) return;
  $("zoom-img").src = img.src;
  $("zoom").hidden = false;
  document.body.classList.add("zoomed");
  $("zoom").scrollTop = 0;
  $("zoom-close").focus();
}
function zoomClose() {
  if ($("zoom").hidden) return;
  $("zoom").hidden = true;
  document.body.classList.remove("zoomed");
  $("pv-img").focus();
}
$("pv-img").addEventListener("click", zoomOpen);
$("pv-img").addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); zoomOpen(); } });
$("zoom").addEventListener("click", zoomClose);
document.addEventListener("keydown", (e) => { if (e.key === "Escape") zoomClose(); });

refresh();
