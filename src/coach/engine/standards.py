"""個人標準值（PG1；docs/v4/E13 §3）：一組該做幾下（或幾秒），跟著實際表現調整。

純函式與純資料，不讀檔、不看時間；存檔在 coach/progress.py。只看有效與無效幾下，不猜疲勞。

* 有效 > 標準且品質夠 → 往上調一半的差距（至少 1，最多 2 倍，不超過單卡上限）
* 連續兩個訓練日都不到標準的七成 → 往下調一成；只看課表裡的組，自由練習與 Boss 戰不會調低
"""

from __future__ import annotations

import math

from coach.engine.explain import UNMEASURED_CODES


def default_dose(exercise: str, level: str) -> int:
    """菜單給這個動作的一組劑量。語言模型永遠不能決定劑量。"""
    beginner = level == "beginner"
    if exercise == "plank":
        return 10 if beginner else 15
    if exercise == "burpee":
        return 3
    if exercise == "jack":
        return 8 if beginner else 10
    return 5 if beginner else 8


def result(summ: dict, ignore_last: int = 0) -> tuple[int, float]:
    """(有效量, 品質 q)。q = 有效 ÷ 嘗試，沒量完的不算嘗試。

    超標階段最後連續的無效（通常是做完要休息的動作）也不算，最多 ignore_last 下；棒式則是最後那一次跑掉的時間。
    只影響 q，次數與紀錄照舊。
    """
    target = summ.get("target") or {}
    hold = summ.get("hold")
    if hold:
        total, good = hold["total_s"], hold["effective_s"]
        last = (hold.get("breaks") or [None])[-1]
        if (last and "at_reach" in target and target.get("reached") and ignore_last and last["reason"] not in UNMEASURED_CODES
                and last.get("t_end") is not None and target.get("ended_at") is not None
                and last["t_end"] >= target["ended_at"] - 1e-6):
            total = max(good, total - (last["t_end"] - last["t_start"]))
        return math.floor(good + 1e-6), good / total if total > 0 else 0.0
    reps = [r for r in summ.get("reps") or [] if not r.get("trailing")]
    if "at_reach" in target and target.get("reached"):
        while reps and ignore_last > 0 and not reps[-1]["valid"] and reps[-1]["index"] > target["at_reach"]:
            reps.pop()
            ignore_last -= 1
    tried = [r for r in reps if r["valid"] or not UNMEASURED_CODES & set(r["reasons"])]
    good = sum(r["valid"] for r in tried)
    return good, good / len(tried) if tried else 0.0


def raised(ref: int, valid: int, q: float, unit: str, rules) -> int | None:
    """這一組做完後該調到多少；不用往上調時是 None。ref 是開始這一場時的標準。"""
    if valid <= ref or q < rules.min_quality:
        return None
    step = max(1, math.floor((valid - ref) * rules.up_fraction + 0.5))
    cap = rules.cap_hold_s if unit == "seconds" else rules.cap_reps
    new = min(ref + step, math.floor(ref * rules.max_factor), max(cap, ref))
    return new if new > ref else None


def lowered(value: int, unit: str, rules) -> int | None:
    floor = rules.min_hold_s if unit == "seconds" else rules.min_reps
    new = max(min(floor, value), value - max(1, math.floor(value * rules.down_fraction + 0.5)))
    return new if new < value else None
