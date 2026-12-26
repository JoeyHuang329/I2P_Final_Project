"""Boss gauntlet for one set. Only the workout engine can award damage.

A defeated boss is replaced at once by the next level (level 5 repeats) until the set ends. The
combo runs on across bosses; only a rejected rep or a hold break resets it.
"""
from dataclasses import dataclass, field

MAX_LEVEL = 5


def blow(combo: int) -> int:
    """連擊第幾下 → 傷害。單人與多人（app/match.py）共用。"""
    return 10 + min(10, 2 * (combo - 1))


@dataclass
class Battle:
    level: int                  # of the boss on screen; it rises during the set
    hp_base: int = 40
    hp_per_level: int = 20
    hp: int = field(init=False)
    start_level: int = field(init=False)
    stage: int = 1
    defeated: list[int] = field(default_factory=list)       # levels, in order
    total_damage: int = 0
    combo: int = 0
    best: int = 0
    hits: int = 0
    damage: int = 0
    events: int = 0
    seconds: int = 0

    def __post_init__(self):
        if self.level not in range(1, MAX_LEVEL + 1):
            raise ValueError("Expected a difficulty from 1 to 5")
        self.start_level = self.level
        self.hp = self.max_hp

    @property
    def max_hp(self):
        return self.hp_base + self.hp_per_level * self.level

    def strike(self, valid):
        self.events += 1
        self.combo = self.combo + 1 if valid else 0
        self.best = max(self.best, self.combo)
        self.damage = min(self.hp, blow(self.combo)) if valid else 0
        self.hp -= self.damage
        self.total_damage += self.damage
        self.hits += int(valid)
        if not self.hp:
            self.defeated.append(self.level)
            self.level = min(MAX_LEVEL, self.level + 1)
            self.stage += 1
            self.hp = self.max_hp

    def update(self, events, effective=None):
        if effective is not None:
            # Use cumulative effective time, never wall time or a rounded UI counter.
            while effective >= self.seconds + 3:
                self.seconds += 3
                self.strike(True)
        for event in events:
            if effective is None and event.kind == "rep" and event.rep is not None:
                self.strike(event.rep.valid)
            elif effective is not None and event.kind == "hold_break":
                self.strike(False)

    def snapshot(self):
        return dict(level=self.level, hp=self.hp, max_hp=self.max_hp, combo=self.combo,
                    best=self.best, hits=self.hits, damage=self.damage, events=self.events,
                    start_level=self.start_level, stage=self.stage, defeated=list(self.defeated),
                    total_damage=self.total_damage)


def with_totals(fight: dict) -> dict:
    """A stored result; recordings made before the gauntlet had one boss and no totals."""
    old = {"start_level": fight["level"], "stage": 1, "defeated": [] if fight["hp"] else [fight["level"]],
           "total_damage": fight["max_hp"] - fight["hp"]}
    return old | fight
