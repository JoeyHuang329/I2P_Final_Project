"""影片檔來源（T0.4 離線畫膝角、headless_eval）。ts 以影片時間（frame_idx / fps）表示。"""

from __future__ import annotations

import time
from collections.abc import Iterator
from pathlib import Path

import cv2

from coach.core.registry import FRAME_SOURCES
from coach.source.base import RawFrame, SourceMeta


@FRAME_SOURCES.register("video")
class VideoSource:
    def __init__(self, cfg, **_):
        v = cfg.video
        if not v.path:
            raise ValueError("source.video.path is empty; pass --set source.video.path=...")
        p = Path(v.path)
        if not p.exists():
            raise FileNotFoundError(p)
        self._cap = cv2.VideoCapture(str(p))
        if not self._cap.isOpened():
            raise RuntimeError(f"cannot open video {p}")
        fps = self._cap.get(cv2.CAP_PROP_FPS) or 30.0
        self._meta = SourceMeta(name=f"video:{p.name}", fps=fps,
                                width=int(self._cap.get(cv2.CAP_PROP_FRAME_WIDTH)),
                                height=int(self._cap.get(cv2.CAP_PROP_FRAME_HEIGHT)))
        self.realtime = v.realtime
        self.n_frames = int(self._cap.get(cv2.CAP_PROP_FRAME_COUNT))

    @property
    def meta(self) -> SourceMeta:
        return self._meta

    def __iter__(self) -> Iterator[RawFrame]:
        idx, t0 = 0, time.perf_counter()
        while True:
            ok, frame = self._cap.read()
            if not ok:
                return
            ts = idx / self._meta.fps
            if self.realtime:
                delay = t0 + ts - time.perf_counter()
                if delay > 0:
                    time.sleep(delay)
            yield RawFrame(ts=ts, bgr=frame, frame_idx=idx)
            idx += 1

    def close(self) -> None:
        self._cap.release()
