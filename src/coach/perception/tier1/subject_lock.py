"""Conservative, session-local subject continuity using geometry and torso colour.

No face recognition, identities, image storage, or external inference. When two
people pass nearby, continue on a confident match. Only abstain when the
subject is actually lost or continuity is uncertain.
A missing person is never silently replaced by the biggest remaining detection.
The one exception: before anything has been counted (``allow_relock``), a subject lost for
``relock_after_s`` is forgotten and the only person in view is acquired again. Otherwise somebody
who was locked while standing and lost for a moment while lying down stays lost for the whole set.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from coach.perception.skeletons import MEDIAPIPE33

J = MEDIAPIPE33
_CORE = (J.shoulder_left, J.shoulder_right, J.hip_left, J.hip_right)
_CONFIRM_FRAMES = 3


@dataclass
class Subject:
    center: np.ndarray
    scale: float
    colour: np.ndarray | None


def describe_subject(kp: np.ndarray, vis: np.ndarray, rgb: np.ndarray) -> Subject | None:
    """Return a compact descriptor only when the torso is observable."""
    if kp.shape != (J.n_joints, 2) or vis.shape != (J.n_joints,):
        return None
    if not np.isfinite(kp).all() or not np.isfinite(vis).all():
        return None
    # Side views often hide the far shoulder or hip. A well-observed near
    # side is enough to maintain the lock without penalising push-ups/planks.
    if (max(vis[J.shoulder_left], vis[J.shoulder_right]) < 0.50
            or max(vis[J.hip_left], vis[J.hip_right]) < 0.50
            or np.mean(vis[list(_CORE)]) < 0.40):
        return None
    h, w = rgb.shape[:2]
    px = kp * (w, h)
    sh = (px[J.shoulder_left] + px[J.shoulder_right]) / 2
    hip = (px[J.hip_left] + px[J.hip_right]) / 2
    center = (sh + hip) / 2
    scale = float(np.linalg.norm(sh - hip))
    if not np.isfinite(scale) or scale < max(8, h * 0.025):
        return None
    if not (0 <= center[0] < w and 0 <= center[1] < h):
        return None

    # Sample only a small central torso patch, not the face/background or full frame.
    radius = max(3, int(scale * 0.12))
    x, y = center.astype(int)
    patch = rgb[max(0, y-radius):min(h, y+radius+1):2,
                max(0, x-radius):min(w, x+radius+1):2]
    colour = None
    if patch.size and patch.ndim == 3 and patch.shape[2] == 3:
        # Soft colour bins avoid a hard change when automatic webcam
        # exposure nudges a pixel across a quantisation boundary.
        v = patch.reshape(-1, 3).astype(float) * (3.0 / 255.0)
        low = np.floor(v).astype(int)
        high = np.minimum(low + 1, 3)
        frac = v - low
        colour = np.zeros(64)
        for r in (0, 1):
            for g in (0, 1):
                for b in (0, 1):
                    choose = np.array([r, g, b], dtype=bool)
                    bins = np.where(choose, high, low)
                    weight = np.prod(np.where(choose, frac, 1-frac), axis=1)
                    code = bins[:, 0] * 16 + bins[:, 1] * 4 + bins[:, 2]
                    colour += np.bincount(code, weights=weight, minlength=64)
        colour /= colour.sum()
    return Subject(center, scale, colour)


def _colour_distance(a: Subject, b: Subject) -> float | None:
    if a.colour is None or b.colour is None:
        return None
    return float(np.sqrt(max(0.0, 1.0 - np.sum(np.sqrt(a.colour * b.colour)))))


def _distance(a: Subject, b: Subject) -> float:
    return float(np.linalg.norm(a.center - b.center) / max(a.scale, b.scale))


def _match(a: Subject, b: Subject, max_distance: float, reacquiring: bool) -> float | None:
    distance = _distance(a, b)
    scale = abs(float(np.log(b.scale / a.scale)))
    colour = _colour_distance(a, b)
    if distance > max_distance or scale > 0.58:
        return None
    if colour is not None and colour > (0.64 if reacquiring else 0.78):
        return None
    # After an interruption no broad location-only reassignment is allowed.
    if reacquiring and colour is None and distance > 0.30:
        return None
    return distance + 0.65 * scale + 0.8 * (colour or 0.0)


class SubjectLock:
    def __init__(self, relock_after_s: float = 1.5):
        self.relock_after_s = relock_after_s     # 0 = never
        self.allow_relock = False                # set every frame by the owner of the session
        self.last: Subject | None = None
        self.last_ts: float | None = None
        self.velocity = np.zeros(2)
        self.pending: Subject | None = None
        self.confirmed = 0
        self.paused = True
        self.status = "acquiring"

    def miss(self, status: str) -> None:
        self.paused = True
        self.status = status
        self.pending = None
        self.confirmed = 0

    def release(self) -> None:
        """Forget the subject on request; the next person who is alone in view is acquired as usual."""
        self.last = self.last_ts = None
        self.velocity = np.zeros(2)
        self.miss("acquiring")

    def choose(self, candidates: list[Subject | None], ts: float) -> int | None:
        valid = [(i, s) for i, s in enumerate(candidates) if s is not None]
        if (self.allow_relock and self.relock_after_s > 0 and self.last is not None and self.paused
                and len(candidates) == len(valid) == 1 and ts - self.last_ts >= self.relock_after_s):
            self.last, self.last_ts = None, None
            self.pending, self.confirmed = None, 0
        if not valid:
            self.miss("lost" if self.last is not None else "acquiring")
            return None
        # Once locked, an incomplete secondary skeleton is not itself a reason
        # to pause. At acquisition require just one detected, observable person.
        if self.last is None:
            if len(candidates) != 1:
                self.miss("ambiguous")
                return None
            i, best = valid[0]
            if self.pending is None or _match(self.pending, best, 0.55, False) is None:
                self.pending, self.confirmed = best, 1
            else:
                self.pending, self.confirmed = best, self.confirmed + 1
            if self.confirmed < _CONFIRM_FRAMES:
                self.status = "acquiring"
                return None
        else:
            # Permit normal movement but cap the search after a longer loss. Never
            # enlarge it to the entire frame or choose a new person by default.
            dt = max(0.0, ts - self.last_ts)
            radius = 0.65 + min(dt, 0.45) * 1.1
            predicted = self.last.center + self.velocity * min(dt, 0.18)
            matched = [(score + 0.45 * float(np.linalg.norm(s.center - predicted)
                                             / self.last.scale), i, s)
                       for i, s in valid
                       if (score := _match(self.last, s, radius, self.paused)) is not None]
            if not matched:
                self.miss("lost")
                return None
            matched.sort(key=lambda item: item[0])
            score, i, best = matched[0]
            # Mere proximity is not a failure. The original target can be
            # tracked even if another skeleton passes right beside them.
            tie = len(matched) > 1 and matched[1][0] - score < 0.28
            if tie:
                self.miss("ambiguous")
                return None
            if self.paused:
                if self.pending is None or _match(self.pending, best, 0.45, True) is None:
                    self.pending, self.confirmed = best, 1
                else:
                    self.pending, self.confirmed = best, self.confirmed + 1
                if self.confirmed < _CONFIRM_FRAMES:
                    self.status = "reacquiring"
                    return None

        if self.last is not None and not self.paused and ts > self.last_ts:
            velocity = (best.center - self.last.center) / (ts - self.last_ts)
            speed = float(np.linalg.norm(velocity))
            velocity *= min(1.0, 3.5 * best.scale / max(speed, 1.0))
            self.velocity = 0.65 * self.velocity + 0.35 * velocity
        else:
            self.velocity = np.zeros(2)
        # Update geometry continuously, but adapt colour slowly. This prevents
        # one partly occluded frame from replacing the appearance reference.
        if self.last is not None and self.last.colour is not None and best.colour is not None:
            best = Subject(best.center, best.scale, 0.92 * self.last.colour + 0.08 * best.colour)
        self.last = best
        self.last_ts = ts
        self.pending, self.confirmed = None, 0
        self.status = "locked"
        self.paused = False
        return i
