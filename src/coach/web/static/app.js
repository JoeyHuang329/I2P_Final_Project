// coach v1 web：(1) 首頁自檢 (2) 進行中頁面接 SSE (3) 評審模式閒置回首頁。不做影像處理。
"use strict";
const $ = (id) => document.getElementById(id);
const page = document.body.dataset.page;

// ── 評審模式：閒置 N 秒回首頁（進行中頁面不算）──
const idle = Number(document.body.dataset.idle || 0);
if (idle > 0 && page !== "live" && page !== "rest" && page !== "home" && page !== "planner") {
  let last = Date.now();
  ["mousemove", "mousedown", "keydown", "touchstart", "scroll"].forEach((e) =>
    window.addEventListener(e, () => (last = Date.now()), { passive: true }));
  setInterval(() => { if (document.getElementById("coach-review")?.dataset.busy !== "1" && Date.now() - last > idle * 1000) location.href = "/"; }, 1000);
}

// ── 首頁：自檢 ──
async function health(probe) {
  const rows = $("health-rows"), sum = $("health-summary");
  try {
    const h = await (await fetch("/health" + (probe ? "?probe=1" : ""))).json();
    rows.innerHTML = "";
    for (const c of h.checks) {
      const tr = document.createElement("tr");
      const mark = { ok: "✓", error: "✗", warn: "!", info: "·" }[c.level] || "·";
      for (const [value, css] of [[mark, `lvl lvl-${c.level}`], [c.label, ""], [c.detail, "muted"], [c.fix_text || "", ""]]) {
        const td = document.createElement("td");
        td.className = css;
        td.textContent = value;
        tr.appendChild(td);
      }
      rows.appendChild(tr);
    }
    sum.textContent = sum.dataset[h.ok ? "ok" : "bad"] || "";
    sum.className = h.ok ? "ok" : "lvl-error";
  } catch (e) { sum.textContent = String(e); }
}
if (page === "home" && $("health")) {
  health(false);
  $("recheck").addEventListener("click", () => health(true));
}

// ── 進行中：SSE ──
if (page === "live") {
  const L = window.COACH || {};
  const banner = (text, cls) => { const b = $("banner"); b.hidden = !text; b.textContent = text || ""; b.className = "banner " + (cls || ""); };
  if (new URLSearchParams(location.search).get("mode") === "calibrate") banner(L.calibrating);
  const list = (el, items, cls) => { el.innerHTML = ""; for (const it of items) { const li = document.createElement("li"); li.className = cls(it); li.textContent = it.text; el.appendChild(li); } };
  const planBar = $("plan-bar");                             // v4 A2：這一組屬於課表；換頁由伺服器決定
  const admin = $("admin");                                  // SK1：features.admin_skip 關閉時不存在
  const ask = (path) => fetch(path, { method: "POST", body: new URLSearchParams({ session_id: admin.dataset.session }) }).catch(() => {});
  if (admin) {
    $("skip-setup").addEventListener("click", () => ask("/api/skip-setup"));
    $("relock")?.addEventListener("click", () => ask("/api/relock"));
  }
  const es = new EventSource("/events");
  es.onmessage = (m) => {
    const e = JSON.parse(m.data);
    if (e.battle && window.updateBattle) window.updateBattle(e.battle);
    switch (e.type) {
      case "tick":
        if (e.valid !== undefined) { $("valid").textContent = e.valid; $("attempted").textContent = e.attempted; }
        if (e.hold_total_s !== undefined) { $("valid").textContent = Math.round(e.hold_effective_s); $("attempted").textContent = Math.round(e.hold_total_s) + " s"; $("count-label").textContent = L.holdLabel; }
        $("goal").hidden = !e.target;
        if (e.target) $("goal").textContent = e.target.text;
        $("phase").textContent = e.phase_text;
        window.showExplainCard(e.card);
        $("ready-box").hidden = !e.ready;                    // 只有還沒開始計數時才有
        if (e.ready && $("ready-text").textContent !== e.ready.text) {
          $("ready-text").textContent = e.ready.text;
          $("ready-img").src = `/static/generated/mannequin/${e.ready.card}_ready.png`;
        }
        $("setup-box").hidden = !e.setup;
        if (e.setup) list($("setup"), e.setup.map((c) => ({ ...c, text: `${c.status === "pass" ? "✓" : c.status === "fail" ? "✗" : "·"} ${c.label} ${c.hint}` })), (c) => c.status);
        $("knob-box").hidden = !e.knobs;
        $("waiting").hidden = !e.waiting_position;
        if (admin) {
          admin.hidden = false;
          $("admin-skip").hidden = e.state === "counting";
          $("skip-note").textContent = e.skip_waiting ? admin.dataset.waiting : admin.dataset.help;
        }
        $("subject-tracking-hint").hidden = !e.tracking_hint;
        $("subject-tracking-hint").textContent = e.tracking_hint || "";
        $("exercise-tracking-hint").hidden = !e.exercise_tracking_hint;
        $("exercise-tracking-hint").textContent = e.exercise_tracking_hint || "";
        if (e.knobs) list($("knobs"), e.knobs.map((k) => ({ ...k, text: `${k.label}: ${k.value === null ? "—" : k.value} [${k.lo}, ${k.hi}]` })), (k) => k.ok === null ? "" : k.ok ? "ok" : "miss");
        break;
      case "cue": $("cue").textContent = e.text; break;
      case "rep": {
        const li = document.createElement("li");
        li.value = e.index;                                  // 新的排最上面，編號仍是第幾下（和解說卡一致）
        li.textContent = (e.valid ? L.valid : e.reasons.join(", ")) + (e.rom === null ? "" : ` · ${e.rom}${e.rom_unit ?? "°"}`);
        li.className = e.valid ? "" : "bad";
        $("reps").prepend(li); break;
      }
      case "camera": window.showExplainCard(null); banner(e.status === "retrying" ? L.retrying : "", "bad"); break;
      case "error": banner(L.error, "bad"); break;
      case "calib": if (e.status && e.status !== "collecting") banner(""); break;
      case "plan":
        if (!planBar) { if (e.phase === "set") location.reload(); }                  // 自由練習中，與課表無關
        else if (e.phase !== "set") location.replace("/rest");
        else if (planBar.dataset.step !== String(e.step)) location.reload();
        else $("plan-note").textContent = e.note;
        break;
      case "done": if (planBar) break; es.close(); location.href = "/summary/" + encodeURIComponent(e.session_id); break;
      case "status":
        if (admin && e.session_id) admin.dataset.session = e.session_id;             // 錄檔建立後編號會換
        if (!planBar && ["idle", "done", "error"].includes(e.state) && !e.running_hint) { banner(L.ended); $("phase").textContent = ""; }
        break;
    }
  };
}
