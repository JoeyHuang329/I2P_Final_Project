"""經驗值與等級（XP1；docs/v4/E13 §4）。純函式：輸入有效量、標準值、當天已做量 → XP 與明細。

    基本 = 每單位分數 × min(有效, 標準)
    超標 = 每單位分數 × 1.5 ×（超過標準的部分；超過標準 3 倍之後只算 1.0）

同一個動作家族一天做太多會遞減，避免為了刷分練過頭。無效的沒有分，也不扣分。
"""

from __future__ import annotations

import math

XP_VER = 1


def _round(x: float) -> int:
    return math.floor(x + 0.5 + 1e-9)


def daily_factor(position: int, unit: str, rules) -> float:
    """今天這個家族的第幾下（從 0 起算）值多少。"""
    full, half = rules.daily_full[unit], rules.daily_half[unit]
    return 1.0 if position < full else 0.5 if position < half else 0.0


def set_xp(card: str, unit: str, valid: int, standard: int, done_today: int, rules) -> dict:
    """一組的 XP 與明細。明細四捨五入到小數一位，總分是未進位的值加總後才四捨五入。"""
    per = rules.per_unit[card]
    base = over = lost = 0.0
    for k in range(valid):
        w = 1.0 if k < standard else rules.over_factor if k < standard * rules.over_limit else 1.0
        full = per * w
        got = full * daily_factor(done_today + k, unit, rules)
        lost += full - got
        if k < standard:
            base += got
        else:
            over += got
    total = _round(base + over)
    if total == 0 and base + over > 0:
        total = 1                                       # 有做到就至少 1 分
    return {"xp": total, "base": round(base, 1), "over": round(over, 1), "daily_lost": round(lost, 1), "per_unit": per,
            "valid": valid, "standard": standard, "over_units": max(0, valid - standard), "unit": unit, "xp_ver": XP_VER}


def boss_xp(defeated: list[int], hits: int, rules) -> int:
    """打倒的每隻 Boss 等級 × 2；至少要有一次自己的有效攻擊。"""
    return sum(defeated) * rules.boss_per_level if hits > 0 else 0


def plan_bonus(total: int, rules) -> int:
    """整份菜單做完：該場總和 × 1.2，這裡是多出來的那一份。"""
    return _round(total * rules.plan_factor) - total


def level(total: int, rules) -> dict:
    """總分 → 等級。第 n 級升下一級需要 level_first + level_step × (n − 1)。"""
    n, start = 1, 0
    while total >= start + (need := rules.level_first + rules.level_step * (n - 1)):
        start += need
        n += 1
    return {"level": n, "total": total, "start": start, "next": start + need, "part": (total - start) / need}
