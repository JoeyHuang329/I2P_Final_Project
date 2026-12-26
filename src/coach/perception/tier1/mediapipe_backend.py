"""MediaPipe Pose Landmarker（Tasks API，VIDEO 模式）。

注意事項：
* VIDEO 模式要求 timestamp_ms 嚴格遞增——同一毫秒的兩張影格會直接丟例外，所以強制 +1。
* 輸入必須是 RGB；OpenCV 給的是 BGR。
* Windows 上 Python 版的 GPU delegate 不可用；device=gpu 時退回 CPU 並警告一次。
* Detect up to two people by default. Maintain a conservative subject lock based
  on torso position, scale, visibility and a local colour descriptor. Pause on
  ambiguous crossing and reacquire the original target after stable frames.
* world landmarks（kp3d）以髖中點為原點、軸向大致與相機對齊、單位約為公尺，
  但深度方向（z）噪聲遠大於 x/y：只拿來「建座標系、判方向」，量測優先用 2D（04 §3.6）。
"""

from __future__ import annotations

import logging
import sys

import cv2
import numpy as np

from coach.core.paths import resolve_dir
from coach.core.registry import POSE_BACKENDS
from coach.perception.models import resolve_pose_model
from coach.perception.skeletons import MEDIAPIPE33
from coach.perception.tier1.base import PoseBackend
from coach.perception.tier1.subject_lock import SubjectLock, describe_subject
from coach.perception.types import PoseFrame
from coach.source.base import RawFrame

log = logging.getLogger(__name__)


def select_subject(cands: list[np.ndarray], last_center: np.ndarray | None,
                   image_wh: tuple[int, int]) -> int:
    """多人時選主角：有上一幀 → 髖中點最近者；沒有 → 外框面積最大者。座標為正規化。"""
    if len(cands) == 1:
        return 0
    J = MEDIAPIPE33
    w, h = image_wh
    if last_center is not None:
        d = [np.linalg.norm(((c[J.hip_left] + c[J.hip_right]) / 2 - last_center) * (w, h))
             for c in cands]
        return int(np.argmin(d))
    area = [float(np.ptp(c[:, 0]) * w * np.ptp(c[:, 1]) * h) for c in cands]
    return int(np.argmax(area))


@POSE_BACKENDS.register("mediapipe")
class MediaPipeBackend(PoseBackend):
    skeleton = "mediapipe33"

    def __init__(self, cfg, models_dir: str = "models", **_):
        import mediapipe as mp  # 延遲 import：測試與 synthetic profile 不需要載入
        from mediapipe.tasks.python import vision
        from mediapipe.tasks.python.core.base_options import BaseOptions

        self._mp = mp
        path = resolve_pose_model(resolve_dir(models_dir, "COACH_MODELS_DIR"), cfg.model)
        delegate = BaseOptions.Delegate.CPU
        if cfg.device == "gpu":
            if sys.platform == "win32":
                log.warning("MediaPipe GPU delegate is unavailable on Windows; using CPU")
            else:
                delegate = BaseOptions.Delegate.GPU
        opts = vision.PoseLandmarkerOptions(
            base_options=BaseOptions(model_asset_path=str(path), delegate=delegate),
            running_mode=vision.RunningMode.VIDEO,
            num_poses=cfg.num_poses,
            min_pose_detection_confidence=cfg.min_detection_conf,
            min_pose_presence_confidence=cfg.min_presence_conf,
            min_tracking_confidence=cfg.min_tracking_conf,
            output_segmentation_masks=False,   # 只有 W8 的背部輪廓方案才需要
        )
        self._lm = vision.PoseLandmarker.create_from_options(opts)
        self._last_ms = -1
        self._subject = SubjectLock(cfg.relock_after_s)
        self._consecutive_errors = 0
        self.model_path = path

    def declares(self) -> set[str]:
        return {"kp2d", "kp3d", "foot"}

    def _empty(self, raw: RawFrame, count: int, status: str) -> PoseFrame:
        return PoseFrame.empty(raw.ts, MEDIAPIPE33.n_joints, self.skeleton, raw.size,
                               raw.frame_idx, "mediapipe").replace(
                                   n_persons=count, tracking_status=status)

    def infer(self, raw: RawFrame) -> PoseFrame:
        w, h = raw.size
        ts_ms = max(int(raw.ts * 1000.0), self._last_ms + 1)
        self._last_ms = ts_ms
        try:
            rgb = cv2.cvtColor(raw.bgr, cv2.COLOR_BGR2RGB)
            img = self._mp.Image(image_format=self._mp.ImageFormat.SRGB, data=np.ascontiguousarray(rgb))
            res = self._lm.detect_for_video(img, ts_ms)
        except (RuntimeError, ValueError, cv2.error) as exc:
            self._consecutive_errors += 1
            if self._consecutive_errors == 1 or self._consecutive_errors % 60 == 0:
                log.warning("Pose inference failed; tracking paused: %s", exc)
            self._subject.miss("inference_error")
            return self._empty(raw, 0, "inference_error")
        self._consecutive_errors = 0
        poses = res.pose_landmarks or []
        cands = [np.array([[p.x, p.y] for p in lms], dtype=np.float64) for lms in poses]
        visibility = [np.array([p.visibility if p.visibility is not None else 0.0
                                for p in lms], dtype=np.float64) for lms in poses]
        k = self._subject.choose([describe_subject(p, v, rgb)
                                  for p, v in zip(cands, visibility, strict=True)], raw.ts)
        if k is None:
            return self._empty(raw, len(cands), self._subject.status)
        kp3d = None
        if res.pose_world_landmarks and len(res.pose_world_landmarks) > k:
            world = np.array([[p.x, p.y, p.z] for p in res.pose_world_landmarks[k]])
            if world.shape == (MEDIAPIPE33.n_joints, 3) and np.isfinite(world).all():
                kp3d = world
        return PoseFrame(ts=raw.ts, kp2d=cands[k], vis=np.clip(visibility[k], 0, 1),
                         skeleton=self.skeleton, ok=True, image_wh=(w, h), kp3d=kp3d,
                         frame_idx=raw.frame_idx, backend="mediapipe", n_persons=len(cands),
                         tracking_status="locked")

    def allow_relock(self, allowed: bool) -> None:
        self._subject.allow_relock = allowed

    def release_subject(self) -> None:
        self._subject.release()

    def close(self) -> None:
        self._lm.close()
