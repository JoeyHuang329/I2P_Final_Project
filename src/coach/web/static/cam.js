// 手機鏡頭（v4 W1）：鏡頭 → MediaPipe → /ws/cam。影像不離開手機，只送 33 個關節點與亮度。
const $ = (id) => document.getElementById(id);
const C = JSON.parse($("cfg").textContent), T = C.text;
const query = new URLSearchParams(location.search);          // 除錯用：?model=lite&delegate=cpu
const video = $("video"), canvas = $("canvas"), ctx = canvas.getContext("2d");
const VENDOR = "/static/vendor/mediapipe";
const MAX_BUFFER = 512 * 1024;                               // 網路卡住時最多積這麼多，再多就丟幀
const EDGES = [[11, 12], [11, 13], [13, 15], [12, 14], [14, 16], [11, 23], [12, 24], [23, 24], [23, 25],
  [25, 27], [24, 26], [26, 28], [27, 31], [28, 32]];

let facing = "environment", stream = null, vision = null, lib = null, marker = null, info = "";
let modelName = query.get("model") === "lite" ? "lite" : "full";
let ws = null, opened = false, failures = 0, stopped = false;
let red = [];                                                // C1：剛才那一下不算 → 要標紅的肢段（引擎決定，2 秒）
let lastTs = 0, luma = null, frames = 0, sinceLuma = 0, rtt = null, swapping = false, stats = 0;

const voice = C.voice ? new window.PhoneVoice(C.voice) : null;      // PA1：features.phone_voice 關閉時沒有

const say = (text) => { $("msg").textContent = text || ""; };
const r5 = (v) => Math.round(v * 1e5) / 1e5;

// ── 鏡頭 ──
async function openCamera() {
  if (!navigator.mediaDevices?.getUserMedia) throw new Error(T.needHttps);
  stream?.getTracks().forEach((t) => t.stop());
  stream = await navigator.mediaDevices.getUserMedia({ audio: false, video: {
    facingMode: { ideal: facing }, width: { ideal: C.width }, height: { ideal: C.height }, frameRate: { ideal: C.fps } } });
  video.srcObject = stream;
  await video.play();
  $("stage").classList.toggle("mirror", facing === "user");  // 只翻轉顯示，送進模型的永遠是原始方向
}

async function keepAwake() {
  try { await navigator.wakeLock?.request("screen"); } catch { /* 低電量模式會拒絕，不影響計數 */ }
}

// ── 模型 ──
async function loadModel(name) {
  lib ??= await import(`${VENDOR}/vision_bundle.mjs`);
  vision ??= await lib.FilesetResolver.forVisionTasks(`${VENDOR}/wasm`);
  const [det, presence, track] = C.conf;
  const make = (delegate) => lib.PoseLandmarker.createFromOptions(vision, {
    baseOptions: { modelAssetPath: `/models/pose_landmarker_${name}.task`, delegate },
    runningMode: "VIDEO", numPoses: 1, minPoseDetectionConfidence: det, minPosePresenceConfidence: presence,
    minTrackingConfidence: track });
  let made, used = query.get("delegate") === "cpu" ? "CPU" : "GPU";
  try { made = await make(used); } catch (e) {
    if (used === "CPU") throw e;
    console.warn("GPU delegate failed, using CPU", e);
    used = "CPU";
    made = await make(used);
  }
  marker?.close();
  marker = made;
  info = `${name}/${used}`;
}

// ── 連線 ──
const send = (obj) => { if (ws?.readyState === WebSocket.OPEN) ws.send(JSON.stringify(obj)); };
const hello = () => send({ t: "hello", w: video.videoWidth, h: video.videoHeight, facing });

