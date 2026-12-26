"""Ordered burpee detector: no rep without crouch, plank, return, and landing.

The push-up card also requires a low plank followed by a high plank. The
no-jump card completes on a grounded stand. Foot height is measured in the
camera image relative to the initial standing baseline, not hip-relative 3D.
"""
from __future__ import annotations

from enum import StrEnum

import numpy as np

from coach.engine.fsm import FsmEvent, GapLog, RepResult
from coach.features.core import Missing
from coach.perception.skeletons import joints

ANKLE_MIN_VIS = .5             # 離地高度要靠兩腳踝，兩邊都要看得到


class BurpeePhase(StrEnum):
    SETUP = "SETUP"
    READY = "BURPEE_READY"
    CROUCH = "BURPEE_CROUCH"
    PLANK = "BURPEE_PLANK"
    LOW = "BURPEE_LOW"
    PUSHED = "BURPEE_PUSHED"
    RETURN = "BURPEE_RETURN"
    STAND = "BURPEE_STAND"
    AIR = "BURPEE_AIR"


class BurpeeFSM:
    def __init__(self, cfg, mode: str):
        self.cfg = cfg
        self.mode = mode
        self.phase = BurpeePhase.SETUP
        self.reps_valid = self.reps_attempted = 0
        self.last_rep: RepResult | None = None
        self._floor: np.ndarray | None = None
        self._scale = 1.
        self._pending: tuple[str, float] | None = None
        self._start: float | None = None
        self._t_min = 0.
        self._min = 180.
        self._last_seen: float | None = None
        self._gap = GapLog()

    @property
    def in_rep(self) -> bool:
        return self._start is not None

    def _held(self, key: str, cond: bool, t: float, dwell=.07) -> bool:
        if not cond:
            self._pending = None
            return False
        if self._pending is None or self._pending[0] != key:
            self._pending = (key, t)
        return t - self._pending[1] >= dwell

    def _go(self, phase, t, ev):
        if phase != self.phase:
            ev.append(FsmEvent("phase", t, self.phase.value, phase.value))
            self.phase = phase
        self._pending = None

    def _finish(self, t, reason, ev, cause=None):
        if self._start is not None:
            self.reps_attempted += 1
            reasons = (reason,) if reason else ()
            rep = RepResult(self.reps_attempted, not reasons, reasons, self._start, t,
                            self._t_min, self._min, 180., max(0., self._t_min-self._start),
                            0., max(0., t-self._t_min), cause=cause, stage=self.phase.value)
            self.last_rep = rep
            self.reps_valid += int(rep.valid)
            ev.append(FsmEvent("rep", t, rep=rep))
        self._start = None
        self._go(BurpeePhase.SETUP, t, ev)

    def interrupt_tracking(self, t: float, why: Missing | None = None) -> list[FsmEvent]:
        ev: list[FsmEvent] = []
        why = why or Missing(t=t)
        self._finish(t, why.code, ev, why)
        self._last_seen = None
        self._gap.clear()
        return ev

    def update_frame(self, st, t: float) -> list[FsmEvent]:
        ev: list[FsmEvent] = []
        value = st.feature("burpee_posture") if st.pose_raw.ok else None
        J = joints(st.pose.skeleton)
        ankle = [J.ankle_left, J.ankle_right]
        vis, name = min((float(st.pose.vis[i]), n) for i, n in zip(ankle, ("ankle_left", "ankle_right"), strict=True))
        if (value is None or st.kp_px_corrected is None
                or vis < ANKLE_MIN_VIS
                or not np.isfinite(st.kp_px_corrected[ankle]).all()):
            self._pending = None
            if value is None:
                why = st.why("burpee_posture")
            elif vis < ANKLE_MIN_VIS:
                why = Missing(joint=name, measured=vis, limit=ANKLE_MIN_VIS, unit="visibility")
            else:
                why = Missing()
            self._gap.add(t, why)
            if self._last_seen is not None and t-self._last_seen > self.cfg.max_gap_s:
                return self.interrupt_tracking(t, self._gap.cause())
            return ev
        self._last_seen = t
        self._gap.seen(t)
        feet = st.kp_px_corrected[ankle, 1]
        stage = int(value)
        if self._start is not None:
            knee = st.feature("knee_angle")
            if knee is not None and knee < self._min:
                self._min, self._t_min = knee, t
            if t-self._start > self.cfg.max_rep_s:
                self._finish(t, "TIMEOUT", ev)
                return ev
        if self.phase is BurpeePhase.SETUP:
            if self._held("stand", stage == 0, t, .12):
                self._floor = feet.copy()
                self._scale = max(10., float(st.torso_px))
                self._go(BurpeePhase.READY, t, ev)
            return ev
        ground = self._floor is not None and np.max(np.abs(feet-self._floor)) <= .16*self._scale
        airborne = (self._floor is not None
                    and np.min(self._floor-feet) >= .10*self._scale)

        if self.phase is BurpeePhase.READY:
            if stage == 0 and ground:
                self._floor = .90*self._floor + .10*feet
            if self._held("crouch", stage == 1, t):
                self._start = self._t_min = t
                self._min = st.feature("knee_angle") or 180.
                self._go(BurpeePhase.CROUCH, t, ev)
        elif self.phase is BurpeePhase.CROUCH:
            if stage == 0 and self._held("early_stand", True, t):
                self._finish(t, "HALF_REP", ev)
            elif stage != 0 and self._held("plank", stage == 2, t):
                self._go(BurpeePhase.PLANK, t, ev)
        elif self.phase is BurpeePhase.PLANK:
            if self.mode == "pushup":
                if stage == 3 and self._held("low", True, t):
                    self._go(BurpeePhase.LOW, t, ev)
                elif stage == 1 and self._held("skip_pushup", True, t):
                    self._finish(t, "HALF_REP", ev)
                elif stage not in (1,3):
                    self._pending = None
            elif self._held("return", stage == 1, t):
                self._go(BurpeePhase.RETURN, t, ev)
        elif self.phase is BurpeePhase.LOW:
            if self._held("push", stage == 2, t):
                self._go(BurpeePhase.PUSHED, t, ev)
        elif self.phase is BurpeePhase.PUSHED:
            if self._held("return", stage == 1, t):
                self._go(BurpeePhase.RETURN, t, ev)
        elif self.phase is BurpeePhase.RETURN:
            if self.mode == "no_jump":
                if self._held("stand", stage == 0 and ground, t):
                    self._finish(t, None, ev)
            elif stage == 0:
                self._go(BurpeePhase.STAND, t, ev)
        elif self.phase is BurpeePhase.STAND:
            if stage == 0 and airborne:
                self._go(BurpeePhase.AIR, t, ev)
            elif self._held("skip_jump", stage == 1, t):
                self._finish(t, "HALF_REP", ev)
                # Already crouching: this is the start of the next rep, not a return to SETUP.
                self._start = self._t_min = t
                self._min = st.feature("knee_angle") or 180.
                self._go(BurpeePhase.CROUCH, t, ev)
        elif self.phase is BurpeePhase.AIR:
            if self._held("land", stage == 0 and ground, t, .04):
                self._finish(t, None, ev)
        return ev
