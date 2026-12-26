"""SQ_VALGUS：深蹲膝內夾（v1 程式碼包 A；03 §4）。

訊號：kasr = 兩膝距 ÷ 兩踝距（2D）。原規劃用 3D，但 tools/view_sweep.py 顯示 3D 比值受深度雜訊影響大，
而 2D 的兩個距離都在身體左右軸上、投影一起縮短，0–45° 內幾乎不受視角影響（docs/mvp/view_sweep.md）。每個人的站距不同，中立的 kasr 也不同
（合成測試台：站距 0.6 → 0.94、1.1 → 0.75、1.7 → 0.66），所以不比絕對值，而比
「相對同一組站姿基準的下降比例」：

    drop = 1 − kasr_3d / baseline         baseline = TOP／SETUP 相位最近 1 秒的中位數

* 基準只在 TOP / SETUP / COUNTING 前的站姿更新；一下之中凍結（否則內夾本身會把基準拉低）
* 閾值 thresholds.drop_L0 = 0.25；視角 degraded（斜側 45°）× 1.25 → 0.3125
* 只在 DESCEND / BOTTOM 判定（config 的 phases）——站姿時注入的內夾不會觸發（S3 相位閘）
"""

from __future__ import annotations

from collections import deque

import numpy as np

from coach.engine.detectors.base import TimedDetector

BASELINE_PHASES = {"SETUP", "TOP", "PRESCRIBE", "SETUP_CHECK"}
BASELINE_WINDOW = 30           # 幀（30 fps 約 1 秒）


def _measure(value: float, thresholds: dict[str, float], relax: float) -> tuple[bool, float]:
    thr = float(thresholds.get("drop_L0", 0.25)) * relax
    return value > thr, thr


class SqValgusDetector(TimedDetector):
    def reset(self) -> None:
        super().reset()
        self._samples: deque[float] = deque(maxlen=BASELINE_WINDOW)
        self.baseline: float | None = None

    def prepare(self, value: float | None, phase: str) -> float | None:
        if value is None or not np.isfinite(value):
            return None
        if phase in BASELINE_PHASES:
            self._samples.append(float(value))
            if len(self._samples) >= 5:
                self.baseline = float(np.median(self._samples))
        if self.baseline is None or self.baseline <= 1e-6:
            return None
        return 1.0 - float(value) / self.baseline


def build_sq_valgus(cfg) -> TimedDetector:
    return SqValgusDetector("SQ_VALGUS", cfg, signal=cfg.signal or "kasr", measure=_measure)