function connect() {
  const mine = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws/cam?k=${encodeURIComponent(C.token)}`);
  ws = mine;
  mine.onopen = () => { opened = true; failures = 0; say(T.ready); hello(); };
  mine.onmessage = (m) => {
    const d = JSON.parse(m.data);
    if (d.t === "pong") rtt = performance.now() - d.c0;
    else if (d.t === "ev") onEvent(d.e);
  };
  mine.onclose = (e) => {
    if (mine !== ws) return;
    rtt = null;
    showCard(null);
    if (e.code === 4409) { stopped = true; say(T.replaced); $("start").disabled = false; return; }
    failures += 1;
    // 從來沒連上過 = 多半是 token 過期（筆電重新啟動過）；仍繼續試，因為也可能只是網路慢
    say(!opened && failures >= 3 ? T.badLink : T.reconnecting);
    setTimeout(() => { if (!stopped && mine === ws) connect(); }, 1000);
  };
}

function showCard(card) {
  red = card?.edges || [];
  window.showExplainCard(card);
}

// v4 A2：課表進行中，手機停在這一頁。倒數與下一項都是伺服器送來的，這裡只顯示。
function showPlan(e) {
  const set = e.phase === "set";
  $("plan").hidden = set;
  $("where").textContent = set ? `${e.where} · ${e.name}` : "";
  $("goal").textContent = "";                                // 剩餘次數由 tick 更新
  $("count").hidden = true;                                  // 新的一組開始計數才再出現
  if (set) { say(e.note); return; }
  say("");
  const active = e.status === "active";
  $("plan-title").textContent = e.phase === "rest" ? T.rest : e.phase === "paused" ? T.paused
    : e.status === "completed" ? T.done : T.planEnded;
  $("plan-left").textContent = e.phase === "rest" ? e.rest_left_s : "";
  $("plan-last").textContent = e.last;
  $("plan-where").textContent = active ? e.where : "";
  $("plan-name").textContent = active ? e.name : "";
  $("plan-goal").textContent = active ? e.goal : "";
  $("plan-note").textContent = e.phase === "paused" ? `${e.note} ${T.pausedHelp}` : e.phase === "rest" ? e.ready : "";
}

// v4 RM2：房間。自己的詳細狀況照舊，這裡只多顯示大家的名字與比分（名字是別人取的，一律 textContent）
function showRoom(e) {
  const box = $("room");
  if (!box) return;
  box.hidden = e.phase === "closed";
  if (box.hidden) {                                          // 房間關了：上一場的次數與最後一下也收起來
    $("count").hidden = true;
    for (const id of ["goal", "where", "phase", "ready", "last"]) $(id).textContent = "";
    showCard(null);
    clearTimeout(onEvent.timer);
    $("msg").dataset.cue = "";
    say(T.roomClosed);
    return;
  }
  $("room-text").textContent = e.text;
  $("room-clock").textContent = e.count ? e.count : e.left_s === null || e.count === null ? "" : Math.ceil(e.left_s);
  $("room-boss").hidden = !e.boss;
  if (e.boss) { $("room-boss").max = e.boss.max_hp; $("room-boss").value = e.boss.hp; }
  $("room-list").replaceChildren(...e.players.map((p) => {
    const li = document.createElement("li");
    li.textContent = `${p.name}  ${p.score}${e.boss ? ` · ${p.damage}` : ""}`;
    li.style.borderColor = p.color;
    li.classList.toggle("me", p.me);
    return li;
  }));
}

function onEvent(e) {
  if (e.type === "tick") {
    showCard(e.card);
    $("count").hidden = false;
    const hold = e.hold_total_s !== undefined;
    $("valid").textContent = hold ? Math.round(e.hold_effective_s) : e.valid;
    $("attempted").textContent = "/" + (hold ? Math.round(e.hold_total_s) + " s" : e.attempted);
    $("goal").textContent = e.target ? e.target.text : "";
    $("phase").textContent = e.phase_text;
    $("ready").textContent = e.ready ? e.ready.text : "";
    if (e.setup) say(e.setup.filter((c) => c.hint).map((c) => `${c.label}: ${c.hint}`).join(" · "));
    else if (e.waiting_position) say(T.waiting);
    else if ($("msg").dataset.cue !== "1") say("");
  } else if (e.type === "room") showRoom(e);
  else if (e.type === "cue") {
    if (e.lang) voice?.play(e.cue_id, e.level, e.lang);
    say(e.text);
    $("msg").dataset.cue = "1";
    clearTimeout(onEvent.timer);
    onEvent.timer = setTimeout(() => { $("msg").dataset.cue = ""; }, 3000);
  } else if (e.type === "rep") {
    $("last").textContent = `#${e.index} ${e.valid ? T.valid : e.reasons.join(", ")}` + (e.rom === null ? "" : ` · ${e.rom}${e.rom_unit}`);
    $("last").className = e.valid ? "ok" : "bad";
  } else if (e.type === "status" && e.state === "running") { $("plan").hidden = true; $("last").textContent = ""; say(""); showCard(null);
  } else if (e.type === "camera") showCard(null);
  else if (e.type === "plan") showPlan(e);
  else if (e.type === "done") { $("ready").textContent = ""; say(T.ended); showCard(null); $("phase").textContent = ""; }
  else if (e.type === "error") say(T.error);
}

// ── 每一幀 ──
const small = document.createElement("canvas").getContext("2d", { willReadFrequently: true });
function measureLuma(p) {                                    // 人體範圍的平均亮度，權重與筆電端相同
  const w = small.canvas.width = 96, h = small.canvas.height = 96;
  small.drawImage(video, 0, 0, w, h);
  const xs = p.map((q) => Math.min(Math.max(q.x, 0), 1) * w), ys = p.map((q) => Math.min(Math.max(q.y, 0), 1) * h);
  const x = Math.min(Math.floor(Math.min(...xs)), w - 1), y = Math.min(Math.floor(Math.min(...ys)), h - 1);
  const d = small.getImageData(x, y, Math.max(1, Math.ceil(Math.max(...xs)) - x), Math.max(1, Math.ceil(Math.max(...ys)) - y)).data;
  let sum = 0;
  for (let i = 0; i < d.length; i += 4) sum += 0.299 * d[i] + 0.587 * d[i + 1] + 0.114 * d[i + 2];
  return Math.round(sum / (d.length / 4));
}

