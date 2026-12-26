"""感知契約（附錄B §4）。下游模組只認識 PoseFrame / FinePoseFrame。

相對附錄B 的擴充：PoseFrame 帶 image_wh。
理由：kp2d 是「各自除以寬、高」的正規化座標，在 16:9 影像中 x 與 y 的單位不同，
直接在正規化座標上算角度會系統性偏差（1280×720 下，與水平成 45° 的線段
會被算成約 61°）。
所有角度與距離一律先經 kp2d_px() 轉成等比例的像素座標。
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class PoseFrame:
    ts: float                         # 對應 RawFrame.ts
    kp2d: np.ndarray                  # (K,2) 正規化影像座標，x/W、y/H，原點左上
    vis: np.ndarray                   # (K,) 可見度 ∈ [0,1]
    skeleton: str                     # "mediapipe33" | "coco17" | "halpe26"
    ok: bool                          # 有沒有偵測到人
    image_wh: tuple[int, int]         # 原始影像 (W, H)
    kp3d: np.ndarray | None = None    # (K,3) 公尺；MediaPipe world：髖中心為原點、軸向與相機對齊
    frame_idx: int = -1
    backend: str = ""
    n_persons: int = 1                # 畫面中偵測到幾個人（num_poses ≥ 2 時才有意義；架機檢核器用）

    tracking_status: str = ""          # live subject lock; empty for legacy recordings

    @property
    def n_joints(self) -> int:
        return int(self.kp2d.shape[0])

    def kp2d_px(self) -> np.ndarray:
        """等比例像素座標 (K,2)。所有 2D 幾何計算都應該用這個。"""
        w, h = self.image_wh
        return self.kp2d * np.array([w, h], dtype=np.float64)

    def replace(self, **kw) -> PoseFrame:
        d = {k: getattr(self, k) for k in self.__dataclass_fields__}
        d.update(kw)
        return PoseFrame(**d)

    @staticmethod
    def empty(ts: float, n_joints: int, skeleton: str, image_wh: tuple[int, int],
              frame_idx: int = -1, backend: str = "") -> PoseFrame:
        return PoseFrame(ts=ts, kp2d=np.full((n_joints, 2), np.nan), vis=np.zeros(n_joints),
                         skeleton=skeleton, ok=False, image_wh=image_wh, kp3d=None,
                         frame_idx=frame_idx, backend=backend, n_persons=0)


@dataclass(frozen=True)
class FinePoseFrame:
    """Tier-2/3（W8）。所有欄位皆可缺席，消費端以「有沒有」決定是否啟用精確法。"""

    ts: float
    source_ts: float
    backend: str
    conf: float
    kp2d_full: np.ndarray | None = None
    joints3d: np.ndarray | None = None
    joint_rot: np.ndarray | None = None
    spine: np.ndarray | None = None
    pelvis_frame: np.ndarray | None = None
    shape: np.ndarray | None = None
    contact: np.ndarray | None = None

    def age_ms(self, now: float) -> float:
        return (now - self.source_ts) * 1000.0

    def provides(self) -> set[str]:
        return {n for n in ("kp2d_full", "joints3d", "joint_rot", "spine", "pelvis_frame",
                            "shape", "contact") if getattr(self, n) is not None}
