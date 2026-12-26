"""PL_SAG：棒式塌腰（T3.7，第一個 L0 偵測器）。

訊號：body_line_deg（L0 支線；+ = 髖低於肩–踝連線）。閾值：thresholds.max_deg（預設 8°，
與 HoldFSM 合格帶上緣一致）。視角合約：側面 65–90° reliable（knowledge/view_contract.yaml）。

L0 偵測器與 HoldFSM 的分工：偵測器 80 ms 確認後立刻提醒（安全、即時）；
HoldFSM 要 0.4 s 才把這段時間記為中斷（計時、嚴格）。兩者都看同一個量，但目的不同。
"""

from __future__ import annotations

from coach.engine.detectors.base import TimedDetector


def _measure(value: float, thresholds: dict[str, float], relax: float) -> tuple[bool, float]:
    thr = float(thresholds.get("max_deg", 8.0)) * relax
    return value > thr, thr


def build_pl_sag(cfg) -> TimedDetector:
    return TimedDetector("PL_SAG", cfg, signal=cfg.signal or "body_line_deg", measure=_measure)
