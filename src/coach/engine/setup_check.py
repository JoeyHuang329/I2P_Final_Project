"""架機檢核器（T2.6；04 §4.4）：每一組開始前，六項全部通過並維持 hold_s 秒才放行。

    1 full_body   全身入鏡：該動作需要的關節都可見，且離畫面邊界 ≥ margin
    2 distance    距離適中：人體在畫面中的佔比（高、寬取大者）在 body_extent 內
    3 level       相機水平：|roll| ≤ max_roll_deg（有站立校準用校準值；否則站姿動作用即時估計）
    4 view        視角符合：|φ| 落在這一組要求的視角區間（frontal / oblique / lateral）
    5 lighting    光線充足：人體範圍平均亮度 ≥ min_luma
    6 steady      保持不動：可靠關節的短時間位移 ≤ max_jitter（軀幹長單位）
                  ★ v1 包 C 從 lighting 拆出來：W3 把兩者放在同一格，使用者一動「光線」就失敗，
                    以為是燈光問題（Day 1 實機回報）。光線差時抖動也會變大，所以兩格常一起亮。
    7 single      背景無他人：n_persons == 1（需要 perception.tier1.num_poses ≥ 2 才判得出來；
                  num_poses = 1 時只看得到一個人 → 顯示 unknown「沒看」，而不是假裝檢查過）

每一項回傳 pass / fail / unknown。unknown 不擋放行（例如伏地挺身預備姿勢時無法即時量翻滾角），
但會顯示在清單上，讓使用者知道系統「沒看」。

檢核器只讀 FrameState，不改任何東西；UI 端用 reason 代碼查 i18n（W3），目前直接顯示英文。
"""

from __future__ import annotations

import collections
from dataclasses import dataclass, field

import numpy as np

from coach.app.pipeline import FrameState
from coach.geometry.calibration import image_roll_deg

STANDING = {"squat", "burpee", "jack"}           # 預備姿勢是站著的動作：可以即時估翻滾角

REQUIRED = {
    "squat": ("shoulder", "hip", "knee", "ankle"),
    "burpee": ("shoulder", "elbow", "wrist", "hip", "knee", "ankle"),
    "jack": ("shoulder", "elbow", "wrist", "hip", "knee", "ankle"),
    "leg_raise": ("shoulder", "hip", "knee", "ankle"),
    "pushup": ("shoulder", "elbow", "wrist", "hip", "ankle"),
    "plank": ("shoulder", "elbow", "hip", "ankle"),
}


@dataclass(frozen=True)
class CheckResult:
    name: str
    status: str                 # pass | fail | unknown
    value: float | None = None
    target: str = ""
    reason: str = ""            # 機器可讀；UI 以此查翻譯
    lim: tuple[float, float] | None = None   # v1：合格範圍（UI 顯示「實際值／需要」）
    joints: tuple[str, ...] = ()             # v1：full_body 失敗時，是哪幾個關節（例 wrist_right）


@dataclass
class SetupReport:
    checks: list[CheckResult] = field(default_factory=list)
    all_pass: bool = False
    held_s: float = 0.0
    ready: bool = False

    def failing(self) -> list[CheckResult]:
        return [c for c in self.checks if c.status == "fail"]


