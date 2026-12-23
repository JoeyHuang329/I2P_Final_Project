"""重播錄檔（W5 T5.4 ReplayBackend 的最小核心，提前到 W2 給 T2.4 擬合用）。

    source.kind = replay, source.replay.session = <session 目錄>
    perception.tier1.backend = replay

來源讀 tier1.npz 逐幀產生 RawFrame，把當時的原始 PoseFrame 放在 truth；
backend 原封不動交回去。濾波、幾何、特徵、FSM 全部重新計算——
所以改閾值、改濾波參數之後重跑錄檔，得到的就是「如果當時用這組參數」的結果（Replay-first）。

with_video=true 時同時讀 video.mp4（以 video_idx 對齊，不用時間戳），給除錯視窗看；
預設 false：只重算數字時不需要解碼影片，快一個數量級。
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from pathlib import Path

import numpy as np

from coach.core.registry import FRAME_SOURCES, POSE_BACKENDS
from coach.perception.skeletons import joints
from coach.perception.tier1.base import PoseBackend
from coach.perception.types import PoseFrame
from coach.recording.session_io import load_session
from coach.source.base import RawFrame, SourceMeta


@FRAME_SOURCES.register("replay")
class ReplaySource:
    def __init__(self, cfg, realtime: bool = False, **_):
        r = cfg.replay
        if not r.session:
            raise ValueError("source.replay.session is empty")
        self.session = load_session(Path(r.session))
        if self.session.n == 0:
            raise ValueError("This recording has no pose frames to replay.")
        self.with_video = r.with_video
        self.realtime = realtime and r.realtime
        t = self.session.tier1
        w, h = (int(x) for x in t["image_wh"])
        ts = t["ts"]
        fps = float(1.0 / np.median(np.diff(ts))) if len(ts) > 1 else 30.0
        self._meta = SourceMeta(name=f"replay:{self.session.dir.name}", fps=fps, width=w, height=h,
                                skeleton=str(t["skeleton"]))
        self._blank = np.full((h, w, 3), 60, np.uint8)

    @property
    def meta(self) -> SourceMeta:
        return self._meta

    def __iter__(self) -> Iterator[RawFrame]:
        cap, next_vid, frame = None, 0, self._blank
        if self.with_video and (self.session.dir / "video.mp4").exists():
            import cv2

            cap = cv2.VideoCapture(str(self.session.dir / "video.mp4"))
        vidx = self.session.tier1["video_idx"]
        t0_wall, t0 = time.perf_counter(), None
        try:
            for i, pose in enumerate(self.session.pose_frames()):
                if cap is not None and vidx[i] >= 0:
                    while next_vid <= vidx[i]:            # 以 video_idx 對齊；掉幀的列沿用上一張
                        ok, f = cap.read()
                        next_vid += 1
                        if ok:
                            frame = f
                if self.realtime:
                    t0 = pose.ts if t0 is None else t0
                    delay = t0_wall + (pose.ts - t0) - time.perf_counter()
                    if delay > 0:
                        time.sleep(delay)
                yield RawFrame(ts=pose.ts, bgr=frame, frame_idx=pose.frame_idx,
                               truth={"pose": pose})
        finally:
            if cap is not None:
                cap.release()

    def close(self) -> None: ...


@POSE_BACKENDS.register("replay")
class ReplayBackend(PoseBackend):
    def __init__(self, cfg=None, **_):
        self.skeleton = "mediapipe33"

    def declares(self) -> set[str]:
        return {"kp2d", "kp3d", "foot"}

    def infer(self, raw: RawFrame) -> PoseFrame:
        pose = (raw.truth or {}).get("pose")
        if pose is None:
            return PoseFrame.empty(raw.ts, joints(self.skeleton).n_joints, self.skeleton,
                                   raw.size, raw.frame_idx, "replay")
        self.skeleton = pose.skeleton
        return pose
