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
    def __init__(self, cfg, seed: int = 42, realtime: bool = False,
                 exercise: str | None = None, variation: dict | None = None, **_):
        """variation：v1，catalog.synthetic_overrides() 的結果（卡片的示範參數）。"""
        s = cfg.synthetic
        if s.motion == "auto":
            # auto：跟著 session.exercise 走（`--exercise plank` 就產生棒式）；不知道動作時用深蹲
            s = s.model_copy(update={"motion": exercise if exercise in ("squat", "pushup", "plank", "burpee", "leg_raise", "jack")
                                     else "squat"})
        self.cfg = s
        lying = s.motion in ("pushup", "plank", "leg_raise")
        dist = s.distance_m if s.distance_m is not None else (2.2 if lying else 3.0)
        self.base = RigParams(yaw_deg=s.yaw_deg, roll_deg=s.roll_deg, distance_m=dist,
                              pose={"pushup": "pushup", "plank": "plank"}.get(s.motion, "stand"))
        v = variation or {}
        rig = dict(v.get("rig", {})) | dict(s.rig)          # config 的 rig 優先於卡片 demo
        if rig:
            from dataclasses import replace
            self.base = replace(self.base, **rig)
        upd = {}
        if v.get("period_s") is not None and s.period_s == 2.5:
            upd["period_s"] = v["period_s"]
        if v.get("depths") and s.squat_depths == [1.0]:
            upd["squat_depths"] = v["depths"]
        if v.get("yaw_schedule") and not s.yaw_schedule:
            upd["yaw_schedule"] = v["yaw_schedule"]
        if v.get("stand_s") is not None and v["stand_s"] > s.stand_s:
            upd["stand_s"] = v["stand_s"]
        if upd:
            s = s.model_copy(update=upd)
            self.cfg = s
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
                              self.cfg.squat_depths, self.cfg.stand_s, self.cfg.sag_events,
                              self.cfg.valgus_events)
            if self.cfg.yaw_schedule:
                from dataclasses import replace
                ts, ys = zip(*self.cfg.yaw_schedule, strict=True)
                p = replace(p, yaw_deg=float(np.interp(t, ts, ys)))
            truth = render(p, t=t, frame_idx=i, rng=self.rng, noise_px=self.cfg.noise_px,
                           noise_z_m=0.02 if self.cfg.noise_px > 0 else 0.0)
            if self.cfg.n_persons != 1:
                truth = truth.replace(n_persons=self.cfg.n_persons)
            yield RawFrame(ts=t, bgr=self._bg, frame_idx=i, truth={"pose": truth, "params": p})

    def close(self) -> None: ...
