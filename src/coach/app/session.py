"""一組訓練的流程（W2 版；W5 T5.2 擴充成完整的「校準→架機→組→結算」）。

    setup     架機檢核器逐項檢查；全部通過並維持 hold_s → 凍結視角 → counting
    counting  RepFSM 計數（主訊號取自特徵層）；架機檢核仍在背景跑，只顯示警告不擋計數
    done      呼叫 finish()：收尾錄檔、回傳摘要

★ 視角在進入 counting 的那一刻「凍結」（docs/NEEDS_FROM_YOU.md ⑫）：
  深蹲底部正是兩種方位角估計法都最不可靠的時刻，不應該每一下都重新判斷視角合約。
  can_diagnose() 一律用凍結的視角；即時視角只拿來在 UI 上提示「鏡頭好像被碰歪了」。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from coach.app.pipeline import FrameState
from coach.core.config import AppCfg
from coach.core.profiler import PROF
from coach.engine.fsm import FsmEvent, RepFSM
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


@dataclass
class SessionTick:
    state: str
    setup: SetupReport | None
    events: list[FsmEvent]
    signal: float | None
    frozen_view: FrozenView | None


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

    def as_dict(self) -> dict:
        return self.__dict__.copy()


class SetSession:
    def __init__(self, cfg: AppCfg, view_contract: ViewContract | None = None, recorder=None):
        ex = cfg.session.exercise
        if ex is None:
            raise ValueError("session.exercise is not set (use --exercise squat)")
        if ex not in cfg.engine.fsm:
            raise ValueError(f"no engine.fsm config for exercise '{ex}' "
                             f"(available: {sorted(cfg.engine.fsm)})")
        self.cfg = cfg
        self.exercise = ex
        self.fsm_cfg = cfg.engine.fsm[ex]
        self.fsm = RepFSM(self.fsm_cfg)
        self.vc = view_contract or ViewContract.load()
        self.validator = SetupValidator(cfg.setup, ex, cfg.session.view,
                                        cfg.filtering.min_visibility)
        self.recorder = recorder
        self.state = "setup" if cfg.setup.enabled else "counting"
        self.frozen: FrozenView | None = None
        self.setup_passed_at: float | None = None
        self.last_report: SetupReport | None = None
        self.history: list[tuple[float, float | None, str]] = []   # (t, signal, phase)：UI 小圖
        self.replog = RepLog()
        self._t_first: float | None = None
        self._t_last: float = 0.0

    def can_diagnose(self, code: str) -> str:
        """W4 偵測器用：以「凍結」的視角查合約。"""
        if self.frozen is None:
            return "off"
        return self.vc.can_diagnose(self.exercise, code, self.frozen.phi, self.frozen.conf)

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

        signal = st.feature(self.fsm_cfg.signal) if st.pose_raw.ok else None
        if self.state == "counting":
            with PROF["fsm"]:
                events += self.fsm.update(signal, t, frozenset())   # W4：偵測器的違規碼放這裡
        self.replog.feed(events)
        self.history.append((t, signal, self.fsm.phase.value))
        horizon = self.cfg.ui.sparkline_s
        while self.history and t - self.history[0][0] > horizon:
            self.history.pop(0)

        if self.recorder is not None:
            with PROF["record"]:
                self.recorder.add(st.raw, st.pose_raw, [e.as_dict() for e in events])
        return SessionTick(self.state, rep, events, signal, self.frozen)

    def summary(self) -> SessionSummary:
        return SessionSummary(
            exercise=self.exercise, reps_valid=self.fsm.reps_valid,
            reps_attempted=self.fsm.reps_attempted, reps=list(self.replog.reps),
            invalid_reasons=self.replog.reasons(),
            setup_passed_at=self.setup_passed_at,
            frozen_view=None if self.frozen is None else self.frozen.__dict__.copy(),
            duration_s=(self._t_last - self._t_first) if self._t_first is not None else 0.0)
