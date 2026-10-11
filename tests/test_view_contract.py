"""視角合約（04 §5）：W2 驗收「側面站時 can_diagnose('squat','SQ_VALGUS',...) == 'off'」。"""

import pytest

from coach.engine.view_contract import ViewContract


@pytest.fixture(scope="module")
def vc():
    return ViewContract.load()


def test_acceptance_side_view_valgus_off(vc):
    assert vc.can_diagnose("squat", "SQ_VALGUS", phi=88, phi_conf=0.9) == "off"


def test_frontal_valgus_full(vc):
    assert vc.can_diagnose("squat", "SQ_VALGUS", phi=5, phi_conf=0.9) == "full"


def test_low_view_confidence_downgrades(vc):
    assert vc.can_diagnose("squat", "SQ_VALGUS", phi=5, phi_conf=0.3) == "degraded"


def test_depth_is_a_side_view_diagnosis(vc):
    assert vc.can_diagnose("squat", "SQ_SHALLOW", phi=88, phi_conf=0.9) == "full"
    assert vc.can_diagnose("squat", "SQ_SHALLOW", phi=0, phi_conf=0.9) != "full"


def test_some_code_has_degraded_band(vc):
    hits = []
    for ex in vc.table:
        for code, req in vc.table[ex].items():
            d = req["degraded"]
            if d.hi > d.lo:
                mid = (d.lo + d.hi) / 2
                if mid not in req["reliable"]:
                    hits.append(vc.can_diagnose(ex, code, mid, 0.9))
    assert hits and all(h == "degraded" for h in hits)


def test_back_to_camera_is_folded(vc):
    """φ = 175（背對）在影像上 ≈ 正面 → 與 φ = 5 同等級。"""
    assert vc.can_diagnose("squat", "SQ_VALGUS", phi=-175, phi_conf=0.9) == \
        vc.can_diagnose("squat", "SQ_VALGUS", phi=5, phi_conf=0.9)


def test_unknown_view_is_off(vc):
    assert vc.can_diagnose("squat", "SQ_VALGUS", phi=None, phi_conf=0.9) == "off"
    assert vc.can_diagnose("squat", "SQ_VALGUS", phi=float("nan"), phi_conf=0.9) == "off"


def test_unknown_code_raises(vc):
    with pytest.raises(KeyError):
        vc.can_diagnose("squat", "SQ_NOT_A_CODE", phi=0, phi_conf=1)


def test_table_ranges_are_well_formed(vc):
    for ex, codes in vc.table.items():
        assert codes, ex
        for code, req in codes.items():
            assert set(req) >= {"reliable", "degraded"}, code
            for r in req.values():
                assert 0 <= r.lo <= r.hi <= 90, (code, r)


def test_session_uses_frozen_view():
    """SetSession.can_diagnose 在凍結前一律 off（W4 偵測器不能在架機時說話）。"""
    from coach.app.session import FrozenView, SetSession
    from coach.core.config import load_config

    cfg = load_config(profile="synthetic", cli=["session.exercise=squat"])
    s = SetSession(cfg)
    assert s.can_diagnose("SQ_SHALLOW") == "off"
    s.frozen = FrozenView(phi=88, conf=0.9, t=0)
    assert s.can_diagnose("SQ_VALGUS") == "off"
    assert s.can_diagnose("SQ_SHALLOW") == "full"
