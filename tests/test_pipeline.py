"""端到端（合成來源）：校準 → 視角 → 膝角，誤差全部可量化。"""

import numpy as np
import pytest

from coach.app.pipeline import Tier1Pipeline
from coach.core.config import load_config
from coach.core.registry import FRAME_SOURCES, POSE_BACKENDS
from coach.plugins import load_all
from coach.sim.rig import RigParams, render
from coach.source.base import RawFrame


def _pipe(**cli):
    load_all()
    cfg = load_config(profile="synthetic", cli=[f"{k}={v}" for k, v in cli.items()])
    return cfg, Tier1Pipeline(cfg, POSE_BACKENDS.build(cfg.perception.tier1))


def _feed(pipe, params, n, t0=0.0, rng=None):
    st = None
    for i in range(n):
        t = t0 + i / 30
        truth = render(params, t=t, frame_idx=i, rng=rng, noise_px=1.0 if rng else 0.0)
        st = pipe.step(RawFrame(ts=t, bgr=np.zeros((1, 1, 3), np.uint8), frame_idx=i,
                                truth={"pose": truth}))
    return st


def test_calibration_then_side_view():
    _, pipe = _pipe()
    pipe.start_calibration(0.0)
    _feed(pipe, RigParams(yaw_deg=0, roll_deg=5), 120, rng=np.random.default_rng(0))
    assert pipe.calib_status == "ok"
    assert pipe.calibration.roll_deg == pytest.approx(5, abs=1)
    st = _feed(pipe, RigParams(yaw_deg=90, roll_deg=5), 60, t0=5.0,
               rng=np.random.default_rng(1))
    assert st.view.phi == pytest.approx(90, abs=10)
    assert st.view.calibrated


@pytest.mark.parametrize("squat,expected", [(0.0, 180.0), (0.5, 127.5), (1.0, 75.0)])
def test_knee_angle_side_view_matches_truth(squat, expected):
    _, pipe = _pipe()
    st = _feed(pipe, RigParams(yaw_deg=90, squat=squat), 30)
    assert st.knee_deg == pytest.approx(expected, abs=4)


def test_filter_reset_after_person_leaves():
    _, pipe = _pipe()
    _feed(pipe, RigParams(yaw_deg=0), 10)
    empty = RawFrame(ts=1.0, bgr=np.zeros((1, 1, 3), np.uint8), frame_idx=99, truth=None)
    for k in range(20):
        pipe.step(RawFrame(ts=1.0 + k / 30, bgr=empty.bgr, frame_idx=100 + k))
    assert pipe.stable.f2d.x_hat is None


def test_synthetic_source_frames_carry_truth():
    load_all()
    cfg = load_config(profile="synthetic", cli=["source.synthetic.seconds=0.5"])
    src = FRAME_SOURCES.build(cfg.source, seed=1)
    frames = list(src)
    assert len(frames) == 15 and frames[3].truth["pose"].ok
