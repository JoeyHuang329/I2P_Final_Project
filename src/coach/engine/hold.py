"""等長動作（棒式）的狀態機 HoldFSM（T3.2）。

棒式不計次數，計「有效張力時間」：身體線在合格帶內的時間。與 RepFSM 一樣純函數式——
輸入 (signal, t, in_position)，輸出事件列表；不做 I/O，所以能用合成訊號做單元測試、能在錄檔上重跑。

相位：
    SETUP   還沒進入（或已離開）棒式姿勢。訊號在合格帶內且在姿勢中，持續 enter_s → HOLD
    HOLD    計時中。超出合格帶持續 break_confirm_s → BROKEN（原因 SAG / PIKE）
            訊號消失超過 max_gap_s → BROKEN（LOST_TRACKING）
    BROKEN  姿勢跑掉。回到合格帶持續 resume_confirm_s → HOLD
    離開姿勢（例如站起來、跪下）持續 break_confirm_s → SETUP（OUT_OF_POSITION；這一組暫停）
            判斷姿勢要用的關節看不到時也會暫停，但原因記 LOST_TRACKING（v4 X1）

計時規則（不對稱遲滯，偏向嚴格）：
* total_s     ：HOLD 或 BROKEN（且在姿勢中）的時間——「您撐了多久」
* effective_s ：HOLD 且訊號在合格帶內的時間——「其中合格的有多久」
* 超出合格帶、但還沒滿 break_confirm_s 的短暫偏離，不計入有效時間（嚴格）；
  它也不算一次中斷（寬容）。中斷次數只算真的確認的 BROKEN。
* 從 BROKEN 回到 HOLD 的 resume_confirm_s 等待期間不計入有效時間。

為什麼主訊號是 body_line_deg 而不是 hip_angle：三點內角最大 180°，第二版計畫的 172–186° 無法表示，
也分不出塌腰（髖往下）與翹臀（髖往上）。body_line_deg 有正負號：+ = 塌腰、− = 翹臀。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum

import numpy as np

from coach.engine.fsm import FsmEvent, GapLog
from coach.features.core import Missing


class HoldPhase(StrEnum):
    SETUP = "SETUP"
    HOLD = "HOLD"
    BROKEN = "BROKEN"


@dataclass
class HoldBreak:
    index: int
    reason: str                     # SAG | PIKE | LOST_TRACKING | OUT_OF_POSITION
    t_start: float
    t_end: float | None = None
    peak: float | None = None       # 這次中斷中訊號最偏離的值（度）

    def as_dict(self) -> dict:
        return dict(self.__dict__)


@dataclass
class HoldSummary:
    total_s: float = 0.0
    effective_s: float = 0.0
    breaks: list[dict] = field(default_factory=list)

    @property
    def effective_ratio(self) -> float:
        return self.effective_s / self.total_s if self.total_s > 0 else 0.0

    def reasons(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for b in self.breaks:
            out[b["reason"]] = out.get(b["reason"], 0) + 1
        return out

    def as_dict(self) -> dict:
        return {"total_s": round(self.total_s, 3), "effective_s": round(self.effective_s, 3),
                "effective_ratio": round(self.effective_ratio, 3), "n_breaks": len(self.breaks),
                "break_reasons": self.reasons(), "breaks": self.breaks}


class HoldFSM:
    def __init__(self, cfg):
        self.cfg = cfg
        self.reset()

    def reset(self) -> None:
        self.phase = HoldPhase.SETUP
        self.total_s = 0.0
        self.effective_s = 0.0
        self.breaks: list[HoldBreak] = []
        self._t_prev: float | None = None
        self._t_last_signal: float | None = None
        self._pending: dict[str, float] = {}
        self._open_break: HoldBreak | None = None
        self._gap = GapLog()                    # 不在姿勢的這段時間：真的離開，還是閘門要的關節看不到

    # ─────────────── 小工具 ───────────────
    def _held(self, key: str, cond: bool, t: float, need_s: float) -> float | None:
        if not cond:
            self._pending.pop(key, None)
            return None
        t0 = self._pending.setdefault(key, t)
        return t0 if t - t0 >= need_s else None

    def _go(self, to: HoldPhase, t: float, ev: list[FsmEvent], info: dict | None = None) -> None:
        if to is not self.phase:
            ev.append(FsmEvent("phase", t, self.phase.value, to.value, info=info))
            self.phase = to
            self._pending.clear()

    def _open(self, reason: str, t: float, ev: list[FsmEvent], value: float | None) -> None:
        b = HoldBreak(index=len(self.breaks) + 1, reason=reason, t_start=t, peak=value)
        self.breaks.append(b)
        self._open_break = b
        ev.append(FsmEvent("hold_break", t, info=b.as_dict()))

    def _close_break(self, t: float) -> None:
        if self._open_break is not None:
            self._open_break.t_end = t
            self._open_break = None

    def _in_band(self, s: float) -> bool:
        lo, hi = self.cfg.band
        return lo <= s <= hi

    def _reason(self, s: float) -> str:
        return "SAG" if s > self.cfg.band[1] else "PIKE"

    def interrupt_tracking(self, t: float) -> list[FsmEvent]:
        """Do not accrue time during a subject-lock interruption."""
        events: list[FsmEvent] = []
        if self.phase is HoldPhase.HOLD:
            self._open("LOST_TRACKING", self._t_last_signal or t, events, None)
            self._go(HoldPhase.BROKEN, t, events, {"reason": "LOST_TRACKING"})
        self._pending.clear()
        self._t_prev = t
        self._t_last_signal = None
        return events

    # ─────────────── 主更新 ───────────────
    def update(self, s: float | None, t: float, in_position: bool = True,
               why: Missing | None = None) -> list[FsmEvent]:
        """why：不在姿勢時的原因；沒給就當成離開姿勢。只決定中斷原因，不影響計時。"""
        c, ev = self.cfg, []
        dt = 0.0 if self._t_prev is None else max(0.0, min(t - self._t_prev, c.max_gap_s))
        self._t_prev = t
        valid = s is not None and bool(np.isfinite(s))

        # ── 計時（用「上一幀到這一幀」的時間，歸屬於目前相位）──
        if self.phase in (HoldPhase.HOLD, HoldPhase.BROKEN) and in_position and valid:
            self.total_s += dt
            if self.phase is HoldPhase.HOLD and self._in_band(s) and "out" not in self._pending:
                self.effective_s += dt

        if valid and in_position:
            self._gap.seen(t)
        else:
            self._gap.add(t, why if why is not None or not valid else Missing("OUT_OF_POSITION"))

        if not valid:
            self._pending.pop("enter", None)
            self._pending.pop("resume", None)
            if self.phase is HoldPhase.HOLD and self._t_last_signal is not None \
                    and t - self._t_last_signal > c.max_gap_s:
                self._open("LOST_TRACKING", self._t_last_signal, ev, None)
                self._go(HoldPhase.BROKEN, t, ev, {"reason": "LOST_TRACKING"})
            return ev
        self._t_last_signal = t

        # ── 離開姿勢（站起來、跪下）──
        if self.phase is not HoldPhase.SETUP:
            if self._held("out_of_pos", not in_position, t, c.break_confirm_s) is not None:
                reason = self._gap.cause().code
                if self.phase is HoldPhase.HOLD:
                    self._open(reason, t, ev, None)
                self._close_break(t)
                self._go(HoldPhase.SETUP, t, ev, {"reason": reason})
                return ev
            if not in_position:
                return ev

        if self.phase is HoldPhase.SETUP:
            if self._held("enter", in_position and self._in_band(s), t, c.enter_s) is not None:
                self._go(HoldPhase.HOLD, t, ev)

        elif self.phase is HoldPhase.HOLD:
            t0 = self._held("out", not self._in_band(s), t, c.break_confirm_s)
            if t0 is not None:
                self._open(self._reason(s), t0, ev, s)
                self._go(HoldPhase.BROKEN, t, ev, {"reason": self._reason(s)})

        elif self.phase is HoldPhase.BROKEN:
            b = self._open_break
            if b is not None and b.peak is not None and not self._in_band(s) \
                    and abs(s) > abs(b.peak):
                b.peak = s
            if self._held("resume", self._in_band(s), t, c.resume_confirm_s) is not None:
                self._close_break(t)
                self._go(HoldPhase.HOLD, t, ev)
        return ev

    def finish(self, t: float) -> None:
        self._close_break(t)

    def summary(self) -> HoldSummary:
        return HoldSummary(self.total_s, self.effective_s, [b.as_dict() for b in self.breaks])
