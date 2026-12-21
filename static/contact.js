"use strict";
const $ = (id) => document.getElementById(id);
const kindOf = () => document.querySelector('input[name="kind"]:checked').value;

function syncKind() {
  const copyright = kindOf() === "copyright";
  $("link-box").hidden = !copyright;
  $("c-contact-label").textContent = copyright ? "你的電子郵件（必填，我們要回覆你時使用）" : "你的電子郵件（我們要回覆你時使用）";
  $("c-contact-hint").textContent = copyright ? "權利人通知需要留下電子郵件。" : "選填，但沒有留的話，我們就沒辦法回覆你。";
}
document.querySelectorAll('input[name="kind"]').forEach((r) => r.addEventListener("change", syncKind));

function showError(msg) { $("c-error").textContent = msg; $("c-error").hidden = false; }

$("contact-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  $("c-error").hidden = true;
  const kind = kindOf(), message = $("c-message").value.trim(), contact = $("c-contact").value.trim();
  if (message.length < 10) return showError("請至少寫 10 個字，讓我們知道你想說什麼。");
  if (kind === "copyright" && !/^[^@\s]+@[^@\s]+\.[^@\s]{2,}$/.test(contact)) return showError("權利人通知需要留下正確的電子郵件，我們才能回覆你。");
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
    showError((body && body.error && body.error.message) || "送出失敗了，請稍後再試。");
  } catch (err) {
    showError("網路連線中斷了，請檢查網路後再試一次。");
  }
  $("c-send").disabled = false;
});
syncKind();
