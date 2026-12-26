"""次數計數的有限狀態機 RepFSM（T2.2；04 §8）。

純函數式：輸入 (signal, t, violations)，輸出事件列表；不做 I/O、不播音、不碰 UI。
所以能用合成訊號做單元測試（tests/test_fsm.py），也能在錄檔上確定性重跑（Replay-first）。

相位：SETUP → TOP → DESCEND → BOTTOM → ASCEND → TOP …
    SETUP   ：還沒看到「站直/撐直」——訊號 ≥ top_enter 持續 min_dwell_s 才進 TOP
    TOP     ：訊號 < descend_enter 持續 min_dwell_s → DESCEND（一下開始）
    DESCEND ：≤ bottom_enter → BOTTOM；若沒到底就回到 ≥ top_enter（持續）→ 半程（HALF_REP）
    BOTTOM  ：≥ bottom_exit → ASCEND（遲滯 = bottom_exit − bottom_enter）
    ASCEND  ：≥ top_enter（持續）→ 結算這一下；又掉回 ≤ bottom_enter → 回 BOTTOM（同一下）

四個不可省略的設計（計畫 T2.2）：遲滯、最小停留、ROM 閘門、違規旗標。

相對計畫書 04 §8.1 範例程式的修正（理由見 docs/NEEDS_FROM_YOU_v2.md §3）：
1. 範例的 SETUP 永遠不會離開（沒有 SETUP→TOP 的轉移）。
2. 範例引用了未定義的 t_rep_start、_reset_rep、hyst。
3. 範例的違規集合從未清空：上一下（甚至開始前）的違規會污染下一下。這裡只累積「這一下之內」的違規。
4. 時間定義：計畫書用「越過 descend_enter → 越過 bottom_enter」當離心時間，
   在正常 2.5 秒一下的深蹲只量到約 0.49 秒，會讓預設 min_ecc_s=0.5 把正常動作判成 BOUNCING。
   這裡改成生理上的定義：
     離心 ecc   = 最後一次在頂端（≥ top_enter）→ 訊號最低點
     底部 pause = 訊號停留在「最低點 + pause_band_deg」以內的時間
     向心 con   = 最低點 → 回到 ≥ top_enter
5. 訊號為 None（關鍵點不可信）時不轉移；一下之中缺訊號超過 max_gap_s → 結束這一下並回到 SETUP。
   原因碼看缺訊號的理由：看不到 → LOST_TRACKING；姿勢條件不符 → 那個條件的代碼（v4 X1）。
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from enum import StrEnum

import numpy as np

from coach.features.core import LOST_TRACKING, Missing


class Phase(StrEnum):
    SETUP = "SETUP"
    TOP = "TOP"
    DESCEND = "DESCEND"
    BOTTOM = "BOTTOM"
    ASCEND = "ASCEND"


IN_REP = (Phase.DESCEND, Phase.BOTTOM, Phase.ASCEND)


@dataclass(frozen=True)
class RepResult:
    index: int                      # 第幾次嘗試（從 1 開始）
    valid: bool
    reasons: tuple[str, ...]        # 無效原因：HALF_REP / BOUNCING / TOO_FAST / LOST_TRACKING / POSTURE_CODES / TIMEOUT / <違規碼>
    t_start: float
    t_end: float
    t_min: float
    rom_min: float                  # 這一下的訊號最小值（深蹲 = 最深膝角）
    rom_max: float
    ecc_s: float
    pause_s: float
    con_s: float
    violations: tuple[str, ...] = ()
    cause: Missing | None = None    # 訊號中斷而結束：是什麼造成的（給 explain.py，不寫進 rep）
    stage: str | None = None        # 波比跳：在哪個階段結束（同上）

    def as_dict(self) -> dict:
        return {k: (list(v) if isinstance(v, tuple) else v) for k, v in self.__dict__.items()
                if k not in ("cause", "stage")}


@dataclass(frozen=True)
class FsmEvent:
    kind: str                       # "phase" | "rep" | "hold_break"（W3）| "detection"（W3）
    t: float
    phase_from: str = ""
    phase_to: str = ""
    rep: RepResult | None = None
    info: dict | None = None        # 其他事件的內容（中斷原因、偵測結果…）
    explain: dict | None = None     # rep 事件：為什麼算／不算（engine/explain.py；SetSession 填入）

    def as_dict(self) -> dict:
        d = {"kind": self.kind, "t": round(self.t, 4)}
        if self.kind == "phase":
            d |= {"from": self.phase_from, "to": self.phase_to}
        if self.rep is not None:
            d["rep"] = self.rep.as_dict()
        if self.info is not None:
            d["info"] = self.info
        if self.explain is not None:
            d["explain"] = self.explain
        return d


class GapLog:
    """沒有可用訊號的這段時間，是什麼造成的。

    一段中斷裡可能混著幾種原因，取佔時間最多的；追蹤與姿勢一樣多時算追蹤。每個原因算到下一幀為止，
    所以中間完全沒有幀的時間（手機斷線）算在前一個狀態上：剛才還有訊號 → 沒有資料 → 追蹤中斷。
    """

    def __init__(self):
        self.clear()

    def clear(self) -> None:
        self._t: float | None = None
        self._now = Missing()
        self._parts: list[tuple[float, Missing]] = []

    def seen(self, t: float) -> None:
        self.clear()
        self._t = t

    def add(self, t: float, why: Missing | None) -> None:
        why = replace(why or Missing(), t=t)
        if self._t is not None:
            self._parts.append((t - self._t, self._now))
        self._t, self._now = t, why

    def cause(self) -> Missing:
        lost = [p for p in self._parts if p[1].tracking]
        posture = [p for p in self._parts if not p[1].tracking]
        group = posture if sum(p[0] for p in posture) > sum(p[0] for p in lost) else lost
        total: dict[tuple, float] = {}
        for dt, m in group:
            total[m.code, m.joint] = total.get((m.code, m.joint), 0.0) + dt
        if not total:
            return self._now if self._now.tracking else Missing(t=self._t)
        top = max(total, key=total.get)
        same = [m for _, m in group if (m.code, m.joint) == top]
        same.sort(key=lambda m: m.measured if m.measured is not None else 0.0)
        return same[len(same) // 2]                     # 中位數那一幀：不被單幀雜訊帶走


@dataclass
class _Rep:
    t_start: float
    trace: list[tuple[float, float]] = field(default_factory=list)
    violations: set[str] = field(default_factory=set)
    reached_bottom: bool = False


class RepFSM:
    def __init__(self, cfg, pause_band_deg: float = 5.0, concentric_first: bool = False):
        self.cfg = cfg
        self.pause_band = pause_band_deg
        self.concentric_first = concentric_first
        self.reset()

    def reset(self) -> None:
        self.phase = Phase.SETUP
        self.reps_valid = 0
        self.reps_attempted = 0
        self.last_rep: RepResult | None = None
        self._rep: _Rep | None = None
        self._pending: dict[str, float] = {}      # 條件 → 首次成立的時間（最小停留）
        self._t_top_last: float | None = None     # 最後一次訊號 ≥ top_enter 的時間
        self._t_last_signal: float | None = None
        self._gap = GapLog()

    @property
    def in_rep(self) -> bool:
        return self._rep is not None

    # ─────────────── 小工具 ───────────────
    def _held(self, key: str, cond: bool, t: float) -> float | None:
        """cond 連續成立 ≥ min_dwell_s 時回傳「首次成立的時間」，否則 None。"""
        if not cond:
            self._pending.pop(key, None)
            return None
        t0 = self._pending.setdefault(key, t)
        return t0 if t - t0 >= self.cfg.min_dwell_s else None

    def _go(self, to: Phase, t: float, ev: list[FsmEvent]) -> None:
        if to is not self.phase:
            ev.append(FsmEvent("phase", t, self.phase.value, to.value))
            self.phase = to
            self._pending.clear()

    def _close(self, t_end: float, extra: list[str], ev: list[FsmEvent],
               cause: Missing | None = None) -> None:
        r = self._rep
        assert r is not None
        self.reps_attempted += 1
        tr = np.asarray(r.trace) if r.trace else np.zeros((1, 2))
        ts, ss = tr[:, 0], tr[:, 1]
        k = int(np.argmin(ss))
        t_min, s_min = float(ts[k]), float(ss[k])
        near = ss <= s_min + self.pause_band
        lo = k
        while lo > 0 and near[lo - 1]:
            lo -= 1
        hi = k
        while hi < len(ss) - 1 and near[hi + 1]:
            hi += 1
        pause = float(ts[hi] - ts[lo])
        ecc = t_min - r.t_start
        con = t_end - t_min
        if self.concentric_first:
            ecc, con = con, ecc
        reasons = list(extra)
        if not reasons:
            if not r.reached_bottom:
                reasons.append("HALF_REP")            # 半程時節奏判定沒有意義，不疊加
            else:
                if ecc < self.cfg.min_ecc_s:
                    reasons.append("BOUNCING")
                if con < self.cfg.min_con_s:
                    reasons.append("TOO_FAST")
        reasons += sorted(r.violations)
        res = RepResult(index=self.reps_attempted, valid=not reasons, reasons=tuple(reasons),
                        t_start=r.t_start, t_end=t_end, t_min=t_min, rom_min=s_min,
                        rom_max=float(ss.max()), ecc_s=ecc, pause_s=pause, con_s=con,
                        violations=tuple(sorted(r.violations)), cause=cause)
        if res.valid:
            self.reps_valid += 1
        self.last_rep = res
        self._rep = None
        ev.append(FsmEvent("rep", t_end, rep=res))

    def interrupt_tracking(self, t: float, why: Missing | None = None) -> list[FsmEvent]:
        """Abort an unobservable rep and retain all completed counts."""
        events: list[FsmEvent] = []
        if self._rep is not None:
            self._close(t, [LOST_TRACKING], events, replace(why or Missing(), t=t))
        self._go(Phase.SETUP, t, events)
        self._pending.clear()
        self._t_top_last = None
        self._t_last_signal = None
        self._gap.clear()
        return events

    # ─────────────── 主更新 ───────────────
    def update(self, s: float | None, t: float, violations: set[str] | frozenset = frozenset(),
               why: Missing | None = None) -> list[FsmEvent]:
        """s = None 代表「這一幀不知道」：關鍵點不可信，或姿勢條件不符（W3，見 FsmCfg.posture_*）。
        why 說明是哪一種；沒給就當成看不到。它只決定原因碼，不影響何時結束這一下。"""
        c, ev = self.cfg, []

        if s is None or not np.isfinite(s):
            self._pending.clear()
            self._gap.add(t, why)
            if self.phase in IN_REP and self._t_last_signal is not None \
                    and t - self._t_last_signal > c.max_gap_s:
                cause = self._gap.cause()
                self._close(t, [cause.code], ev, cause)
                self._go(Phase.SETUP, t, ev)
            return ev
        self._t_last_signal = t
        self._gap.seen(t)

        if self._rep is not None:
            self._rep.trace.append((t, s))
            self._rep.violations |= set(violations)
            if t - self._rep.t_start > c.max_rep_s:
                self._close(t, ["TIMEOUT"], ev)
                self._go(Phase.SETUP, t, ev)
                return ev

        if self.phase is Phase.SETUP:
            if self._held("top", s >= c.top_enter, t) is not None:
                self._t_top_last = t
                self._go(Phase.TOP, t, ev)

        elif self.phase is Phase.TOP:
            if s >= c.top_enter:
                self._t_top_last = t
            t0 = self._held("down", s < c.descend_enter, t)
            if t0 is not None:
                start = self._t_top_last if self._t_top_last is not None else t0
                self._rep = _Rep(t_start=start)
                # 把「已經開始往下」的這段也放進軌跡，最低點與時間才算得準
                self._rep.trace.append((t, s))
                self._rep.violations |= set(violations)
                self._go(Phase.DESCEND, t, ev)

        elif self.phase is Phase.DESCEND:
            if s <= c.bottom_enter:
                self._rep.reached_bottom = True
                self._go(Phase.BOTTOM, t, ev)
            else:
                t0 = self._held("back_top", s >= c.top_enter, t)
                if t0 is not None:                     # 中途折返 → 半程
                    self._close(t0, [], ev)
                    self._t_top_last = t
                    self._go(Phase.TOP, t, ev)

        elif self.phase is Phase.BOTTOM:
            if s >= c.bottom_exit:
                self._go(Phase.ASCEND, t, ev)

        elif self.phase is Phase.ASCEND:
            if s <= c.bottom_enter:
                self._go(Phase.BOTTOM, t, ev)          # 二次下沉：仍是同一下
            else:
                t0 = self._held("top", s >= c.top_enter, t)
                if t0 is not None:
                    self._close(t0, [], ev)
                    self._t_top_last = t
                    self._go(Phase.TOP, t, ev)
        return ev
