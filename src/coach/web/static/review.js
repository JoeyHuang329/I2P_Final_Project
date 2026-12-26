// 檢討影片（v4 RV1）：影格與座標由伺服器給，標註在這裡畫。角度與門檻都是計數時的數字，這裡不計算。
"use strict";
(() => {
  const $ = (id) => document.getElementById(id);
  const box = $("rv"), sid = encodeURIComponent(box.dataset.sid), T = JSON.parse($("rv-l").textContent);
  const L = "#1e8ce6", R = "#ff8c00", RED = "#e63c3c", GREEN = "#50d060", GREY = "#969696";
  let d = null, item = null, best = null, k = 0, clock = 0, speed = 0.5, playing = false, held = 0, last = 0;
  const pics = new Map();                                    // 影格編號 → Image

  async function load() {
    let r;
    try { r = await (await fetch(`/api/review/${sid}`)).json(); } catch { r = { status: "failed", text: "" }; }
    if (r.status !== "ready") {
      $("rv-status").textContent = r.text;
      if (r.status !== "failed") setTimeout(load, r.status === "busy" ? 3000 : 700);
      return;
    }
    d = r;
    $("rv-status").hidden = true;
    $("rv-name").textContent = d.name;
    $("rv-notes").replaceChildren(...d.notes.map((n) => Object.assign(document.createElement("li"), { textContent: n })));
    if (!d.items.length) return;
    box.hidden = false;
    best = d.items.find((i) => i.index === d.best) || null;
    $("rv-compare-row").hidden = !best;
    for (const i of d.items) {
      const b = document.createElement("button");
      b.textContent = i.index ? `${i.index}${i.valid ? " ✓" : " ✗"}` : "✓";      // 0 = 棒式撐得最久的一段
      b.className = i.valid ? "" : "bad";
      b.title = i.title;
      b.onclick = () => choose(i);
      $("rv-reps").append(b);
    }
    setSpeed(speed);
    choose(d.items.find((i) => i.index === d.first) || d.items[0]);
    requestAnimationFrame(step);
  }

  function choose(i) {
    item = i;
    k = 0; clock = i.frames.length ? i.frames[0].t : 0; held = 0;
    $("rv-title").textContent = i.title;
    $("rv-closest").hidden = !(d.closest && i.index === d.first);
    $("rv-lines").replaceChildren(...i.lines.map((x) => Object.assign(document.createElement("li"), { textContent: x })));
    [...$("rv-reps").children].forEach((b, n) => b.classList.toggle("on", d.items[n] === i));
    fetchPics(i);
    if (best) fetchPics(best);
    play(true);
  }

  function fetchPics(i) {
    if (!d.video) return;
    const keep = new Set([...item.frames, ...(best ? best.frames : [])].map((f) => f.v));
    for (const v of pics.keys()) if (!keep.has(v)) pics.delete(v);          // 只留正在看的，手機記憶體才夠
    for (const f of i.frames) {
      if (f.v < 0 || pics.has(f.v)) continue;
      const img = new Image();
      img.onload = () => { if (!playing) draw(); };
      img.src = `/api/review/${sid}/frame/${f.v}.jpg`;
      pics.set(f.v, img);
    }
  }

  function play(on) { playing = on; const b = $("rv-play"); b.textContent = on ? b.dataset.pause : b.dataset.play; draw(); }
  function setSpeed(s) { speed = s; document.querySelectorAll("[data-speed]").forEach((b) => b.classList.toggle("on", Number(b.dataset.speed) === s)); }
  function go(n) { k = Math.max(0, Math.min(item.frames.length - 1, n)); clock = item.frames[k].t; draw(); }

  function step(now) {
    const dt = Math.min(0.1, (now - last) / 1000);
    last = now;
    if (playing && item.frames.length) {
      if (held > 0) held -= dt;                              // 停在最低點 1.5 秒
      else {
        clock += dt * speed;
        while (k < item.frames.length - 1 && item.frames[k + 1].t <= clock) {
          k += 1;
          if (k === item.key) { held = 1.5; clock = item.frames[k].t; break; }
        }
        if (k >= item.frames.length - 1) play(false);
        draw();
      }
    }
    requestAnimationFrame(step);
  }

  const ok = (p) => p && p[0] !== null && p[1] !== null;
  function person(c, it, f) {
    const g = c.getContext("2d"), [w, h] = d.wh, img = pics.get(f.v), marks = $("rv-marks").checked;
    if (c.width !== 960) { c.width = 960; c.height = Math.round(960 * h / w); }
    const s = c.width / w, at = (p) => [p[0] * s, p[1] * s];
    g.fillStyle = "#3c3c3c"; g.fillRect(0, 0, c.width, c.height);
    if (img && img.complete && img.naturalWidth) g.drawImage(img, 0, 0, c.width, c.height);
    if (!f.p || (!marks && d.video)) return;                 // 沒有影像時一定要有骨架
    const line = (p, q, color, width, dash = []) => { g.strokeStyle = color; g.lineWidth = width; g.setLineDash(dash); g.beginPath(); g.moveTo(...p); g.lineTo(...q); g.stroke(); g.setLineDash([]); };
    g.lineCap = "round";
    const red = new Set(it.red.map((e) => e.join()));
    for (const [a, b, side] of d.edges) {
      const p = f.p[a], q = f.p[b];
      if (!ok(p) || !ok(q)) continue;
      const bad = marks && (red.has(`${a},${b}`) || red.has(`${b},${a}`));
      line(at(p), at(q), bad ? RED : side === "l" ? L : side === "r" ? R : GREY, bad ? 9 : Math.min(p[2], q[2]) >= 0.5 ? 5 : 1.5);
    }
    if (!marks || !f.g) return;
    const c0 = at(f.g.at), a = at(f.g.a), b = at(f.g.b), dist = (p) => Math.hypot(p[0] - c0[0], p[1] - c0[1]);
    if (f.g.goal) line(at(f.g.goal[0]), at(f.g.goal[1]), GREEN, 5, [14, 12]);
    const r = 0.35 * Math.min(dist(a), dist(b)), t0 = Math.atan2(a[1] - c0[1], a[0] - c0[0]), t1 = Math.atan2(b[1] - c0[1], b[0] - c0[0]);
    let sweep = (t1 - t0 + 3 * Math.PI) % (2 * Math.PI) - Math.PI;
    g.strokeStyle = "#fff"; g.lineWidth = 3; g.beginPath(); g.arc(c0[0], c0[1], r, t0, t0 + sweep, sweep < 0); g.stroke();
    const text = `${Math.round(f.s)}°${d.solid ? " " + T.solid : ""}`, m = t0 + sweep / 2;
    g.font = "bold 30px system-ui, 'Microsoft JhengHei'"; g.lineWidth = 6; g.strokeStyle = "#000a"; g.fillStyle = "#fff";
    const x = c0[0] + (r + 14) * Math.cos(m) - (Math.cos(m) < 0 ? g.measureText(text).width : 0), y = c0[1] + (r + 14) * Math.sin(m) + 10;
    g.strokeText(text, x, y); g.fillText(text, x, y);
  }

  function plot() {
    const c = $("rv-plot"), g = c.getContext("2d"), fr = item.frames;
    c.width = c.clientWidth || 900; c.height = 130;
    g.clearRect(0, 0, c.width, c.height);
    const vals = [...fr.map((f) => f.s).filter((v) => v !== null), ...d.limits.map((l) => l.value)];
    if (!vals.length || fr.length < 2) return;
    const lo = Math.min(...vals), hi = Math.max(...vals), t0 = fr[0].t, t1 = fr[fr.length - 1].t;
    const X = (t) => (t - t0) / (t1 - t0) * c.width, Y = (v) => 118 - (v - lo) / (hi - lo || 1) * 102;
    g.font = "13px system-ui, 'Microsoft JhengHei'";
    for (const l of d.limits) {
      g.strokeStyle = GREEN; g.setLineDash([6, 5]); g.lineWidth = 1; g.beginPath(); g.moveTo(0, Y(l.value)); g.lineTo(c.width, Y(l.value)); g.stroke(); g.setLineDash([]);
      g.fillStyle = GREEN; g.fillText(`${l.label} ${Math.round(l.value)}${d.unit ? "°" : ""}`, 8, Math.max(13, Y(l.value) - 4));
    }
    g.strokeStyle = "#fff"; g.lineWidth = 2; g.beginPath();
    let pen = false;
    for (const f of fr) { if (f.s === null) { pen = false; continue; } if (pen) g.lineTo(X(f.t), Y(f.s)); else g.moveTo(X(f.t), Y(f.s)); pen = true; }
    g.stroke();
    g.strokeStyle = RED; g.beginPath(); g.moveTo(X(fr[k].t), 0); g.lineTo(X(fr[k].t), c.height); g.stroke();
  }

  function draw() {
    if (!item || !item.frames.length) return;
    person($("rv-main"), item, item.frames[k]);
    const two = best && $("rv-compare").checked, c = $("rv-best");
    c.hidden = !two;
    if (two) {                                               // 兩邊對齊最低點：之前、之後各自按比例
      const n = best.frames.length - 1, m = item.frames.length - 1;
      const j = k <= item.key ? best.key * k / (item.key || 1) : best.key + (n - best.key) * (k - item.key) / (m - item.key || 1);
      person(c, best, best.frames[Math.max(0, Math.min(n, Math.round(j)))]);
    }
    plot();
  }

  $("rv-play").onclick = () => { if (!playing && k >= item.frames.length - 1) go(0); play(!playing); };
  $("rv-key").onclick = () => { play(false); go(item.key); };
  $("rv-marks").onchange = $("rv-compare").onchange = draw;
  document.querySelectorAll("[data-speed]").forEach((b) => { b.onclick = () => setSpeed(Number(b.dataset.speed)); });
  $("rv-plot").onclick = (e) => { play(false); const fr = item.frames, t = fr[0].t + e.offsetX / e.target.clientWidth * (fr[fr.length - 1].t - fr[0].t); go(fr.findIndex((f) => f.t >= t)); };
  $("rv-download").onclick = async () => {
    const b = $("rv-download"), label = b.textContent;
    b.disabled = true; b.textContent = b.dataset.making;
    for (;;) {
      const r = await fetch(`/api/review/${sid}/video.webm`, { method: "GET", headers: { range: "bytes=0-0" } });
      if (r.status !== 202) { if (r.ok) location.href = `/api/review/${sid}/video.webm`; break; }
      const s = await r.json();
      if (s.status === "failed") { $("rv-status").hidden = false; $("rv-status").textContent = s.text; break; }
      if (s.status === "busy") b.textContent = s.text;
      await new Promise((done) => setTimeout(done, 1000));
    }
    b.disabled = false; b.textContent = label;
  };
  window.addEventListener("resize", () => draw());
  load();
})();
