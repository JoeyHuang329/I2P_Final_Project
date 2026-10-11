"""基本幾何：夾角、左右融合（04 §6.1–6.2）。所有函式對 2D 與 3D 皆適用。"""

from __future__ import annotations

import numpy as np

EPS = 1e-9


def angle_at(a: np.ndarray, b: np.ndarray, c: np.ndarray) -> float:
    """以 b 為頂點的夾角（度）。輸入有 NaN 時回傳 NaN。"""
    v1, v2 = a - b, c - b
    n = np.linalg.norm(v1) * np.linalg.norm(v2)
    if not np.isfinite(n) or n < EPS:
        return float("nan")
    cos = float(np.dot(v1, v2) / n)
    return float(np.degrees(np.arccos(np.clip(cos, -1.0, 1.0))))


def angle_between(u: np.ndarray, v: np.ndarray) -> float:
    n = np.linalg.norm(u) * np.linalg.norm(v)
    if not np.isfinite(n) or n < EPS:
        return float("nan")
    return float(np.degrees(np.arccos(np.clip(np.dot(u, v) / n, -1.0, 1.0))))


def unit(v: np.ndarray) -> np.ndarray:
    n = np.linalg.norm(v)
    if not np.isfinite(n) or n < EPS:
        return np.full_like(v, np.nan, dtype=np.float64)
    return v / n


def midpoint(kp: np.ndarray, i: int, j: int) -> np.ndarray:
    return (kp[i] + kp[j]) / 2.0


def fused_angle(kp: np.ndarray, vis: np.ndarray,
                tri_l: tuple[int, int, int], tri_r: tuple[int, int, int],
                min_vis: float = 0.5) -> tuple[float | None, float]:
    """左右以可見度加權融合。兩側都不可信時回傳 (None, 0.0)——拒絕輸出，不要硬給。

    權重 w = max(min(vis of triple) - min_vis, 0)，所以剛好在門檻上的一側權重為 0。
    回傳 (角度或 None, 信心 ∈ [0,1])。
    """
    out, ws = [], []
    for tri in (tri_l, tri_r):
        w = max(float(np.min(vis[list(tri)])) - min_vis, 0.0)
        a = angle_at(kp[tri[0]], kp[tri[1]], kp[tri[2]])
        if w > 0 and np.isfinite(a):
            out.append(a)
            ws.append(w)
    if not ws:
        return None, 0.0
    wsum = sum(ws)
    conf = min(wsum / (1.0 - min_vis), 1.0) if min_vis < 1 else 1.0
    return float(np.dot(out, ws) / wsum), conf


def rotate2d(points: np.ndarray, deg: float, center: np.ndarray) -> np.ndarray:
    """把 2D 點繞 center 旋轉 deg 度（影像座標，y 向下；正角度 = 畫面上順時針）。"""
    t = np.radians(deg)
    c, s = np.cos(t), np.sin(t)
    R = np.array([[c, -s], [s, c]])
    return (points - center) @ R.T + center
