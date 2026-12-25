"""多人比賽的比分（v4 RM1／RM2；docs/v4/E14 §3.2）。

純邏輯：輸入 (玩家, 發生了什麼, 時間)，輸出比分與狀態。不碰影像、執行緒、網路，所以可以完全用假事件測試。
時間是影格的時間戳（秒）；鏡頭與手機都換算到同一個時鐘，合成來源從 0 開始也沒關係。

    pve            合作打 Boss：血量共用，連擊各自計算；至少打倒一隻就贏
    pvp_time       限時：時間內有效的下數多的贏
    pvp_endurance  不限時：各自做到停下來為止，有效下數多的贏

計數規則不在這裡：有效或無效由引擎判定，這裡只決定「這一下算不算進比賽」與勝負。
"""

from __future__ import annotations

import math
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from coach.app.battle import MAX_LEVEL, blow

Mode = Literal["pve", "pvp_time", "pvp_endurance"]
HOLD_HIT_S = 3                  # 棒式：每撐 3 秒打一下（與單人魔王戰相同）


class Rules(BaseModel):
    """數值來自 config 的 rooms、battle、overtime 區塊；存進房間檔，途中改設定不影響進行中的比賽。"""

    model_config = ConfigDict(extra="forbid", frozen=True)
    turn_s: float               # pve 的一棒
    time_s: float               # pvp_time
    grace_s: float              # 時間到的時候正在做的那一下，這麼久之內完成就算
    idle_s: float               # 耐久賽：這麼久沒有新的有效下就結束
    bad_reps: int               # 耐久賽：連續無效
    warnings: int               # 耐久賽：安全警示累計
    limits: dict[str, int]      # 耐久賽：每個動作家族的上限
    hp_base: int
    hp_per_level: int
    hp_factor: float            # Boss 血量 = 單人血量 × 人數 × 這個
    handicap: bool = False      # 讓分：不同難度的卡也能比


class Score(BaseModel):
    model_config = ConfigDict(extra="forbid")
    card: str
    family: str
    weight: float = 1.0         # 讓分：這張卡一下相當於標準卡幾下
    seconds: bool = False       # 棒式：量的是有效秒數
    t0: float | None = None     # 這一位的「開始」
    valid: int = 0
    attempted: int = 0          # 棒式：撐了幾秒（含姿勢跑掉的）
    combo: int = 0
    best: int = 0
    hits: int = 0
    damage: int = 0
    streak: int = 0             # 連續無效
    reached: float = 0.0        # 開始後多久做到目前的下數（比平手用）
    end: str | None = None      # 為什麼結束：time | idle | bad_reps | limit | warnings | stopped | lost | left
    base: float | None = None   # 棒式：開始時已經撐了幾秒
    base_total: float = 0.0
    warned: int | None = None   # 開始時已經有幾次安全警示

    @property
    def points(self) -> float:
        return round(self.valid * self.weight, 2)

    @property
    def quality(self) -> float:
        return self.valid / self.attempted if self.attempted else 0.0


class Boss(BaseModel):
    model_config = ConfigDict(extra="forbid")
    level: int = Field(ge=1, le=MAX_LEVEL)
    start_level: int
    max_hp: int
    hp: int
    defeated: list[int] = []


