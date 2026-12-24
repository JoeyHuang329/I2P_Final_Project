"""Full pipeline regression tests for the local no-equipment extension."""

import pytest

from coach.app.pipeline import Tier1Pipeline
from coach.app.session import SetSession
from coach.catalog import load_catalog, synthetic_overrides, variation_cli
from coach.core.config import load_config
from coach.perception.tier1.synthetic_backend import SyntheticBackend
from coach.source.synthetic import SyntheticSource

CARDS = [
    "bu_std", "bu_no_jump", "bu_pushup", "lr_double", "lr_single", "lr_bent",
    "jj_std", "jj_step", "jj_cross",
]


def run_card(vid, *extra):
    cat = load_catalog()
    card = cat[vid]
    cfg = load_config(profile="synthetic", cli=[
        *variation_cli(vid, cat),
        f"source.synthetic.seconds={3 + 3 * card.demo['period_s'] + .4}",
        "recording.enabled=false", *extra,
    ])
    source = SyntheticSource(cfg.source, exercise=card.exercise,
                             variation=synthetic_overrides(card, cfg.source.synthetic))
    pipe = Tier1Pipeline(cfg, SyntheticBackend())
    session = SetSession(cfg)
    for raw in source:
        session.step(pipe.step(raw))
    return session.summary()


@pytest.mark.parametrize("vid", CARDS)
def test_three_complete_reps(vid):
    summary = run_card(vid)
    assert summary.setup_passed_at is not None
    assert summary.reps_valid == summary.reps_attempted == 3


@pytest.mark.parametrize("vid", CARDS)
def test_incomplete_movement_does_not_count(vid):
    summary = run_card(vid, "source.synthetic.squat_depths=[0.45]")
    assert summary.setup_passed_at is not None
    assert summary.reps_valid == 0


@pytest.mark.parametrize("vid,override", [
    ("bu_std", "burpee_mode: no_jump"),
    ("bu_pushup", "burpee_mode: standard"),
    ("lr_single", "leg_mode: double"),
    ("jj_step", "jack_mode: standard"),
    ("jj_cross", "jack_mode: standard"),
])
def test_other_variation_not_counted(vid, override):
    summary = run_card(vid, "source.synthetic.rig={" + override + "}")
    assert summary.reps_valid == 0


def test_burpee_without_the_jump_is_rejected_each_time():
    """The next crouch closes the previous rep; the last one has no next crouch to close it."""
    summary = run_card("bu_std", "source.synthetic.rig={burpee_mode: no_jump}",
                       "source.synthetic.seconds=26.4")
    assert (summary.reps_valid, summary.reps_attempted) == (0, 4)
    assert summary.invalid_reasons == {"HALF_REP": 4}
