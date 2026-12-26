// 大螢幕（v4 RM1）：每半秒問一次比分。換階段或換人時重新載入頁面，數字以外的內容都由伺服器畫。
"use strict";
(() => {
  const $ = (id) => document.getElementById(id), code = $("room").dataset.code;
  const shape = (r) => JSON.stringify([r.phase, r.camera, r.members.map((m) => [m.player, m.now, m.card, m.source, m.end || null])]);
  const first = JSON.parse($("state").textContent), before = shape(first);
  const put = (id, v) => { const e = $(id); if (e) e.textContent = v; };
  let beaten = first.boss ? first.boss.defeated.length : 0, hp = first.boss ? first.boss.hp : 0;

  // 一起玩：還沒開始之前，顯示每個人準備好了沒有
  function status(tr, m) {
    let s = tr.querySelector(".ready");
    if (!s) { s = document.createElement("span"); s.className = "ready"; tr.querySelector(".end").prepend(s); }
    s.textContent = m.ready ? "✓ " : m.connected ? `… ${m.setup.join(" · ")} ` : "📵 ";
  }

  function show(r) {
    const places = Object.fromEntries((r.ranking || []).map((x) => [x.player, x.place]));
    for (const m of r.members) {
      const tr = document.querySelector(`tr[data-player="${CSS.escape(m.player)}"]`);
      const cell = (name, v) => { const td = tr.querySelector("." + name); if (td && v !== undefined) td.textContent = v; };
      if (tr && r.style === "together" && r.phase === "lobby" && m.source === "remote") cell("valid", m.connected ? "📱 ✓" : "📱 …");
      if (!tr || m.valid === undefined) continue;
      const big = document.querySelector(`[data-view="${CSS.escape(m.player)}"] .big`);
      if (big) big.textContent = m.seconds ? `${m.valid} ${$("board").dataset.seconds}` : m.valid;
      cell("valid", m.seconds ? `${m.valid} ${$("board").dataset.seconds}` : `${m.valid} / ${m.attempted}`);
      cell("points", m.points); cell("combo", `×${m.best}`); cell("damage", m.damage); cell("place", places[m.player]);
      if (m.end) cell("end", m.end_text);
      else if (r.style === "together" && r.phase === "gather") status(tr, m);
      if (m.now) { put("valid", m.valid); put("attempted", m.seconds ? "" : ` / ${m.attempted}`); }
    }
    if (r.boss) {
      put("b-level", r.boss.level); put("b-hp", r.boss.hp); put("b-max", r.boss.max_hp); put("b-beaten", r.boss.defeated.length);
      $("b-bar").max = r.boss.max_hp; $("b-bar").value = r.boss.hp;
      if (r.boss.defeated.length > beaten) put("b-effect", `Lv ${r.boss.defeated[r.boss.defeated.length - 1]} ✓`);
      else if (r.boss.hp < hp) put("b-effect", `−${hp - r.boss.hp} HP`);
      beaten = r.boss.defeated.length; hp = r.boss.hp;
    }
    put("clock", r.count ? r.count : r.left_s === null || r.left_s === undefined || r.count === null ? "" : Math.ceil(r.left_s));
    put("setup", (r.setup || []).join(" · "));
  }

  async function poll() {
    try {
      const res = await fetch(`/api/room/${code}`, { cache: "no-store" });
      if (res.status === 404) { location.href = "/rooms"; return; }
      const r = await res.json();
      if (shape(r) !== before) { location.reload(); return; }
      show(r);
    } catch { /* 伺服器重開中：下一次再問 */ }
    setTimeout(poll, 500);
  }
  show(first);
  poll();
})();
