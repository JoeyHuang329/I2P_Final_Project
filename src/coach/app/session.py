"""一組訓練的流程（W2 起；W3 加入棒式 HoldFSM、姿勢閘門、L0 偵測器與提示請求；W5 擴充成完整流程）。

    setup     架機檢核器逐項檢查；全部通過並維持 hold_s → 凍結視角 → counting
    counting  次數型動作（深蹲、伏地挺身）跑 RepFSM；等長動作（棒式）跑 HoldFSM
              偵測器（W3：PL_SAG）在同一幀判定，結果變成「提示請求」交給 app 層播音
    done      summary()：回傳摘要（錄檔由 live.py 收尾）

v1（程式碼包 A）：有 session.variation（變化卡）時，流程變成
    setup → prescribe（處方迴圈：開場指示、量靜態旋鈕、修正提示）
          → [兩段式深蹲：turn（請轉成側面；用計數擺位再做一次架機檢核，重新凍結視角）]
          → counting（每一下結束時量 K3／K4／K2 漂移；不符照樣計數，D8）
    沒有變化卡時與 W3 完全相同。

★ 視角在進入 counting 的那一刻「凍結」：can_diagnose() 一律用凍結的視角。
★ 這個類別不播音、不畫圖：它回傳 SessionTick（含 cues），由 app/live.py 交給音訊與疊圖。
  所以在錄檔上重播時，次數、計時、偵測結果都能確定性地重現。
"""

from __future__ import annotations

import time
from collections import Counter, deque
from dataclasses import dataclass, field, replace

import numpy as np

from coach.app.pipeline import FrameState
from coach.core.config import AppCfg, FsmCfg, HoldCfg
from coach.core.profiler import PROF
from coach.engine.detectors import Detection, build_detectors
from coach.engine.explain import explain
from coach.engine.fsm import FsmEvent, RepFSM
from coach.engine.hold import HoldFSM, HoldPhase
from coach.engine.set_control import CODE as TARGET_CODE
from coach.engine.set_control import OvertimeRules, SetController
from coach.engine.setup_check import SetupReport, SetupValidator
from coach.engine.view_contract import ViewContract
from coach.features.core import FEATURE_REGISTRY, Missing


