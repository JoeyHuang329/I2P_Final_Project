"""尺度正規化：軀幹長的時間窗中位數（04 §3.2、計畫 T1.4）。

不要每幀重算軀幹長——自遮蔽與衣物會讓它抖。用過去 window_s 秒的中位數作為該時段的尺度。
"""

from __future__ import annotations

import collections

import numpy as np

from coach.perception.skeletons import Joints


def torso_length(kp: np.ndarray, J: Joints) -> float:
    sh = (kp[J.shoulder_left] + kp[J.shoulder_right]) / 2.0
    hp = (kp[J.hip_left] + kp[J.hip_right]) / 2.0
    return float(np.linalg.norm(sh - hp))


class RollingMedian:
    def __init__(self, window_s: float):
        self.window_s = window_s
        self.buf: collections.deque[tuple[float, float]] = collections.deque()

    def update(self, t: float, value: float) -> float:
        if np.isfinite(value) and value > 0:
            self.buf.append((t, value))
        while self.buf and t - self.buf[0][0] > self.window_s:
            self.buf.popleft()
        return self.value

    @property
    def value(self) -> float:
        if not self.buf:
            return float("nan")
        return float(np.median([v for _, v in self.buf]))

    def reset(self) -> None:
        self.buf.clear()