class Match(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: Mode
    rules: Rules
    scores: dict[str, Score]                     # 依上場順序
    boss: Boss | None = None

    @classmethod
    def new(cls, mode: Mode, rules: Rules, scores: dict[str, Score], level: int = 1) -> Match:
        if not scores or (mode != "pve" and len(scores) < 2):
            raise ValueError("not enough players")
        if mode != "pve" and not rules.handicap and len({s.card for s in scores.values()}) > 1:
            raise ValueError("everyone needs the same card unless the handicap is on")
        m = cls(mode=mode, rules=rules, scores={p: s.model_copy() for p, s in scores.items()})
        if not rules.handicap:
            for s in m.scores.values():
                s.weight = 1.0
        if mode == "pve":
            hp = m._hp(level)
            m.boss = Boss(level=level, start_level=level, max_hp=hp, hp=hp)
        return m

    def _hp(self, level: int) -> int:
        """人數以加入名單計：有人中途離開，血量不變。"""
        return round((self.rules.hp_base + self.rules.hp_per_level * level) * len(self.scores) * self.rules.hp_factor)

    # ─────────────── 時間 ───────────────
    @property
    def limit_s(self) -> float | None:
        return {"pve": self.rules.turn_s, "pvp_time": self.rules.time_s}.get(self.mode)

    def left_s(self, player: str, t: float) -> float | None:
        s = self.scores[player]
        if self.limit_s is None or s.t0 is None:
            return self.limit_s
        return max(0.0, min(self.limit_s, s.t0 + self.limit_s - t))

    def _counts(self, s: Score, t: float) -> bool:
        return s.end is None and s.t0 is not None and t >= s.t0

    # ─────────────── 發生的事 ───────────────
    def go(self, player: str, t: float) -> None:
        """這一位開始計分。之前做的都不算。"""
        s = self.scores[player]
        if s.end is None and s.t0 is None:
            s.t0 = t

    def rep(self, player: str, valid: bool, t_start: float, t_end: float) -> None:
        s = self.scores[player]
        if not self._counts(s, t_start):
            return
        if self.limit_s is not None and (t_start > s.t0 + self.limit_s or t_end > s.t0 + self.limit_s + self.rules.grace_s):
            return
        s.attempted += 1
        s.streak = 0 if valid else s.streak + 1
        if valid:
            s.valid += 1
            s.reached = t_end - s.t0
        self._strike(s, valid)

    def hold(self, player: str, effective: float, total: float, t: float) -> None:
        """棒式：這一組到目前的有效秒數與總秒數（只會增加）。時間到之後就不再更新。"""
        s = self.scores[player]
        if not self._counts(s, t) or (self.limit_s is not None and t > s.t0 + self.limit_s):
            return
        if s.base is None:
            s.base, s.base_total = effective, total
        valid = math.floor(effective - s.base + 1e-6)
        s.attempted = max(valid, math.floor(total - s.base_total + 1e-6))
        while s.valid < valid:
            s.valid += 1
            s.reached, s.streak = t - s.t0, 0
            if s.valid % HOLD_HIT_S == 0:
                self._strike(s, True)

    def hold_break(self, player: str, t: float) -> None:
        s = self.scores[player]
        if self._counts(s, t) and not (self.limit_s is not None and t > s.t0 + self.limit_s):
            s.streak += 1
            self._strike(s, False)

    def _strike(self, s: Score, valid: bool) -> None:
        s.combo = s.combo + 1 if valid else 0
        s.best = max(s.best, s.combo)
        s.hits += valid
        b = self.boss
        if b is None or not valid:
            return
        hit = min(b.hp, blow(s.combo))
        b.hp -= hit
        s.damage += hit
        if b.hp == 0:                            # 多出來的傷害不會帶到下一隻
            b.defeated.append(b.level)
            b.level = min(MAX_LEVEL, b.level + 1)
            b.max_hp = b.hp = self._hp(b.level)

    def tick(self, player: str, t: float, busy: bool = False, warnings: int = 0) -> str | None:
        """每一幀呼叫一次；這一位做完時回傳原因。busy：正在一下之中。warnings：這一組到目前的安全警示數。"""
        s, r = self.scores[player], self.rules
        if s.end is not None or s.t0 is None or t < s.t0:
            return s.end
        if s.warned is None:
            s.warned = warnings
        if self.limit_s is not None:
            late = t - s.t0 - self.limit_s
            if late >= (r.grace_s if busy and not s.seconds else 0):
                s.end = "time"
        elif s.valid >= r.limits.get(s.family, 10**6):
            s.end = "limit"
        elif s.streak >= r.bad_reps:
            s.end = "bad_reps"
        elif warnings - s.warned >= r.warnings:
            s.end = "warnings"
        elif t - s.t0 - s.reached >= r.idle_s:
            s.end = "idle"
        return s.end

    def finish(self, player: str, why: str) -> None:
        """自己按結束、斷線太久、退出。成績與造成的傷害保留。"""
        s = self.scores[player]
        if s.end is None or why == "left":
            s.end = why

    # ─────────────── 結果 ───────────────
    @property
    def over(self) -> bool:
        return all(s.end is not None for s in self.scores.values())

    def ranking(self) -> list[tuple[int, str]]:
        """(名次, 玩家)。同名次 = 平手。退出的人排在最後。"""
        def key(p: str):
            s = self.scores[p]
            if self.mode == "pve":
                return (s.end == "left", -s.damage)
            return (s.end == "left", -s.points, -round(s.quality, 4), round(s.reached, 1))
        out, order = [], sorted(self.scores, key=key)
        for n, p in enumerate(order):
            out.append((out[-1][0] if n and key(p) == key(order[n - 1]) else n + 1, p))
        return out

    def winners(self) -> list[str]:
        """合作：打倒至少一隻就全隊獲勝。對戰：第一名（可能平手）；一下都沒做到、或退出的人不算贏。"""
        if self.mode == "pve":
            return [p for p, s in self.scores.items() if s.end != "left"] if self.boss.defeated else []
        return [p for n, p in self.ranking() if n == 1 and self.scores[p].end != "left" and self.scores[p].valid > 0]

    def mvp(self) -> str | None:
        top = max(self.scores, key=lambda p: self.scores[p].damage)
        return top if self.scores[top].damage > 0 else None
