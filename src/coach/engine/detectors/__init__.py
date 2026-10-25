"""偵測器（W3：第一個 L0 = 棒式塌腰；W4 補齊其餘並抽成 Guarded 裝飾器）。"""

from coach.engine.detectors.base import Detection, TimedDetector
from coach.engine.detectors.pl_sag import build_pl_sag

BUILDERS = {"PL_SAG": build_pl_sag}

__all__ = ["BUILDERS", "Detection", "TimedDetector", "build_detectors"]


def build_detectors(engine_cfg, exercise: str) -> dict[str, TimedDetector]:
    """依 config 建立這個動作要用的偵測器。enabled: auto 在 W4 接上能力探測；W3 視同 requires 為空才開。"""
    out: dict[str, TimedDetector] = {}
    for code, dcfg in engine_cfg.detectors.items():
        if dcfg.enabled is False or (dcfg.enabled == "auto" and dcfg.requires):
            continue
        if dcfg.exercises and exercise not in dcfg.exercises:
            continue
        if code not in BUILDERS:
            raise KeyError(f"engine.detectors.{code}: no implementation yet (known: {sorted(BUILDERS)})")
        out[code] = BUILDERS[code](dcfg)
    return out