class SetupValidator:
    def __init__(self, setup_cfg, exercise: str, view: str, min_vis: float = 0.5,
                 num_poses: int = 2):
        self.cfg = setup_cfg
        self.num_poses = num_poses
        self.exercise = exercise
        self.view = view
        self.min_vis = min_vis
        self._since: float | None = None
        # Raw pixel positions, masked by visibility, rather than the residual
        # between raw and filtered landmarks (filter lag is not body motion).
        self._motion: collections.deque[tuple[float, np.ndarray, float]] = collections.deque()
        self._last_sample: float | None = None

    # ─────────────── 各項檢查 ───────────────
    def _required_idx(self, st: FrameState) -> list[int]:
        from coach.perception.skeletons import joints

        J = joints(st.pose_raw.skeleton)
        out = []
        for base in REQUIRED.get(self.exercise, REQUIRED["squat"]):
            for side in ("left", "right"):
                i = getattr(J, f"{base}_{side}", None)
                if i is not None:
                    out.append(i)
        return out

    def _full_body(self, st: FrameState, idx: list[int]) -> CheckResult:
        from dataclasses import fields

        from coach.perception.skeletons import joints as _joints

        p = st.pose_raw
        J = _joints(p.skeleton)
        names = {getattr(J, f.name): f.name for f in fields(J) if getattr(J, f.name) is not None}
        # 側面視角時遠側肢體可見度本來就低：每對左右只要求較清楚的一側
        pairs = np.asarray(idx).reshape(-1, 2) if len(idx) % 2 == 0 else np.asarray(idx)[:, None]
        best = pairs[np.arange(len(pairs)), p.vis[pairs].argmax(axis=1)]
        hidden = [names.get(int(i), str(i)) for i in best if p.vis[i] < self.cfg.min_vis]
        frac = 1.0 - len(hidden) / max(len(best), 1)
        m = self.cfg.margin
        vis_idx = [i for i in idx if p.vis[i] >= self.cfg.min_vis]
        out = [names.get(int(i), str(i)) for i in vis_idx
               if not np.all((p.kp2d[i] > m) & (p.kp2d[i] < 1 - m))]
        ok = not hidden and bool(vis_idx) and not out
        reason = "" if ok else ("joints_not_visible" if hidden else "out_of_frame")
        return CheckResult("full_body", "pass" if ok else "fail", frac, "all visible, inside",
                           reason, joints=tuple(hidden or out))

    def _distance(self, st: FrameState, idx: list[int]) -> CheckResult:
        p = st.pose_raw
        sel = p.kp2d[idx][p.vis[idx] >= self.cfg.min_vis]
        if len(sel) < 4:
            return CheckResult("distance", "unknown", None, "", "too_few_joints")
        ext = float(max(np.ptp(sel[:, 0]), np.ptp(sel[:, 1])))
        lo, hi = self.cfg.body_extent
        if ext < lo:
            return CheckResult("distance", "fail", ext, f"{lo:.2f}-{hi:.2f}", "too_far", (lo, hi))
        if ext > hi:
            return CheckResult("distance", "fail", ext, f"{lo:.2f}-{hi:.2f}", "too_close", (lo, hi))
        return CheckResult("distance", "pass", ext, f"{lo:.2f}-{hi:.2f}", "", (lo, hi))

    def _level(self, st: FrameState, roll_calib: float | None) -> CheckResult:
        tgt = f"<= {self.cfg.max_roll_deg:.0f} deg"
        if roll_calib is not None:
            roll = roll_calib
        elif self.exercise in STANDING:
            # 即時估計的前提是「人站直」：蹲下時軀幹前傾會被誤當成相機歪斜
            knee = st.feature("knee_angle")
            if knee is None or knee < 160:
                return CheckResult("level", "unknown", None, tgt, "not_standing")
            from coach.perception.skeletons import joints

            roll = image_roll_deg(st.pose_raw.kp2d_px(), joints(st.pose_raw.skeleton))
        else:
            return CheckResult("level", "unknown", None, tgt, "needs_standing_calibration")
        ok = abs(roll) <= self.cfg.max_roll_deg
        return CheckResult("level", "pass" if ok else "fail", roll, tgt, "" if ok else "tilted",
                           (0.0, self.cfg.max_roll_deg))

    def _view(self, st: FrameState) -> CheckResult:
        lo, hi = self.cfg.view_ranges[self.view]
        tgt = f"{self.view} {lo:.0f}-{hi:.0f} deg"
        v = st.view
        if v is None or not np.isfinite(v.phi):
            return CheckResult("view", "unknown", None, tgt, "no_view_estimate")
        a = abs(v.phi)
        a = 180.0 - a if a > 90 else a
        ok = lo <= a <= hi
        reason = "" if ok else ("turn_more_sideways" if a < lo else "turn_more_frontal")
        return CheckResult("view", "pass" if ok else "fail", a, tgt, reason, (lo, hi))

    def _lighting(self, st: FrameState, idx: list[int]) -> CheckResult:
        p = st.pose_raw
        img = st.raw.bgr
        if img is None:                          # 手機鏡頭：亮度由手機量好送來
            return self._luma_result(st.raw.luma)
        sel = p.kp2d_px()[idx][p.vis[idx] >= self.cfg.min_vis]
        h, w = img.shape[:2]
        if len(sel) >= 2:
            x0, y0 = np.clip(sel.min(axis=0).astype(int), 0, [w - 1, h - 1])
            x1, y1 = np.clip(sel.max(axis=0).astype(int) + 1, 1, [w, h])
            roi = img[y0:y1:4, x0:x1:4]
        else:
            roi = img[::8, ::8]
        luma = float(np.mean(roi @ np.array([0.114, 0.587, 0.299]))) if roi.size else 0.0
        return self._luma_result(luma)

    def _luma_result(self, luma: float | None) -> CheckResult:
        if luma is None:
            return CheckResult("lighting", "unknown", None, f">= {self.cfg.min_luma:.0f}")
        lim = (self.cfg.min_luma, 255.0)
        if luma < self.cfg.min_luma:
            return CheckResult("lighting", "fail", luma, f">= {self.cfg.min_luma:.0f}", "too_dark", lim)
        return CheckResult("lighting", "pass", luma, f">= {self.cfg.min_luma:.0f}", "", lim)

    def _reset_motion(self) -> None:
        self._motion.clear()
        self._last_sample = None

    def _steady(self, st: FrameState, idx: list[int]) -> CheckResult:
        """Measure actual position drift, robust to landmark noise and occlusion.

        Compare median positions in short time slices, in original pixel space.
        Ignore poorly observed sides and individual outlier joints. Comparing
        across slices catches a sustained move even when the pose filter quickly
        follows it. The other setup checks and their hold duration are unchanged.
        """
        from coach.perception.skeletons import joints

        p, t = st.pose_raw, st.raw.ts
        hi = self.cfg.max_jitter
        target = f"motion <= {hi}"
        # A long pause in camera delivery is not evidence of stillness.
        if self._last_sample is not None and (t <= self._last_sample or t - self._last_sample > .6):
            self._reset_motion()
            self._since = None
        self._last_sample = t

        px = p.kp2d_px()
        conf = p.vis[idx].copy()
        valid = (conf >= max(self.cfg.min_vis, self.min_vis)) & np.isfinite(px[idx]).all(axis=1)
        conf = np.where(valid, conf, 0.)
        # A side-view user's near side can be tracked well while the far side
        # is guessed by the model. Only compare the far side if it is reliable.
        scores = conf.reshape(-1, 2)
        best = scores.max(axis=1, keepdims=True)
        valid &= ((scores >= best - .20) | (scores >= .80)).ravel()
        pts = np.where(valid[:, None], px[idx], np.nan)

        # Estimate scale from a visible shoulder/hip pair. Bad far-side
        # coordinates must not distort the denominator either.
        J = joints(p.skeleton)
        scales = []
        for side in ("left", "right"):
            sh, hp = getattr(J, f"shoulder_{side}"), getattr(J, f"hip_{side}")
            if min(p.vis[sh], p.vis[hp]) >= max(self.cfg.min_vis, self.min_vis):
                size = float(np.linalg.norm(px[sh] - px[hp]))
                if np.isfinite(size) and size > 5:
                    scales.append(size)
        scale = float(np.median(scales)) if scales else st.torso_px
        if valid.sum() < 3 or not np.isfinite(scale) or scale <= 5:
            self._motion.clear()
            return CheckResult("steady", "fail", None, target, "too_few_joints", (0., hi))

        self._motion.append((t, pts, scale))
        while self._motion and t - self._motion[0][0] > .78:
            self._motion.popleft()

        # Do not judge the startup frame as motion. The separate setup hold
        # timer still requires continuous observations before starting.
        if len(self._motion) < 2 or t - self._motion[0][0] < .30:
            return CheckResult("steady", "pass", 0., target, "", (0., hi))

        times = np.array([row[0] for row in self._motion])
        points = np.stack([row[1] for row in self._motion])
        scale = float(np.median([row[2] for row in self._motion]))
        # Median positions in two or three consecutive time slices reject
        # single-frame spikes, but detect both drift and repeated movement.
        n_bins = 3 if len(times) >= 9 else 2
        edges = np.linspace(times[0], t + 1e-6, n_bins + 1)
        medians = []
        for lo, end in zip(edges[:-1], edges[1:], strict=True):
            chunk = points[(times >= lo) & (times < end)]
            mid = np.full_like(pts, np.nan)
            if len(chunk):
                visible = np.isfinite(chunk).all(axis=2).sum(axis=0)
                usable = visible >= max(1, (len(chunk) + 1) // 2)
                if usable.any():
                    mid[usable] = np.nanmedian(chunk[:, usable], axis=0)
            medians.append(mid)

        motions = []
        for a in range(len(medians)):
            for b in range(a + 1, len(medians)):
                delta = np.linalg.norm(medians[a] - medians[b], axis=1)
                delta = delta[np.isfinite(delta)]
                if len(delta) >= 3:
                    # A single unreliable landmark cannot decide the check.
                    motions.append(float(np.percentile(delta, 75)) / scale)
        if not motions:
            return CheckResult("steady", "fail", None, target, "too_few_joints", (0., hi))
        j = max(motions)
        ok = j <= hi
        return CheckResult("steady", "pass" if ok else "fail", j, target,
                           "" if ok else "unstable_keypoints", (0., hi))

    def _single(self, st: FrameState) -> CheckResult:
        n = st.pose_raw.n_persons
        # With a locked, unambiguous live target, other detected people do not
        # prevent setup, prescription checks or a two-stage turn.
        if st.pose_raw.tracking_status == "locked" and st.pose_raw.ok:
            return CheckResult("single_person", "pass", n, "locked")
        if n == 1 and self.num_poses < 2:
            return CheckResult("single_person", "unknown", 1, "1", "single_pose_mode")
        if n == 1:
            return CheckResult("single_person", "pass", 1, "1")
        return CheckResult("single_person", "fail", n, "1",
                           "nobody" if n == 0 else "others_in_frame")

    # ─────────────── 主函式 ───────────────
    def step(self, st: FrameState, roll_calib: float | None = None) -> SetupReport:
        if not st.pose_raw.ok:
            self._since = None
            self._reset_motion()
            checks = [CheckResult("full_body", "fail", 0.0, "", "nobody"),
                      self._single(st)]
            return SetupReport(checks=checks)
        idx = self._required_idx(st)
        checks = [self._full_body(st, idx), self._distance(st, idx), self._level(st, roll_calib),
                  self._view(st), self._lighting(st, idx), self._steady(st, idx), self._single(st)]
        all_pass = all(c.status != "fail" for c in checks)
        t = st.raw.ts
        if all_pass:
            self._since = t if self._since is None else self._since
        else:
            self._since = None
        held = 0.0 if self._since is None else t - self._since
        return SetupReport(checks=checks, all_pass=all_pass, held_s=held,
                           ready=all_pass and held >= self.cfg.hold_s)
