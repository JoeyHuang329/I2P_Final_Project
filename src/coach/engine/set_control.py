"""一組的目標（v4 A2；docs/v4/E05 §2.1）與達標後繼續做（BX1；docs/v4/E13 §2）。

純邏輯：輸入時間與「目前算數的量」（有效下數，或棒式的有效秒數），輸出事件與提示。
計數規則不在這裡：半程、彈震等本來就不會增加有效下數，所以也不會讓目標變近。

    target ──達標──► done                                      沒有 rules（features.overtime 關）：和 A2 相同
    target ──達標──► waiting ──開始新的一下──► overtime ──► done    有 rules
                        └────這麼久沒有動作────────────────────► done

真正結束這一組的是 EngineService：看到 finished_at 之後等語音播完。done 之後這裡就不再說話。
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from coach.engine.fsm import FsmEvent

COUNTDOWN = {3: "cue_count_3", 2: "cue_count_2", 1: "cue_count_1"}
HOLD_NOTICE_S = 5               # 棒式：剩這麼多秒時提醒一次（目標至少要兩倍長才提醒）
HOLD_MORE_S = 1.0               # 棒式：超過目標這麼多秒才算「繼續做」
CODE = "TARGET"                 # CueRequest.code；音訊佇列用它認出「可以讓給安全提示」的句子


@dataclass(frozen=True)
class OvertimeRules:
    """什麼時候結束超標模式。數值來自 config 的 overtime 區塊。"""

    idle_s: float               # 這麼久沒有開始新的一下（棒式：沒有撐在合格姿勢）
    stuck_s: float              # 停在一下的中間這麼久 = 已經不做了
    bad_reps: int               # 連續無效
    warnings: int               # 安全警示累計
    limit: float                # 有效量的上限


@dataclass
class SetController:
    target: float
    unit: str                                   # "reps" | "seconds"
    done: float = 0.0
    reached_at: float | None = None
    rules: OvertimeRules | None = None
    finished_at: float | None = None
    end: str | None = None                      # 為什麼結束：target | idle | bad_reps | limit | warnings
    at_reach: int = 0                           # 達標時的嘗試次數：之後的都算超標階段
    going_on: bool = False
    _said: int | None = None                    # 上一次報的剩餘量
    _active: float = 0.0                        # 最近一次有動作的時間
    _rep_since: float | None = None             # 目前這一下是什麼時候開始的
    _attempted: int = 0
    _streak: int = 0
    _warned: int = 0

    @property
    def left(self) -> int:
        return max(0, math.ceil(self.target - self.done - 1e-6))

    @property
    def over(self) -> int:
        return max(0, math.floor(self.done - self.target + 1e-6))

    @property
    def phase(self) -> str:
        if self.reached_at is None:
            return "target"
        if self.finished_at is not None:
            return "done"
        return "overtime" if self.going_on else "waiting"

    def update(self, t: float, done: float, attempted: int = 0, busy: bool = False,
               warnings: int = 0) -> tuple[list[FsmEvent], list[str]]:
        """回傳 (事件, cue_id)。busy：正在一下之中（棒式：正撐在合格姿勢）。warnings：這一組到目前的安全警示數。"""
        before_done, self.done = self.done, done
        if self.reached_at is not None:
            return self._after(t, before_done, attempted, busy, warnings) if self.finished_at is None else ([], [])
        if self.left == 0:
            self.reached_at = self._active = t
            self.at_reach = self._attempted = attempted
            self._warned = warnings
            if self.rules is None:
                self.finished_at, self.end = t, "target"
            return ([FsmEvent("target_reached", t, info={"target": self.target, "unit": self.unit})],
                    ["cue_target_hit" if self.rules is None else "cue_target_go_on"])
        left, before = self.left, self._said
        if left == before:
            return [], []
        self._said = left
        if self.unit == "seconds":
            say = left == HOLD_NOTICE_S and self.target >= 2 * HOLD_NOTICE_S
            return [], ["cue_hold_almost"] if say else []
        # before is None：這一組剛開始，目標本來就 ≤ 3 下時不必一開場就倒數
        return [], [COUNTDOWN[left]] if before is not None and left in COUNTDOWN else []

    # ─────────────── 達標之後（BX1）───────────────
    def _after(self, t, before, attempted, busy, warnings) -> tuple[list[FsmEvent], list[str]]:
        hold, r, events = self.unit == "seconds", self.rules, []
        new = attempted - self._attempted
        self._attempted = attempted
        if new > 0:
            self._streak = 0 if self.done > before else self._streak + new
        starting = busy and self._rep_since is None
        self._rep_since = None if not busy else t if starting else self._rep_since
        if starting or new > 0 or (hold and busy):
            self._active = t
        if not self.going_on and (self.done - self.target >= HOLD_MORE_S if hold else starting or new > 0):
            self.going_on = True
            events.append(FsmEvent("overtime_start", t, info={"target": self.target, "unit": self.unit}))
        if self.done >= r.limit:
            why = "limit"
        elif not hold and self._streak >= r.bad_reps:
            why = "bad_reps"
        elif warnings - self._warned >= r.warnings:
            why = "warnings"
        elif (t - self._rep_since >= r.stuck_s) if busy and not hold else not busy and t - self._active >= r.idle_s:
            why = "idle"
        else:
            return events, []
        self.finished_at, self.end = t, why
        if self.going_on:
            events.append(FsmEvent("overtime_end", t, info={"reason": why, "over": self.over}))
        # 達標後就休息的人已經聽過「達標」，不用再說一次
        return events, ["cue_overtime_done"] if self.over > 0 else []

    def as_dict(self) -> dict:
        out = {"value": int(self.target), "unit": self.unit, "left": self.left,
               "reached": self.reached_at is not None}
        if self.rules is not None:
            out |= {"phase": self.phase, "over": self.over, "end": self.end, "at_reach": self.at_reach,
                    "ended_at": self.finished_at}
        return out
