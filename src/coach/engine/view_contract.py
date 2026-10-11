"""視角合約（04 §5）：「這個角度下，這項診斷可不可以說話？」

    vc = ViewContract.load()
    vc.can_diagnose("squat", "SQ_VALGUS", phi=88, phi_conf=0.9)   # → "off"

回傳：
  "full"     ：|φ| 在 reliable 區間且視角信心 ≥ min_conf
  "degraded" ：|φ| 在 degraded 區間，或在 reliable 區間但信心不足 → 閾值放寬 + 標低信心
  "off"      ：其他情況 → 完全不輸出（一個在側面大喊「膝蓋內扣」的系統，會比誠實沉默的系統更快失去信任）

背對相機（|φ| > 90）時折疊成 180 − |φ| 再查表：側面 100° 與 80° 在影像上幾乎相同，
但信心會被 view.py 打折。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml

from coach.core.paths import REPO_ROOT

DEFAULT_PATH = REPO_ROOT / "knowledge" / "view_contract.yaml"


@dataclass(frozen=True)
class Range:
    lo: float
    hi: float

    def __contains__(self, a: float) -> bool:
        return self.lo <= a <= self.hi


class ViewContract:
    def __init__(self, table: dict[str, dict[str, dict[str, Range]]], raw: dict):
        self.table = table
        self.raw = raw

    @classmethod
    def load(cls, path: Path = DEFAULT_PATH) -> ViewContract:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        table = {
            ex: {code: {k: Range(*map(float, v)) for k, v in req.items()}
                 for code, req in codes.items()}
            for ex, codes in raw["view_requirements"].items()
        }
        return cls(table, raw)

    def codes(self, exercise: str) -> list[str]:
        return sorted(self.table.get(exercise, {}))

    def can_diagnose(self, exercise: str, code: str, phi: float | None, phi_conf: float,
                     min_conf: float = 0.7) -> str:
        try:
            req = self.table[exercise][code]
        except KeyError as e:
            raise KeyError(f"view contract has no entry for {exercise}/{code}") from e
        if phi is None or phi != phi:          # None 或 NaN
            return "off"
        a = abs(phi)
        if a > 90:
            a = 180.0 - a
        if a in req["reliable"]:
            return "full" if phi_conf >= min_conf else "degraded"
        if a in req["degraded"]:
            return "degraded"
        return "off"
