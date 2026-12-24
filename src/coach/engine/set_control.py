"""一組的目標（v4 A2；docs/v4/E05 §2.1）：倒數最後幾下，達標時通知一次。

純邏輯：輸入時間與「目前算數的量」（有效下數，或棒式的有效秒數），輸出事件與提示。
計數規則不在這裡：半程、彈震等本來就不會增加有效下數，所以也不會讓目標變近。
真正結束這一組的是 EngineService（要等語音播完）；達標之後這裡就不再說話。
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from coach.engine.fsm import FsmEvent

COUNTDOWN = {3: "cue_count_3", 2: "cue_count_2", 1: "cue_count_1"}
HOLD_NOTICE_S = 5               # 棒式：剩這麼多秒時提醒一次（目標至少要兩倍長才提醒）
CODE = "TARGET"                 # CueRequest.code；音訊佇列用它認出「可以讓給安全提示」的句子


@dataclass
class SetController:
    target: float
    unit: str                                   # "reps" | "seconds"
    done: float = 0.0
    reached_at: float | None = None
    _said: int | None = None                    # 上一次報的剩餘量

    @property
    def left(self) -> int:
        return max(0, math.ceil(self.target - self.done - 1e-6))

    def update(self, t: float, done: float) -> tuple[list[FsmEvent], list[str]]:
        """回傳 (事件, cue_id)。"""
        self.done = done
        if self.reached_at is not None:
            return [], []
        if self.left == 0:
            self.reached_at = t
            return ([FsmEvent("target_reached", t, info={"target": self.target, "unit": self.unit})],
                    ["cue_target_hit"])
        left, before = self.left, self._said
        if left == before:
            return [], []
        self._said = left
        if self.unit == "seconds":
            say = left == HOLD_NOTICE_S and self.target >= 2 * HOLD_NOTICE_S
            return [], ["cue_hold_almost"] if say else []
        # before is None：這一組剛開始，目標本來就 ≤ 3 下時不必一開場就倒數
        return [], [COUNTDOWN[left]] if before is not None and left in COUNTDOWN else []

    def as_dict(self) -> dict:
        return {"value": int(self.target), "unit": self.unit, "left": self.left,
                "reached": self.reached_at is not None}
