"""Tier-1 管線：PoseFrame → 濾波（雙支線）→ 尺度 → 翻滾角校正 → 人體座標系 → 視角。

這裡刻意「不做 I/O、不畫圖、不播聲」：輸入 RawFrame、輸出 FrameState。
即時視窗（app/live.py）、離線工具（tools/knee_curve.py）與測試都共用這一個類別，
保證「在錄檔上量到的」與「Demo 時跑的」是同一份程式碼（Replay-first 的前提）。
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

import numpy as np

from coach.core.config import AppCfg
from coach.core.profiler import PROF
from coach.features.core import FeatureContext, compute_all
from coach.filtering.one_euro import make_filter
from coach.geometry.calibration import Calibration, CalibrationError, StandingCalibrator
from coach.geometry.frames import BodyFrame, body_frame
from coach.geometry.scale import RollingMedian, torso_length
from coach.geometry.view import ViewEstimate, estimate_view
from coach.perception.skeletons import joints
from coach.perception.tier1.base import PoseBackend
from coach.perception.types import PoseFrame
from coach.source.base import RawFrame

RESET_GAP_S = 0.5      # 人消失超過這麼久，濾波器重置（避免回來時從舊位置「滑」過來）


@dataclass
class FrameState:
    raw: RawFrame
    pose_raw: PoseFrame
    pose: PoseFrame                 # 穩定支線（FSM / 計數 / 顯示）
    pose_l0: PoseFrame              # 延遲支線（L0 偵測器，W4）
    infer_ms: float
    kp_conf: float = 0.0
    torso_px: float = float("nan")
    torso_m: float = float("nan")
    kp_px_corrected: np.ndarray | None = None   # 穩定支線、翻滾角校正後的等比例像素座標
    body: BodyFrame | None = None
    view: ViewEstimate | None = None
    knee_deg: float | None = None
    knee_conf: float = 0.0
    torso_lean_deg: float | None = None
    calib_status: str = "none"      # none | collecting | ok | failed:<reason>
    features: dict = field(default_factory=dict)   # name → Feature | None（T2.1；features/core.py）
    extras: dict = field(default_factory=dict)

    def feature(self, name: str) -> float | None:
        f = self.features.get(name)
        return None if f is None else f.value


class _PoseFilter:
    """把同一組 One Euro 參數同時套在 2D（軀幹長正規化）與 3D 上。"""

    def __init__(self, cfg, min_vis: float):
        self.f2d = make_filter(cfg)
        self.f3d = make_filter(cfg)
        self.min_vis = min_vis

    def reset(self) -> None:
        self.f2d.reset()
        self.f3d.reset()

    def __call__(self, pose: PoseFrame, scale_px: float) -> PoseFrame:
        valid = (pose.vis >= self.min_vis)[:, None]
        px = pose.kp2d_px() / scale_px
        px_f = self.f2d(px, pose.ts, valid) * scale_px
        w, h = pose.image_wh
        kp2d = px_f / np.array([w, h])
        kp3d = None if pose.kp3d is None else self.f3d(pose.kp3d, pose.ts, valid)
        return pose.replace(kp2d=kp2d, kp3d=kp3d)


class Tier1Pipeline:
    def __init__(self, cfg: AppCfg, backend: PoseBackend):
        self.cfg = cfg
        self.backend = backend
        self.J = joints(backend.skeleton)
        fc = cfg.filtering
        self.stable = _PoseFilter(fc.one_euro, fc.min_visibility)
        self.l0 = _PoseFilter(fc.l0_branch, fc.min_visibility)
        self.scale_px = RollingMedian(cfg.geometry.scale_window_s)
        self.scale_m = RollingMedian(cfg.geometry.scale_window_s)
        self.calibration: Calibration | None = None
        self._calibrator: StandingCalibrator | None = None
        self._calib_until = 0.0
        self.calib_status = "none"
        self._last_ok_ts: float | None = None

    # ─────────────── 校準控制 ───────────────
    def start_calibration(self, now_ts: float) -> None:
        g = self.cfg.geometry.calibration
        self._calibrator = StandingCalibrator(max_torso_tilt_deg=g.max_torso_tilt_deg)
        self._calib_until = now_ts + g.standing_s
        self.calib_status = "collecting"

    def set_calibration(self, calib: Calibration) -> None:
        self.calibration = calib
        self.calib_status = "ok"

    def _feed_calibration(self, pose: PoseFrame) -> None:
        if self._calibrator is None:
            return
        self._calibrator.add(pose)
        if pose.ts >= self._calib_until:
            try:
                self.set_calibration(self._calibrator.finish())
            except CalibrationError as e:
                self.calib_status = f"failed:{e.reason}"
            self._calibrator = None

    # ─────────────── 主步驟 ───────────────
    def step(self, raw: RawFrame) -> FrameState:
        t0 = time.perf_counter()
        with PROF["infer"]:
            pose_raw = self.backend.infer(raw)
        infer_ms = (time.perf_counter() - t0) * 1000.0

        if not pose_raw.ok:
            if self._last_ok_ts is not None and raw.ts - self._last_ok_ts > RESET_GAP_S:
                self.stable.reset()
                self.l0.reset()
            return FrameState(raw, pose_raw, pose_raw, pose_raw, infer_ms,
                              calib_status=self.calib_status)
        self._last_ok_ts = raw.ts
        J = self.J

        with PROF["filter"]:
            tl_px = self.scale_px.update(raw.ts, torso_length(pose_raw.kp2d_px(), J))
            if pose_raw.kp3d is not None:
                self.scale_m.update(raw.ts, torso_length(pose_raw.kp3d, J))
            pose = self.stable(pose_raw, tl_px)
            pose_l0 = self.l0(pose_raw, tl_px)

        with PROF["geometry"]:
            core = [J.shoulder_left, J.shoulder_right, J.hip_left, J.hip_right,
                    J.knee_left, J.knee_right, J.ankle_left, J.ankle_right]
            kp_conf = float(np.mean(pose_raw.vis[core]))
            px = pose.kp2d_px()
            if self.calibration is not None:
                px = self.calibration.correct_roll(px)
            body = body_frame(pose.kp3d, J) if pose.kp3d is not None else None
            lean = None
            g_up = None
            if self.calibration is not None and self.calibration.gravity_up is not None:
                g_up = np.asarray(self.calibration.gravity_up)
            if g_up is not None and pose.kp3d is not None:
                sh = (pose.kp3d[J.shoulder_left] + pose.kp3d[J.shoulder_right]) / 2
                hp = (pose.kp3d[J.hip_left] + pose.kp3d[J.hip_right]) / 2
                lean = self.calibration.gravity.tilt_from_vertical_deg(sh - hp)
            ref = self.calibration.shoulder_torso_ratio if self.calibration else None
            view = estimate_view(px, pose.kp3d, J, ref, self.cfg.geometry.view.disagree_deg,
                                 kp_conf, g_up, lean)
            self._feed_calibration(pose_raw)

        with PROF["features"]:
            ctx = FeatureContext(px=px, vis=pose.vis, J=J, kp3d=pose.kp3d, gravity_up=g_up,
                                 min_vis=self.cfg.filtering.min_visibility)
            feats = compute_all(ctx)
        knee = feats.get("knee_angle")

        return FrameState(raw=raw, pose_raw=pose_raw, pose=pose, pose_l0=pose_l0,
                          infer_ms=infer_ms, kp_conf=kp_conf, torso_px=tl_px,
                          torso_m=self.scale_m.value, kp_px_corrected=px, body=body, view=view,
                          knee_deg=None if knee is None else knee.value,
                          knee_conf=0.0 if knee is None else knee.conf, torso_lean_deg=lean,
                          calib_status=self.calib_status, features=feats)


CSV_COLUMNS = ("ts", "frame_idx", "ok", "infer_ms", "kp_conf", "phi", "phi_a", "phi_b",
               "view_conf", "roll_deg", "torso_px", "torso_m", "knee_deg", "knee_conf",
               "torso_lean_deg", "fwd_x", "fwd_y", "fwd_z")


def csv_row(st: FrameState, roll: float | None) -> list:
    v = st.view
    f = st.body.forward if (st.body is not None and st.body.valid) else (np.nan,) * 3
    return [f"{st.raw.ts:.4f}", st.raw.frame_idx, int(st.pose_raw.ok), f"{st.infer_ms:.2f}",
            f"{st.kp_conf:.3f}",
            *(f"{x:.2f}" for x in ((v.phi, v.phi_a, v.phi_b) if v else (np.nan,) * 3)),
            f"{v.conf:.3f}" if v else "nan",
            f"{roll:.2f}" if roll is not None else "nan",
            f"{st.torso_px:.2f}", f"{st.torso_m:.4f}",
            f"{st.knee_deg:.2f}" if st.knee_deg is not None else "nan", f"{st.knee_conf:.3f}",
            f"{st.torso_lean_deg:.2f}" if st.torso_lean_deg is not None else "nan",
            *(f"{x:.4f}" for x in f)]
