// C1 解說卡：筆電頁與手機頁共用。要不要顯示、顯示哪一個原因都由引擎決定（tick 事件的 card），這裡只畫。
"use strict";
window.showExplainCard = (card) => {
  const el = document.getElementById("explain-card");
  if (!el) return;
  const key = card ? JSON.stringify([card.index, card.big, card.text]) : "";
  if (el.dataset.key === key) return;                       // 每秒 5 次 tick，內容沒變就不要重畫（報讀軟體會重念）
  el.dataset.key = key;
  el.hidden = !card;
  if (!card) return;
  const part = (name) => el.querySelector(".explain-" + name);
  el.className = "explain " + (card.valid ? "good" : card.number ? "number" : "words");
  part("big").textContent = card.big || "";
  part("title").textContent = card.title || "";
  part("text").textContent = card.text || "";
  part("bar").hidden = typeof card.progress !== "number";
  if (typeof card.progress === "number") part("bar").firstElementChild.style.width = `${Math.round(100 * card.progress)}%`;
};
