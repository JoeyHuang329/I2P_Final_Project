"""一組訓練的流程（W2 起；W3 加入棒式 HoldFSM、姿勢閘門、L0 偵測器與提示請求；W5 擴充成完整流程）。

    setup     架機檢核器逐項檢查；全部通過並維持 hold_s → 凍結視角 → counting
    counting  次數型動作（深蹲、伏地挺身）跑 RepFSM；等長動作（棒式）跑 HoldFSM
              偵測器（W3：PL_SAG）在同一幀判定，結果變成「提示請求」交給 app 層播音
    done      summary()：回傳摘要（錄檔由 live.py 收尾）

★ 視角在進入 counting 的那一刻「凍結」：can_diagnose() 一律用凍結的視角。
★ 這個類別不播音、不畫圖：它回傳 SessionTick（含 cues），由 app/live.py 交給音訊與疊圖。
  所以在錄檔上重播時，次數、計時、偵測結果都能確定性地重現。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from coach.app.pipeline import FrameState
from coach.core.config import AppCfg
from coach.core.profiler import PROF
from coach.engine.detectors import Detection, build_detectors
from coach.engine.fsm import FsmEvent, RepFSM
from coach.engine.hold import HoldFSM, HoldPhase
from coach.engine.setup_check import SetupReport, SetupValidator
from coach.engine.view_contract import ViewContract


class RepLog:
    """收集 rep 事件做摘要（與 SetSession 分開，讓 summary 不依賴 recorder）。"""

    def __init__(self):
        self.reps: list[dict] = []

    def feed(self, events: list[FsmEvent]) -> None:
        for e in events:
            if e.kind == "rep" and e.rep is not None:
                self.reps.append(e.rep.as_dict())

    def reasons(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for r in self.reps:
            for x in r["reasons"]:
                out[x] = out.get(x, 0) + 1
        return out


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

    def as_dict(self) -> dict:
        return self.__dict__.copy()


class SetSession:
    def __init__(self, cfg: AppCfg, view_contract: ViewContract | None = None, recorder=None):
        ex = cfg.session.exercise
        if ex is None:
            raise ValueError("session.exercise is not set (use --exercise squat)")
        self.cfg = cfg
        self.exercise = ex
        self.fsm_cfg = cfg.engine.fsm.get(ex)
        self.hold_cfg = cfg.engine.hold.get(ex)
        if self.fsm_cfg is None and self.hold_cfg is None:
            raise ValueError(f"no engine.fsm or engine.hold config for exercise '{ex}' "
                             f"(fsm: {sorted(cfg.engine.fsm)}, hold: {sorted(cfg.engine.hold)})")
        self.is_hold = self.hold_cfg is not None
        self.fsm = RepFSM(self.fsm_cfg) if not self.is_hold else None
        self.hold = HoldFSM(self.hold_cfg) if self.is_hold else None
        self.vc = view_contract or ViewContract.load()
        self.validator = SetupValidator(cfg.setup, ex, cfg.session.view,
                                        cfg.filtering.min_visibility,
                                        cfg.perception.tier1.num_poses)
        self.detectors = build_detectors(cfg.engine, ex)
        self.recorder = recorder
        self.state = "setup" if cfg.setup.enabled else "counting"
        self.frozen: FrozenView | None = None
        self.setup_passed_at: float | None = None
        self.last_report: SetupReport | None = None
        self.last_detection: Detection | None = None
        self.history: list[tuple[float, float | None, str]] = []   # (t, signal, phase)：UI 小圖
        self.replog = RepLog()
        self.det_counts: dict[str, int] = {}
        self._t_first: float | None = None
        self._t_last: float = 0.0

    # ─────────────── 查詢 ───────────────
    @property
    def signal_name(self) -> str:
        return self.hold_cfg.signal if self.is_hold else self.fsm_cfg.signal

    @property
    def phase(self) -> str:
        return self.hold.phase.value if self.is_hold else self.fsm.phase.value

    def can_diagnose(self, code: str) -> str:
        """偵測器用：以「凍結」的視角查合約。凍結前一律 off（架機時不說話）。"""
        if self.frozen is None:
            return "off"
        return self.vc.can_diagnose(self.exercise, code, self.frozen.phi, self.frozen.conf)

    def _in_position(self, st: FrameState) -> bool:
        feat, band = ((self.hold_cfg.posture_feature, self.hold_cfg.posture_band) if self.is_hold
                      else (self.fsm_cfg.posture_feature, self.fsm_cfg.posture_band))
        if feat is None or band is None:
            return True
        v = st.feature(feat)
        return v is not None and band[0] <= v <= band[1]

    # ─────────────── 主迴圈 ───────────────
    def step(self, st: FrameState, roll_calib: float | None = None) -> SessionTick:
        t = st.raw.ts
        self._t_first = t if self._t_first is None else self._t_first
        self._t_last = t
        with PROF["setup"]:
            rep = self.validator.step(st, roll_calib)
        self.last_report = rep

        events: list[FsmEvent] = []
        if self.state == "setup":
            if rep.ready:
                self.state = "counting"
                self.setup_passed_at = t
                if st.view is not None:
                    self.frozen = FrozenView(st.view.phi, st.view.conf, t)
                events.append(FsmEvent("phase", t, "SETUP_CHECK", "COUNTING"))
        elif self.frozen is None and st.view is not None:
            self.frozen = FrozenView(st.view.phi, st.view.conf, t)   # setup 關閉時

        in_pos = self._in_position(st) if st.pose_raw.ok else False
        signal = st.feature(self.signal_name) if st.pose_raw.ok else None
        gated = signal if in_pos else None

        detections: list[Detection] = []
        if self.state == "counting":
            with PROF["detect"]:
                detections = self._detect(st, t, in_pos)
            with PROF["fsm"]:
                if self.is_hold:
                    events += self.hold.update(signal, t, in_pos)
                else:
                    events += self.fsm.update(gated, t, frozenset(d.code for d in detections))
        for d in detections:
            events.append(FsmEvent("detection", t, info=d.as_dict()))
            self.det_counts[d.code] = self.det_counts.get(d.code, 0) + 1
            self.last_detection = d
        cues = [CueRequest(d.cue, d.level, d.code, d.t_confirm, d.t_decided)
                for d in detections if d.cue]

        self.replog.feed(events)
        self.history.append((t, gated if not self.is_hold else signal, self.phase))
        horizon = self.cfg.ui.sparkline_s
        while self.history and t - self.history[0][0] > horizon:
            self.history.pop(0)

        if self.recorder is not None:
            with PROF["record"]:
                self.recorder.add(st.raw, st.pose_raw, [e.as_dict() for e in events])
        return SessionTick(self.state, rep, events, signal, self.frozen, detections, cues, in_pos)

    def _detect(self, st: FrameState, t: float, in_pos: bool) -> list[Detection]:
        out = []
        if self.is_hold:
            phase_ok = in_pos and self.hold.phase in (HoldPhase.HOLD, HoldPhase.BROKEN)
        else:
            phase_ok = in_pos and self.fsm.phase.value in ("DESCEND", "BOTTOM", "ASCEND")
        for code, det in self.detectors.items():
            d = det.step(st.feature_l0(det.signal), t, phase_ok=phase_ok,
                         view_mode=self.can_diagnose(code), kp_conf=st.kp_conf)
            if d is not None:
                out.append(d)
        return out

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
            hold=hold, detections=dict(self.det_counts))
