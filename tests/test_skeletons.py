import pytest

from coach.perception.skeletons import (
    COCO17,
    HALPE26,
    MEDIAPIPE33,
    PAIRS,
    edges_for,
    joints,
    lr_swap_permutation,
    requires,
)


@pytest.mark.parametrize("J", [MEDIAPIPE33, COCO17, HALPE26])
def test_indices_unique_and_in_range(J):
    idx = [getattr(J, n) for n in J.available()]
    assert len(idx) == len(set(idx))
    assert all(0 <= i < J.n_joints for i in idx)


@pytest.mark.parametrize("name", ["mediapipe33", "coco17", "halpe26"])
def test_lr_swap_is_involution(name):
    p = lr_swap_permutation(name)
    assert [p[i] for i in p] == list(range(len(p)))


def test_requires_drops_feet_on_coco():
    assert requires("mediapipe33", "heel_left", "foot_index_left")
    assert not requires("coco17", "heel_left")
    assert requires("halpe26", "heel_left")


def test_edges_skip_missing_joints():
    assert len(edges_for("coco17")) < len(edges_for("mediapipe33"))


def test_unknown_skeleton():
    with pytest.raises(KeyError):
        joints("smpl24")


def test_pairs_are_left_right():
    for a, b in PAIRS:
        assert a.endswith("_left") and b.endswith("_right")
