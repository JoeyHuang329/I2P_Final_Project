(() => {
  "use strict";
  const root = document.getElementById("planner");
  if (!root) return;
  const zh = root.dataset.zh === "1";
  const tr = (en, tw) => zh ? tw : en;
  const form = document.getElementById("planner-form");
  const result = document.getElementById("plan-result");
  const status = document.getElementById("plan-status");
  const generate = document.getElementById("plan-generate");
  const download = document.getElementById("plan-download");
  const activate = document.getElementById("plan-activate");       // features.plan_runner 關閉時不存在
  const saved = document.getElementById("plan-saved");
  const storageKey = "coach.weekly-plan.v1";
  let current = null;
  const el = (parent, tag, content, cls) => {
    const node = document.createElement(tag);
    if (content !== undefined) node.textContent = content;
    if (cls) node.className = cls;
    parent.append(node);
    return node;
  };
  const prescription = ex => zh
    ? `${ex.sets} 組 × 最多 ${ex.target} ${ex.unit === "seconds" ? "秒" : "次"} · 休息 ${ex.rest_s} 秒`
    : `${ex.sets} set(s) × up to ${ex.target} ${ex.unit} · ${ex.rest_s}s rest`;
  function render(plan, settings) {
    result.replaceChildren();
    const header = el(result, "div", undefined, "panel");
    el(header, "h2", plan.goal);
    el(header, "p", plan.mode, "muted");
    el(header, "p", plan.overview);
    el(header, "p", tr(`Approx. ${plan.minutes} minutes per training day`, `每次訓練約 ${plan.minutes} 分鐘`));
    if (plan.prior) {
      el(header, "p", tr(`Selected set: ${plan.prior.accepted}/${plan.prior.attempted} accepted reps.`,
        `參考組：${plan.prior.accepted}/${plan.prior.attempted} 次有效。`), "muted");
    }
    for (const day of plan.days) {
      const section = el(result, "section", undefined, "panel");
      el(section, "h2", day.day);
      el(section, "p", day.reason);
      const list = el(section, "ol");
      for (const ex of day.exercises) {
        const item = el(list, "li");
        const link = el(item, "a", ex.name);
        link.href = "/variation/" + encodeURIComponent(ex.id);
        el(item, "p", `${ex.role} · ${prescription(ex)}`, "muted");
      }
    }
    const recovery = el(result, "section", undefined, "panel");
    el(recovery, "h2", tr("Recovery days", "休息日"));
    el(recovery, "p", plan.rest_days.join(", "));
    el(recovery, "p", plan.note, "muted");
    current = plan;
    download.hidden = false;
    saved.hidden = true;                                             // 換了一份計畫：剛才存的不是這一份
    if (activate) activate.hidden = !plan.days.every(day => day.weekday);
    try { sessionStorage.setItem(storageKey, JSON.stringify({zh, sid: root.dataset.sid, plan, settings})); }
    catch (_) { /* Storage may be disabled. Download still works. */ }
  }
  const field = name => form.elements.namedItem(name);
  try {
    const last = JSON.parse(sessionStorage.getItem(storageKey));
    if (last && last.zh === zh && last.sid === root.dataset.sid && last.settings) {
      for (const key of ["goal", "level", "days", "minutes", "model"]) field(key).value = last.settings[key];
      for (const key of ["mat", "chair", "use_ai"]) field(key).checked = last.settings[key];
      if (field("use_prior")) field("use_prior").checked = Boolean(last.settings.sid);
      render(last.plan, last.settings);
      status.textContent = tr("Previous plan restored.", "已恢復上次計畫。");
    }
  } catch (_) { /* A stale or corrupt saved plan must not prevent generation. */ }
  function payload() {
    return {
      goal: field("goal").value, level: field("level").value,
      days: Number(field("days").value), minutes: Number(field("minutes").value),
      mat: field("mat").checked, chair: field("chair").checked,
      model: field("model").value, use_ai: false,
      sid: field("use_prior")?.checked ? root.dataset.sid : null
    };
  }
  async function request(body, timeout) {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), timeout);
    try {
      const response = await fetch("/api/workout-plan", {
        method: "POST", headers: {"Content-Type": "application/json", "X-Coach-Plan": "1"},
        body: JSON.stringify(body), signal: controller.signal
      });
      if (!response.ok) throw new Error("Request failed");
      return await response.json();
    } finally { clearTimeout(timer); }
  }
  form.addEventListener("submit", async event => {
    event.preventDefault();
    if (generate.disabled) return;
    const req = payload(), useAI = field("use_ai").checked;
    const priorNote = plan => req.sid && !plan.prior
      ? tr(" The selected set had no usable camera rep results.", " 所選訓練組沒有可用的相機次數結果。") : "";
    generate.disabled = true;
    status.textContent = tr("Building your plan…", "正在建立計畫…");
    try {
      const preview = await request(req, 15000);
      render(preview, {...req, use_ai: useAI});
      status.textContent = tr("Plan ready.", "計畫已建立。") + priorNote(preview);
      if (useAI) {
        status.textContent = tr("Local AI is refining the plan. You can use the rule-based plan while waiting.",
          "本機 AI 正在調整計畫。等待時可先使用規則式計畫。");
        try {
          const plan = await request({...req, use_ai: true}, 510000);
          render(plan, {...req, use_ai: useAI});
          status.textContent = plan.mode + priorNote(plan);
        } catch (_) {
          status.textContent = tr("AI did not finish. The rule-based plan is still available.", "AI 未完成。仍可使用規則式計畫。") + priorNote(preview);
        }
      }
    } catch (_) {
      status.textContent = tr("Could not generate a new plan. Please try again.", "無法建立新計畫，請再試一次。");
    } finally { generate.disabled = false; }
  });
  activate?.addEventListener("click", async () => {
    const plan = current;
    if (!plan) return;
    activate.disabled = true;
    let ok = false;
    try {
      const response = await fetch("/api/plan/activate", {
        method: "POST", headers: {"Content-Type": "application/json", "X-Coach-Plan": "1"},
        body: JSON.stringify({source: plan.source, days: plan.days.map(day => ({
          weekday: day.weekday,
          items: day.exercises.map(ex => ({card: ex.id, sets: ex.sets, target: ex.target, unit: ex.unit,
            rest_s: ex.rest_s, bonus: Boolean(ex.bonus)}))
        }))})
      });
      ok = response.ok;
    } catch (_) { /* 伺服器關掉了：下面顯示失敗 */ }
    activate.disabled = false;
    if (plan !== current) return;                                    // 等待時 AI 版已經換上來
    saved.hidden = false;
    saved.className = ok ? "ok" : "warn";
    saved.firstElementChild.textContent = ok ? activate.dataset.ok : activate.dataset.bad;
  });
  download.addEventListener("click", () => {
    if (!current) return;
    const lines = [current.goal, current.mode, current.overview, tr(`Approx. ${current.minutes} min/session`, `每次約 ${current.minutes} 分鐘`), ""];
    for (const day of current.days) {
      lines.push(day.day, day.reason, ...day.exercises.map(ex => `- ${ex.name}: ${prescription(ex)}`), "");
    }
    lines.push(tr("Recovery days: ", "休息日：") + current.rest_days.join(", "), "", current.note);
    const url = URL.createObjectURL(new Blob(["\ufeff", lines.join("\n")], {type: "text/plain;charset=utf-8"}));
    const a = document.createElement("a");
    a.href = url;
    a.download = "Bodyweight_Coach_Workout_Plan.txt";
    document.body.append(a);
    a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  });
})();
