"""合成來源：每一幀附帶真值 PoseFrame（RawFrame.truth），不需攝影機與模型。"""

from __future__ import annotations

import time
from collections.abc import Iterator

import numpy as np

from coach.core.registry import FRAME_SOURCES
from coach.sim.rig import RigParams, blank_frame, motion_params, render
from coach.source.base import RawFrame, SourceMeta


@FRAME_SOURCES.register("synthetic")
class SyntheticSource:
    def __init__(self, cfg, seed: int = 42, realtime: bool = False, **_):
        s = cfg.synthetic
        self.cfg = s
        self.base = RigParams(yaw_deg=s.yaw_deg, roll_deg=s.roll_deg)
        self.rng = np.random.default_rng(seed)
        self.realtime = realtime
        W, H = self.base.image_wh
        self._meta = SourceMeta(name=f"synthetic:{s.motion}", fps=s.fps, width=W, height=H,
                                skeleton="mediapipe33")
        self._bg = blank_frame(self.base.image_wh)

    @property
    def meta(self) -> SourceMeta:
        return self._meta

    def __iter__(self) -> Iterator[RawFrame]:
        n = int(self.cfg.seconds * self.cfg.fps)
        t0 = time.perf_counter()
        for i in range(n):
            t = i / self.cfg.fps
            if self.realtime:
                delay = t0 + t - time.perf_counter()
                if delay > 0:
                    time.sleep(delay)
            p = motion_params(self.cfg.motion, self.base, t, self.cfg.period_s,
                              self.cfg.squat_depths, self.cfg.stand_s)
            truth = render(p, t=t, frame_idx=i, rng=self.rng, noise_px=self.cfg.noise_px,
                           noise_z_m=0.02 if self.cfg.noise_px > 0 else 0.0)
            if self.cfg.n_persons != 1:
                truth = truth.replace(n_persons=self.cfg.n_persons)
            yield RawFrame(ts=t, bgr=self._bg, frame_idx=i, truth={"pose": truth, "params": p})

    def close(self) -> None: ...
