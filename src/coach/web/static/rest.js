// v4 A2 休息頁：只顯示伺服器送來的倒數。換到下一步時由伺服器通知，這裡換頁。
"use strict";
(() => {
  const box = document.getElementById("rest");
  new EventSource("/events").onmessage = (m) => {
    const e = JSON.parse(m.data);
    if (e.type !== "plan") return;
    if (e.phase === "set") location.replace("/live");
    else if (e.phase !== box.dataset.phase || String(e.step) !== box.dataset.step) location.reload();
    else if (e.phase === "rest") document.getElementById("rest-left").textContent = e.rest_left_s;
  };
})();
