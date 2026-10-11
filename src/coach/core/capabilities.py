"""感知能力探測（附錄B §6）。

能力是「字串集合」，由 backend 自己宣告。偵測器與處方用 requires 列出需要的能力，
enabled: auto 的偵測器只有在能力齊備時才啟用。W1 只用到 kp2d / kp3d / foot。
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class PerceptionCapabilities:
    available: frozenset[str]

    @classmethod
    def probe(cls, tier1: Any, tier2: Any = None) -> PerceptionCapabilities:
        caps: set[str] = set(tier1.declares())
        if tier2 is not None:
            caps |= set(tier2.declares())
        return cls(frozenset(caps))

    def supports(self, required: Iterable[str]) -> bool:
        return all(r in self.available for r in required)

    def resolve(self, enabled: bool | str, required: Iterable[str]) -> bool:
        if enabled == "auto":
            return self.supports(required)
        return bool(enabled)

    def banner(self, detectors: Mapping[str, Any] | None = None) -> str:
        detectors = detectors or {}
        on = sum(1 for c in detectors.values() if self.resolve(c.enabled, c.requires))
        keys = ("kp2d", "kp3d", "foot", "kp2d_full", "spine", "pelvis_frame", "joint_rot")
        flags = " ".join(f"{k}={'YES' if k in self.available else 'NO'}" for k in keys)
        return f"[caps] {flags} | detectors enabled {on}/{len(detectors)}"