class RepLog:
    """收集 rep 事件做摘要（與 SetSession 分開，讓 summary 不依賴 recorder）。"""

    def __init__(self):
        self.reps: list[dict] = []

    def feed(self, events: list[FsmEvent]) -> None:
        for e in events:
            if e.kind == "rep" and e.rep is not None:
                self.reps.append(e.rep.as_dict() | ({"explain": e.explain} if e.explain else {}))

    def reasons(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for r in self.reps:
            for x in r["reasons"]:
                out[x] = out.get(x, 0) + 1
        return out


def drop_trailing(summ: dict, t_last: float, within_s: float) -> None:
    """BG2：走去按「結束這一組」時，身體離開鏡頭會多一下「追蹤中斷」。只改摘要；events.jsonl 與重播照舊。"""
    reps = summ.get("reps") or []
    last = reps[-1] if reps else None
    if not last or last["valid"] or "LOST_TRACKING" not in last["reasons"] or not 0 <= t_last - last["t_end"] <= within_s:
        return
    summ["reps"] = [*reps[:-1], last | {"trailing": True}]
    summ["trailing"] = last["index"]
    summ["reps_attempted"] -= 1
    counts = Counter(summ["invalid_reasons"])
    counts.subtract(last["reasons"])
    summ["invalid_reasons"] = {k: n for k, n in counts.items() if n > 0}


@dataclass
class FrozenView:
    phi: float
    conf: float
    t: float


@dataclass(frozen=True)
class CueRequest:
    """「請播這一句」——由 app 層交給 AudioEngine。t_frame 是觸發幀的來源時間戳。"""

    cue_id: str
    level: str
    code: str
    t_frame: float
    t_decided: float


@dataclass
class SessionTick:
    state: str
    setup: SetupReport | None
    events: list[FsmEvent]
    signal: float | None
    frozen_view: FrozenView | None
    detections: list[Detection] = field(default_factory=list)
    cues: list[CueRequest] = field(default_factory=list)
    in_position: bool = True
    tracking_status: str = ""
    why: Missing | None = None      # 這一幀沒有可用訊號的原因；None = 訊號可用


@dataclass
class SessionSummary:
    exercise: str
    reps_valid: int
    reps_attempted: int
    reps: list[dict] = field(default_factory=list)
    invalid_reasons: dict[str, int] = field(default_factory=dict)
    setup_passed_at: float | None = None
    frozen_view: dict | None = None
    duration_s: float = 0.0
    hold: dict | None = None                    # 棒式：total_s / effective_s / breaks（W3）
    detections: dict[str, int] = field(default_factory=dict)   # 代碼 → 次數（W3）
    variation: str | None = None                # v1：變化卡 ID
    prescription: dict | None = None            # v1：處方確認結果與各旋鈕符合度

    def as_dict(self) -> dict:
        return self.__dict__.copy()


class SetSession:
    def __init__(self, cfg: AppCfg, view_contract: ViewContract | None = None, recorder=None,
                 catalog=None):
        self.spec = None
        if cfg.session.variation:
            from coach.catalog import load_catalog
            self.spec = (catalog or load_catalog())[cfg.session.variation].for_setup(
                cfg.session.side_only_squat)
        ex = cfg.session.exercise or (self.spec.exercise if self.spec else None)
        if ex is None:
            raise ValueError("session.exercise is not set (use --exercise squat or --variation pu_std)")
        if self.spec is not None and self.spec.exercise != ex:
            raise ValueError(f"variation {self.spec.id} is a {self.spec.exercise} card, "
                             f"but session.exercise={ex}")
        self.cfg = cfg
        self.exercise = ex
        self.fsm_cfg = cfg.engine.fsm.get(ex)
        self.hold_cfg = cfg.engine.hold.get(ex)
        if self.spec is not None and self.fsm_cfg is not None and self.spec.fsm_overrides:
            self.fsm_cfg = FsmCfg(**(self.fsm_cfg.model_dump() | self.spec.fsm_overrides))
        if self.spec is not None and self.hold_cfg is not None and self.spec.hold_overrides:
            self.hold_cfg = HoldCfg(**(self.hold_cfg.model_dump() | self.spec.hold_overrides))
        if self.fsm_cfg is None and self.hold_cfg is None:
            raise ValueError(f"no engine.fsm or engine.hold config for exercise '{ex}' "
                             f"(fsm: {sorted(cfg.engine.fsm)}, hold: {sorted(cfg.engine.hold)})")
        self.is_hold = self.hold_cfg is not None
        if ex == "burpee":
            from coach.engine.burpee import BurpeeFSM
            mode = self.spec.demo.get("burpee_mode", "standard") if self.spec else "standard"
            self.fsm = BurpeeFSM(self.fsm_cfg, mode)
        else:
            self.fsm = RepFSM(self.fsm_cfg, concentric_first=ex in ("leg_raise", "jack")) if not self.is_hold else None
        self.hold = HoldFSM(self.hold_cfg) if self.is_hold else None
        self.vc = view_contract or ViewContract.load()
        count_view = self.spec.view if self.spec is not None else cfg.session.view
        first_view = (self.spec.setup_view or count_view) if self.spec is not None else count_view
        mk = lambda v: SetupValidator(cfg.setup, ex, v, cfg.filtering.min_visibility,  # noqa: E731
                                      cfg.perception.tier1.num_poses)
        self.validator = mk(first_view)
        self.turn_validator = mk(count_view) if first_view != count_view else None
        if self.spec is not None:
            self.detectors = build_detectors(cfg.engine, ex, only=self.spec.detectors,
                                             overrides=self.spec.detector_overrides)
        else:
            self.detectors = build_detectors(cfg.engine, ex)
        self.control = self._make_control(cfg.session)
        self.presc = None
        if self.spec is not None:
            from coach.engine.prescription import PrescriptionLoop
            sig = self.fsm_cfg.signal if self.fsm_cfg is not None else self.hold_cfg.signal
            self.presc = PrescriptionLoop(self.spec, cfg.engine.prescription,
                                          cfg.session.slow_eccentric, self.can_diagnose, sig)
        self._top: dict[str, deque] = {}
        if self.presc is not None:
            self._top = {k.metric: deque(maxlen=30) for k in self.presc.setup_knobs
                         if k.knob == "width"}
        self.recorder = recorder
        self.state = "setup" if cfg.setup.enabled else "counting"
        self.frozen: FrozenView | None = None
        self.setup_passed_at: float | None = None
        self.last_report: SetupReport | None = None
        self.last_detection: Detection | None = None
        self.history: list[tuple[float, float | None, str]] = []   # (t, signal, phase)：UI 小圖
        self.replog = RepLog()
        self.det_counts: dict[str, int] = {}
        self.safety_warnings = 0
        self._low: Missing | None = None                       # 棒式：上一次看清楚手肘時，身體沒有撐起來
        self.setup_skipped: dict | None = None                 # SK1：管理員跳過檢查時，當時沒過的項目
        self._carry: list[FsmEvent] = []                       # 在兩幀之間產生、要跟著下一幀記錄的事件
        self._shown: tuple[float, dict] | None = None          # 上一下的解說（C1；下一下開始就清掉）
        self._rep_detections: list[Detection] = []             # 上一下結束之後觸發的偵測器（explain 用）
        self.last_presc_cue: tuple[str, float] | None = None   # 疊圖：最近一次處方提示
        self._t_first: float | None = None
        self._t_last: float = 0.0
        self._tracking_lost_since: float | None = None

    def _make_control(self, s) -> SetController | None:
        """v4 A2：有設目標才有控制器；沒有時整條流程與自由練習相同。"""
        wrong = s.target_reps if self.is_hold else s.target_hold_s
        if wrong is not None:
            raise ValueError(f"{self.exercise} needs session."
                             f"{'target_hold_s' if self.is_hold else 'target_reps'}, not the other one")
        if self.is_hold:
            return None if s.target_hold_s is None else SetController(
                s.target_hold_s, "seconds", rules=self._overtime(s.target_hold_s, self.cfg.overtime.off_pose_s))
        return None if s.target_reps is None else SetController(
            s.target_reps, "reps", rules=self._overtime(s.target_reps, self.cfg.overtime.idle_s))

    def _overtime(self, target: float, idle_s: float) -> OvertimeRules | None:
        """BX1：達標之後可以繼續做。關閉時沒有規則，做到目標就結束。"""
        o = self.cfg.overtime
        if not self.cfg.features.overtime:
            return None
        most = min(target * o.max_factor, o.max_reps.get(self.exercise, target))
        return OvertimeRules(idle_s, o.stuck_s, o.bad_reps, o.warnings, max(target, most))

    # ─────────────── 查詢 ───────────────
    @property
    def signal_name(self) -> str:
        return self.hold_cfg.signal if self.is_hold else self.fsm_cfg.signal

    @property
    def phase(self) -> str:
        if self.state in ("prescribe", "turn"):
            return self.state.upper()
        return self.hold.phase.value if self.is_hold else self.fsm.phase.value

    @property
    def phase_label(self) -> str:
        if self.exercise == "leg_raise":
            return {"TOP": "REST", "DESCEND": "LIFT", "BOTTOM": "PEAK",
                    "ASCEND": "LOWER"}.get(self.phase, self.phase)
        if self.exercise == "jack":
            return {"TOP": "REST", "DESCEND": "OPEN", "BOTTOM": "PEAK",
                    "ASCEND": "CLOSE"}.get(self.phase, self.phase)
        return self.phase

    def can_diagnose(self, code: str) -> str:
        """偵測器用：以「凍結」的視角查合約。凍結前一律 off（架機時不說話）。"""
        if self.frozen is None:
            return "off"
        return self.vc.can_diagnose(self.exercise, code, self.frozen.phi, self.frozen.conf)

    def _in_position(self, st: FrameState) -> bool:
        return self._gate(st) is None

    def _gate(self, st: FrameState) -> Missing | None:
        """姿勢閘門：None = 通過。閘門要的關節看不到，與真的不在姿勢，是兩種原因。"""
        feat, band = ((self.hold_cfg.posture_feature, self.hold_cfg.posture_band) if self.is_hold
                      else (self.fsm_cfg.posture_feature, self.fsm_cfg.posture_band))
        if feat is None or band is None:
            return None
        v = st.feature(feat)
        if v is None:
            return st.why(feat)
        if band[0] <= v <= band[1]:
            return self._lifted(st) if self.is_hold else None
        return Missing("OUT_OF_POSITION", "trunk", v, band[0] if v < band[0] else band[1],
                       FEATURE_REGISTRY[feat].unit)

    def _lifted(self, st: FrameState) -> Missing | None:
        """棒式：身體真的撐起來了嗎。躺在地上時身體也是一直線，只能靠肩膀和手肘的高低差分辨。

        手肘被擋住的那幾幀沿用上一次的結果，不會因為閃一下就中斷。"""
        need = self.hold_cfg.min_lift
        if need is None:
            return None
        v = st.feature("shoulder_lift")
        if v is not None:
            self._low = None if v >= need else Missing("NOT_LIFTED", "trunk", v, need, "ratio")
        return self._low

    @property
    def nothing_counted(self) -> bool:
        """這一組還沒有任何成績：主角跟丟時可以放心重新鎖定，不會把別人的動作算進來。"""
        if self.state != "counting":
            return True
        if self.is_hold:
            return self.hold.total_s == 0
        return self.fsm.reps_attempted == 0 and not self.fsm.in_rep

    def skip_setup(self, t: float, st: FrameState) -> bool:
        """SK1：管理員跳過架機檢查，直接開始計數（由引擎執行緒在這一幀的 step 之前呼叫）。

        跳過的只有架機檢查：沒有骨架時回傳 False，請呼叫端留著請求。門檻與視角合約都不變，
        所以視角不對時偵測器會自動關閉。"""
        if self.state == "counting" or not st.pose_raw.ok:
            return False
        self.setup_skipped = {"state": self.state, "failed": [c.name for c in self.last_report.failing()]
                              if self.last_report is not None else [],
                              "knobs": self.presc.skip(t) if self.presc is not None else []}
        self._carry += [FsmEvent("setup_skipped", t, info=self.setup_skipped),
                        FsmEvent("phase", t, "SETUP_CHECK" if self.state == "setup" else self.phase, "COUNTING")]
        if self.setup_passed_at is None:
            self.setup_passed_at = t
        if st.view is not None:
            self.frozen = FrozenView(st.view.phi, st.view.conf, t)
        self.state = "counting"
        return True

    # ─────────────── 主迴圈 ───────────────
    def step(self, st: FrameState, roll_calib: float | None = None) -> SessionTick:
        t = st.raw.ts
        self._t_first = t if self._t_first is None else self._t_first
        self._t_last = t
        with PROF["setup"]:
            rep = self.validator.step(st, roll_calib)
        self.last_report = rep

        events, self._carry = self._carry, []
        cues: list[CueRequest] = []
        if self.state == "setup":
            if rep.ready:
                self.setup_passed_at = t
                if st.view is not None:
                    self.frozen = FrozenView(st.view.phi, st.view.conf, t)
                self._after_setup(t, events, cues)
        elif self.frozen is None and st.view is not None:
            self.frozen = FrozenView(st.view.phi, st.view.conf, t)   # setup 關閉時
            if self.presc is not None and self.presc.state == "IDLE":
                self._after_setup(t, events, cues)
        elif self.state == "prescribe":
            feats = {k.metric: st.feature(k.metric) for k in self.presc.setup_knobs}
            # 架機檢核任何一項沒過（例：使用者已經轉身、出框）→ 這一幀不量靜態旋鈕
            usable = st.pose_raw.ok and rep.all_pass
            in_pos = st.pose_raw.ok and self._in_position(st)   # 還站著 → 等，不量也不計時
            r = self.presc.step_setup(t, feats if usable else {}, st.kp_conf, in_pos)
            self._absorb(r, t, events, cues)
            if r.done:
                if self.turn_validator is not None:
                    self.state = "turn"
                    self.validator = self.turn_validator
                    events.append(FsmEvent("phase", t, "PRESCRIBE", "TURN"))
                    cues.append(CueRequest("cue_turn_lateral", "cognitive", "PRESCRIPTION", t,
                                           time.perf_counter()))
                else:
                    self.state = "counting"
                    events.append(FsmEvent("phase", t, "PRESCRIBE", "COUNTING"))
        elif self.state == "turn" and rep.ready:
            if st.view is not None:
                self.frozen = FrozenView(st.view.phi, st.view.conf, t)   # 計數擺位重新凍結
            self.state = "counting"
            events.append(FsmEvent("phase", t, "TURN", "COUNTING"))

        gate = self._gate(st) if st.pose_raw.ok else Missing(status=st.pose_raw.tracking_status or None)
        in_pos = gate is None
        signal = st.feature(self.signal_name) if st.pose_raw.ok else None
        why = st.why(self.signal_name) if signal is None else gate       # 看不到關節優先於姿勢不符
        gated = signal if in_pos else None

        prepared = {code: det.prepare(st.feature_l0(det.signal) if st.pose_raw.ok else None,
                                      self.phase) for code, det in self.detectors.items()}
        detections: list[Detection] = []
        if self.state == "counting":
            with PROF["detect"]:
                detections = self._detect(st, t, in_pos, prepared)
            with PROF["fsm"]:
                missing = not st.pose_raw.ok and bool(st.pose_raw.tracking_status)
                self._tracking_lost_since = (t if self._tracking_lost_since is None
                                             else self._tracking_lost_since) if missing else None
                max_gap = (self.hold_cfg if self.is_hold else self.fsm_cfg).max_gap_s
                interrupted = (missing and t - self._tracking_lost_since > max_gap)
                if self.is_hold:
                    events += (self.hold.interrupt_tracking(t) if interrupted
                               else self.hold.update(signal, t, in_pos, why))
                else:
                    if self.exercise == "burpee":
                        new = (self.fsm.interrupt_tracking(t, why) if interrupted
                               else self.fsm.update_frame(st, t))
                    else:
                        new = (self.fsm.interrupt_tracking(t, why) if interrupted
                               else self.fsm.update(gated, t, frozenset(d.code for d in detections), why))
                    self._rep_detections += detections
                    if self.fsm.in_rep:
                        self._shown = None
                    new = [self._explained(e) for e in new]
                    events += new
                    if self.presc is not None and not missing:
                        self._prescription_reps(st, t, new, events, cues)
                    if interrupted:
                        for dq in self._top.values():
                            dq.clear()
        for d in detections:
            events.append(FsmEvent("detection", t, info=d.as_dict()))
            self.det_counts[d.code] = self.det_counts.get(d.code, 0) + 1
            self.safety_warnings += d.level == "L0"
            self.last_detection = d
        cues = [CueRequest(d.cue, d.level, d.code, d.t_confirm, d.t_decided)
                for d in detections if d.cue] + cues           # L0 排在前面
        if self.control is not None and self.state == "counting":
            new, say = (self.control.update(t, self.hold.effective_s, busy=self.hold.phase is HoldPhase.HOLD,
                                            warnings=self.safety_warnings) if self.is_hold
                        else self.control.update(t, self.fsm.reps_valid, self.fsm.reps_attempted, self.fsm.in_rep,
                                                 self.safety_warnings))
            events += new
            cues += [CueRequest(c, "cognitive", TARGET_CODE, t, time.perf_counter()) for c in say]

        self.replog.feed(events)
        self.history.append((t, gated if not self.is_hold else signal, self.phase))
        horizon = self.cfg.ui.sparkline_s
        while self.history and t - self.history[0][0] > horizon:
            self.history.pop(0)

        if self.recorder is not None:
            with PROF["record"]:
                self.recorder.add(st.raw, st.pose_raw, [e.as_dict() for e in events])
        return SessionTick(self.state, rep, events, signal, self.frozen, detections, cues, in_pos,
                           st.pose_raw.tracking_status, why)

    def _explained(self, e: FsmEvent) -> FsmEvent:
        if e.kind != "rep" or e.rep is None:
            return e
        x = explain(e.rep, self.fsm_cfg, self._rep_detections)
        self._rep_detections = []
        d = x.as_dict()
        self._shown = (self._t_last, d)
        return replace(e, explain=d)

    def shown_explanation(self) -> tuple[float, dict] | None:
        """現在該顯示的解說：(已經顯示幾秒, explain)。時間是來源時間戳，所以重播時也一樣。"""
        if self._shown is None or not self.cfg.features.live_explain:
            return None
        t, d = self._shown
        age = self._t_last - t
        if not 0 <= age <= self.cfg.ui.explain_card_s or (d["valid"] and not self.cfg.ui.explain_margin):
            return None
        return age, d

    # ─────────────── v1：處方迴圈 ───────────────
    def _after_setup(self, t: float, events: list[FsmEvent], cues: list[CueRequest]) -> None:
        if self.presc is None:
            self.state = "counting"
            events.append(FsmEvent("phase", t, "SETUP_CHECK", "COUNTING"))
            return
        self.state = "prescribe"
        events.append(FsmEvent("phase", t, "SETUP_CHECK", "PRESCRIBE"))
        r = self.presc.start(t)
        self._absorb(r, t, events, cues)
        if r.done and self.turn_validator is None:      # 沒有靜態旋鈕 → 直接開始
            self.state = "counting"
            events.append(FsmEvent("phase", t, "PRESCRIBE", "COUNTING"))

    def _absorb(self, r, t: float, events: list[FsmEvent], cues: list[CueRequest]) -> None:
        for e in r.events:
            info = {k: v for k, v in e.items() if k not in ("kind", "t")}
            events.append(FsmEvent(e["kind"], e["t"], info=info))
            if e["kind"] in ("prescription_cue", "variation_mismatch") and e.get("cue"):
                self.last_presc_cue = (e["cue"], e["t"])
        now = time.perf_counter()
        for cue_id, level in r.cues:
            cues.append(CueRequest(cue_id, level, "PRESCRIPTION", t, now))

    def _prescription_reps(self, st: FrameState, t: float, new: list[FsmEvent],
                           events: list[FsmEvent], cues: list[CueRequest]) -> None:
        if self.fsm.phase.value == "TOP":
            for m, dq in self._top.items():
                v = st.feature(m)
                if v is not None:
                    dq.append(v)
        for e in new:
            if e.kind == "rep" and e.rep is not None:
                top = {m: (float(np.median(dq)) if dq else None) for m, dq in self._top.items()}
                for dq in self._top.values():
                    dq.clear()
                self._absorb(self.presc.on_rep(t, e.rep, top), t, events, cues)

    def _detect(self, st: FrameState, t: float, in_pos: bool,
                prepared: dict[str, float | None]) -> list[Detection]:
        out = []
        if self.is_hold:
            default_ok = in_pos and self.hold.phase in (HoldPhase.HOLD, HoldPhase.BROKEN)
            cur = self.hold.phase.value
        else:
            default_ok = in_pos and self.fsm.phase.value in ("DESCEND", "BOTTOM", "ASCEND")
            cur = self.fsm.phase.value
        for code, det in self.detectors.items():
            phase_ok = (in_pos and cur in det.cfg.phases) if det.cfg.phases else default_ok
            d = det.step(prepared.get(code), t, phase_ok=phase_ok,
                         view_mode=self.can_diagnose(code), kp_conf=st.kp_conf)
            if d is not None:
                out.append(d)
        return out

    @property
    def t_last(self) -> float:
        return self._t_last

    def summary(self) -> SessionSummary:
        if self.is_hold:
            self.hold.finish(self._t_last)
            hold = self.hold.summary().as_dict()
            valid = attempted = 0
        else:
            hold = None
            valid, attempted = self.fsm.reps_valid, self.fsm.reps_attempted
        return SessionSummary(
            exercise=self.exercise, reps_valid=valid, reps_attempted=attempted,
            reps=list(self.replog.reps), invalid_reasons=self.replog.reasons(),
            setup_passed_at=self.setup_passed_at,
            frozen_view=None if self.frozen is None else self.frozen.__dict__.copy(),
            duration_s=(self._t_last - self._t_first) if self._t_first is not None else 0.0,
            hold=hold, detections=dict(self.det_counts),
            variation=None if self.spec is None else self.spec.id,
            prescription=None if self.presc is None else self.presc.summary())
