"""PU_SAG：伏地挺身塌腰（v1 程式碼包 A；03 §4）。照 pl_sag.py 複製，差別只在 config：

* 閾值 thresholds.max_deg = 10°（伏地挺身動態時身體線的自然波動比棒式大）
* confirm_ms = 100、只在 DESCEND / BOTTOM / ASCEND 判定（config 的 phases）
* 視角合約：側面 65–90° reliable、40–65° degraded（窄距卡 45° 時閾值 × 1.25）
* 訊號預設 body_line_deg（肩–髖–踝）；跪姿卡在 catalog 改成 body_line_knee_deg（肩–髖–膝），
  否則脛骨貼地時踝不在身體線上，打直也會量到約 17°。
"""

from __future__ import annotations

from coach.engine.detectors.base import TimedDetector


def _measure(value: float, thresholds: dict[str, float], relax: float) -> tuple[bool, float]:
    thr = float(thresholds.get("max_deg", 10.0)) * relax
    return value > thr, thr


def build_pu_sag(cfg) -> TimedDetector:
    return TimedDetector("PU_SAG", cfg, signal=cfg.signal or "body_line_deg", measure=_measure)
