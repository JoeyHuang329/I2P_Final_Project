"""合成 backend：直接回傳 RawFrame.truth 中的 PoseFrame（等同「完美的姿態模型」）。

用途：測試、CI、無攝影機時跑通整條管線；也是幾何模組誤差分析的對照組
（真值 → 我們的幾何 → 與真值比較，誤差全部來自幾何本身，與模型無關）。
"""

from __future__ import annotations

from coach.core.registry import POSE_BACKENDS
from coach.perception.skeletons import MEDIAPIPE33
from coach.perception.tier1.base import PoseBackend
from coach.perception.types import PoseFrame
from coach.source.base import RawFrame


@POSE_BACKENDS.register("synthetic")
class SyntheticBackend(PoseBackend):
    skeleton = "mediapipe33"

    def __init__(self, cfg=None, **_):
        self.cfg = cfg

    def declares(self) -> set[str]:
        return {"kp2d", "kp3d", "foot"}

    def infer(self, raw: RawFrame) -> PoseFrame:
        truth = raw.truth
        if not truth or "pose" not in truth:
            return PoseFrame.empty(raw.ts, MEDIAPIPE33.n_joints, self.skeleton, raw.size,
                                   raw.frame_idx, "synthetic")
        return truth["pose"]
