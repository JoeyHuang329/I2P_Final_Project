"""手機鏡頭的 backend（v4 W1）：姿態在手機上已經算好，這裡原封不動交給管線。

不經過 SubjectLock：手機端 numPoses=1，只送一個人；沒有影像也算不出外觀描述。
"""

from __future__ import annotations

from coach.core.registry import POSE_BACKENDS
from coach.perception.skeletons import MEDIAPIPE33
from coach.perception.tier1.base import PoseBackend
from coach.perception.types import PoseFrame
from coach.source.base import RawFrame


@POSE_BACKENDS.register("remote")
class RemotePoseBackend(PoseBackend):
    skeleton = "mediapipe33"

    def __init__(self, cfg=None, **_):
        self.cfg = cfg

    def declares(self) -> set[str]:
        return {"kp2d", "kp3d", "foot"}

    def infer(self, raw: RawFrame) -> PoseFrame:
        if raw.pose is None:
            return PoseFrame.empty(raw.ts, MEDIAPIPE33.n_joints, self.skeleton, raw.size,
                                   raw.frame_idx, "remote")
        return raw.pose
