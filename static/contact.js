"use strict";
const $ = (id) => document.getElementById(id);
const kindOf = () => document.querySelector('input[name="kind"]:checked').value;

function syncKind() {
  const copyright = kindOf() === "copyright";
  $("link-box").hidden = !copyright;
  $("c-contact-label").textContent = copyright ? "你的電子郵件（必填）" : "你的電子郵件（選填）";
  setText($("c-contact-hint"), copyright ? "我們只會用它回覆你，權利人通知一定要留" : "我們只會用它回覆你，沒留就無法回覆");
}
document.querySelectorAll('input[name="kind"]').forEach((r) => r.addEventListener("change", syncKind));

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
function showError(msg) { setText($("c-error"), msg); $("c-error").hidden = false; }

$("contact-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  $("c-error").hidden = true;
  const kind = kindOf(), message = $("c-message").value.trim(), contact = $("c-contact").value.trim();
  if (message.length < 10) return showError("請至少寫 10 個字，讓我們知道你想說什麼");
  if (kind === "copyright" && !/^[^@\s]+@[^@\s]+\.[^@\s]{2,}$/.test(contact)) return showError("權利人通知需要留下正確的電子郵件，我們才能回覆你");
  $("c-send").disabled = true;
  try {
    const resp = await fetch("/api/feedback", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ kind, message, contact, link: $("c-link").value.trim(), website: $("c-website").value }),
    });
    const body = await resp.json().catch(() => null);
    if (resp.ok) {
      $("c-ok").hidden = false;
      $("contact-form").querySelectorAll("textarea, input[type=text], input[type=email], button").forEach((el) => { el.disabled = true; });
      return;
    }
    showError((body && body.error && body.error.message) || "送出失敗了，請稍後再試");
  } catch (err) {
    showError("網路連線中斷了，請檢查網路後再試一次");
  }
  $("c-send").disabled = false;
});
syncKind();
