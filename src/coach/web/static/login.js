// Google 登入按鈕（v4 AU1）。Google 的程式只在登入頁載入；載入失敗就用訪客。
"use strict";
(() => {
  const form = document.getElementById("login"), gsi = () => document.getElementById("gsi");
  const offline = () => { document.getElementById("offline").hidden = false; };
  // LINE、Instagram 等 App 裡的瀏覽器，Google 不讓登入
  if (/\bLine\/|Instagram|FBAN|FBAV|MicroMessenger|; wv\)/.test(navigator.userAgent)) document.getElementById("inapp").hidden = false;
  function ready() {
    if (!window.google?.accounts?.id) { offline(); return; }
    google.accounts.id.initialize({ client_id: form.dataset.client, nonce: form.elements.csrf.value, ux_mode: "popup", auto_select: false,
      callback: (r) => { form.elements.credential.value = r.credential; form.submit(); } });
    const agree = document.getElementById("agree"), box = document.getElementById("google");
    if (agree) {                                             // 雲端：同意之後才出現登入按鈕
      const show = () => { box.hidden = !agree.checked; form.elements.agree.value = agree.checked ? "true" : ""; };
      agree.addEventListener("change", show);
      show();
    }
    google.accounts.id.renderButton(document.getElementById("google"), { type: "standard", size: "large", text: "signin_with", locale: form.dataset.locale });
  }
  addEventListener("DOMContentLoaded", () => {
    if (window.google?.accounts?.id) { ready(); return; }
    gsi().addEventListener("load", ready);
    gsi().addEventListener("error", offline);
  });
})();
