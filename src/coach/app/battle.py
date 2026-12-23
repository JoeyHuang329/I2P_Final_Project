"""One optional boss per set. Only the workout engine can award damage."""
from dataclasses import dataclass, field


@dataclass
class Battle:
    level: int
    hp: int = field(init=False)
    combo: int = 0
    best: int = 0
    hits: int = 0
    damage: int = 0
    events: int = 0
    seconds: int = 0

    def __post_init__(self):
        if self.level not in range(1, 6):
            raise ValueError("Expected a difficulty from 1 to 5")
        self.hp = self.max_hp

    @property
    def max_hp(self):
        return 40 + 20 * self.level

    def strike(self, valid):
        if not self.hp:
            return
        self.events += 1
        self.combo = self.combo + 1 if valid else 0
        self.best = max(self.best, self.combo)
        self.damage = min(self.hp, 10 + min(10, 2 * (self.combo - 1))) if valid else 0
        self.hp -= self.damage
        self.hits += int(valid)

    def update(self, events, effective=None):
        if not self.hp:
            return
        if effective is not None:
            # Use cumulative effective time, never wall time or a rounded UI counter.
            while self.hp and effective >= self.seconds + 3:
                self.seconds += 3
                self.strike(True)
        for event in events:
            if effective is None and event.kind == "rep" and event.rep is not None:
                self.strike(event.rep.valid)
            elif effective is not None and event.kind == "hold_break":
                self.strike(False)

    def snapshot(self):
        return dict(level=self.level, hp=self.hp, max_hp=self.max_hp, combo=self.combo,
                    best=self.best, hits=self.hits, damage=self.damage, events=self.events)