function draw(p) {
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  if (!p) return;
  const thin = Math.max(3, canvas.width / 250);
  const line = (a, b, color, width) => {
    if (Math.min(p[a].visibility, p[b].visibility) < 0.3) return;
    ctx.strokeStyle = color; ctx.lineWidth = width;
    ctx.beginPath();
    ctx.moveTo(p[a].x * canvas.width, p[a].y * canvas.height);
    ctx.lineTo(p[b].x * canvas.width, p[b].y * canvas.height);
    ctx.stroke();
  };
  for (const [a, b] of EDGES) line(a, b, a % 2 !== b % 2 ? "#aaa" : a % 2 ? "#288ce6" : "#f59628", thin);   // 左藍、右橘，同筆電
  for (const [a, b] of red) line(a, b, "#ff3b4e", 3 * thin);
}

function onFrame(now) {
  if (stopped) return;
  next();
  if (!marker || !video.videoWidth || now <= lastTs) return;
  lastTs = now;                                              // 擷取時間：在推論與傳送之前就決定
  if (canvas.width !== video.videoWidth || canvas.height !== video.videoHeight) {
    canvas.width = video.videoWidth; canvas.height = video.videoHeight;           // 開始，或手機轉向
    hello();
  }
  let res;
  try { res = marker.detectForVideo(video, now); } catch (e) { console.warn(e); return; }
  const p = res.landmarks[0], w = res.worldLandmarks[0];
  frames += 1;
  if (p && sinceLuma++ % 10 === 0) luma = measureLuma(p);
  draw(p);
  if (ws?.bufferedAmount > MAX_BUFFER) return;
  send({ t: "lm", ts: now, luma, k: p ? p.map((q) => [r5(q.x), r5(q.y), r5(q.visibility ?? 0)]) : null,
    w3: p && w ? w.map((q) => [r5(q.x), r5(q.y), r5(q.z)]) : null });
}

let lastVideoTime = -1;
function next() {
  if (video.requestVideoFrameCallback) video.requestVideoFrameCallback(onFrame);
  else requestAnimationFrame((now) => {                      // 舊瀏覽器：畫面沒換就等下一次
    if (stopped || video.currentTime === lastVideoTime) { if (!stopped) next(); return; }
    lastVideoTime = video.currentTime;
    onFrame(now);
  });
}

setInterval(async () => {                                    // 每 5 秒更新 fps 與往返延遲
  if (stopped || !marker || document.hidden || swapping) { frames = 0; return; }
  const fps = frames / 5;
  frames = 0;
  $("stat").textContent = `${fps.toFixed(0)} fps · ${rtt === null ? "–" : rtt.toFixed(0)} ms · ${info}`;
  // 第一個區間含暖機，不拿來判斷
  if (++stats > 1 && modelName === "full" && query.get("model") !== "full" && fps > 0 && fps < C.liteBelowFps) {
    swapping = true;
    try { await loadModel("lite"); modelName = "lite"; } catch (e) { console.warn(e); modelName = "lite?"; }
    swapping = false;
  }
}, 5000);
setInterval(() => send({ t: "ping", c0: performance.now() }), 2000);

// ── 按鈕 ──
$("start").onclick = async () => {
  $("start").disabled = true;
  voice?.unlock();                                           // iOS 只有在點擊的當下才能解鎖聲音
  stopped = true;                                            // 停掉前一輪的迴圈（被別支手機接手後再按一次）
  try {
    await openCamera();
  } catch (e) {
    say(e.message === T.needHttps ? T.needHttps : `${T.noCamera} (${e.name})`);
    $("start").disabled = false;
    return;
  }
  keepAwake();
  say(T.loading);
  try {
    if (!marker) await loadModel(modelName);
  } catch (e) {
    say(`${T.noModel} (${e.message || e.type || e})`);
    $("start").disabled = false;
    return;
  }
  stopped = false; opened = false; failures = 0; stats = 0; frames = 0;
  say(T.connecting);
  connect();
  next();
};
$("flip").onclick = async () => {
  facing = facing === "environment" ? "user" : "environment";
  if (stream) try { await openCamera(); hello(); } catch (e) { say(`${T.noCamera} (${e.name})`); }
};
if (voice) {
  const b = $("voice"), label = () => { b.textContent = voice.muted ? b.dataset.off : b.dataset.on; };
  b.onclick = () => { voice.mute(!voice.muted); voice.unlock(); label(); };
  label();
}
document.addEventListener("visibilitychange", async () => {  // iOS 切到背景會停掉鏡頭與螢幕常亮
  if (!document.hidden) voice?.resume();                     // 來電或切換 App 之後，iOS 會停掉聲音
  if (document.hidden || stopped || !stream) return;
  keepAwake();
  try {
    if (stream.getVideoTracks()[0].readyState === "ended") await openCamera();
    else await video.play();
  } catch (e) { say(`${T.noCamera} (${e.name})`); }
});
