"""One Euro Filter（Casiez et al., CHI 2012），向量化版本 + 雙支線（04 §7）。

★ 單位很重要：beta 的意義是「每單位速度增加多少 Hz 的截止頻率」，
  所以同一組 (mincutoff, beta) 在「像素」與「正規化座標」下行為差三個數量級。
  本專案把 2D 關鍵點先除以「軀幹長（px，滾動中位數）」再濾波，
  速度單位因此是「軀幹長/秒」——與解析度、站距都無關，參數在筆電與工作站間可直接沿用。
  3D world landmarks 單位是公尺（軀幹約 0.5 m），量級相近，沿用同一組參數即可。

調參順序（04 §7.1）：先 beta=0，調 mincutoff 到「靜止不抖」；再調高 beta 到「快速不拖」。
"""

from __future__ import annotations

import math

import numpy as np


def _alpha(cutoff: np.ndarray | float, dt: float) -> np.ndarray | float:
    tau = 1.0 / (2.0 * math.pi * cutoff)
    return 1.0 / (1.0 + tau / dt)


class OneEuro:
    """對任意形狀的 ndarray 逐元素濾波。"""

    def __init__(self, mincutoff: float = 1.0, beta: float = 0.7, dcutoff: float = 1.0):
        self.mincutoff, self.beta, self.dcutoff = mincutoff, beta, dcutoff
        self.x_hat: np.ndarray | None = None
        self.x_prev: np.ndarray | None = None     # 上一個「原始」輸入（與參考實作一致）
        self.dx_hat: np.ndarray | None = None
        self.t_prev: float | None = None

    def reset(self) -> None:
        self.x_hat = self.x_prev = self.dx_hat = None
        self.t_prev = None

    def __call__(self, x: np.ndarray, t: float, valid: np.ndarray | None = None) -> np.ndarray:
        """valid（可廣播的 bool）為 False 的元素沿用上一個估計，不讓低可見度點污染濾波器。"""
        x = np.asarray(x, dtype=np.float64)
        if self.x_hat is None or self.t_prev is None:
            self.x_hat = np.where(np.isfinite(x), x, np.nan)
            self.x_prev = self.x_hat.copy()
            self.dx_hat = np.zeros_like(x)
            self.t_prev = t
            return self.x_hat.copy()

        dt = max(t - self.t_prev, 1e-3)
        self.t_prev = t
        prev = self.x_hat
        ok = np.isfinite(x)
        if valid is not None:
            ok = ok & np.broadcast_to(valid, x.shape)
        # 第一次出現的有效值（prev 為 NaN）直接採用
        fresh = ok & ~np.isfinite(prev)
        x_in = np.where(ok, x, prev)

        # 速度用「原始」前後差分（Casiez 參考實作的 LowPassFilter.lastValue 回傳的是原始值）。
        # 若改用濾波後的前值，速度會被濾波延遲放大，beta 的行為也跟著失真。
        dx = np.where(ok & ~fresh, (x_in - self.x_prev) / dt, 0.0)
        self.x_prev = np.where(ok, x, self.x_prev)
        self.dx_hat = self.dx_hat + _alpha(self.dcutoff, dt) * (dx - self.dx_hat)
        cutoff = self.mincutoff + self.beta * np.abs(self.dx_hat)
        a = _alpha(cutoff, dt)
        x_hat = prev + a * (x_in - prev)
        x_hat = np.where(fresh, x, x_hat)
        self.x_hat = x_hat
        return x_hat.copy()

    @property
    def velocity(self) -> np.ndarray | None:
        """濾波後的速度估計（免費的副產品，給預測性觸發用；04 §6.4）。"""
        return None if self.dx_hat is None else self.dx_hat.copy()


class PassThrough:
    """enabled: false 時的替身（消融 1：One Euro on/off）。"""

    def __init__(self, *_, **__):
        self.dx_hat = None

    def reset(self) -> None: ...

    def __call__(self, x: np.ndarray, t: float, valid: np.ndarray | None = None) -> np.ndarray:
        return np.asarray(x, dtype=np.float64).copy()

    @property
    def velocity(self) -> None:
        return None


def make_filter(cfg) -> OneEuro | PassThrough:
    if not cfg.enabled:
        return PassThrough()
    return OneEuro(cfg.mincutoff, cfg.beta, cfg.dcutoff)
