"""偵測器的五道閘（T3.7；W4 抽成 Guarded 前的最小版本）。"""

import pytest

from coach.core.config import DetectorCfg
from coach.engine.detectors import build_detectors
from coach.engine.detectors.pl_sag import build_pl_sag

FPS = 30.0


@pytest.fixture
def det():
    cfg = DetectorCfg(enabled=True, level="L0", exercises=["plank"], cue="cue_pl_sag",
                      confirm_ms=80, cooldown_s=4.0, min_kp_conf=0.4, degraded_relax=1.25,
                      thresholds={"max_deg": 8.0})
    return build_pl_sag(cfg)


def feed(d, values, t0=0.0, **kw):
    kw = {"phase_ok": True, "view_mode": "full", "kp_conf": 0.9} | kw
    out = []
    for i, v in enumerate(values):
        r = d.step(v, t0 + i / FPS, **kw)
        if r is not None:
            out.append(r)
    return out


def test_fires_after_confirm_window(det):
    hits = feed(det, [0.0] * 10 + [12.0] * 10)
    assert len(hits) == 1
    h = hits[0]
    assert h.code == "PL_SAG" and h.level == "L0" and h.cue == "cue_pl_sag"
    # 80 ms 確認窗：第一個超標幀 t=10/30，確認在 ≥ 80 ms 後的第一幀
    assert h.t_confirm - h.t_onset == pytest.approx(3 / FPS, abs=1e-9)
    assert h.view_mode == "full" and h.threshold == 8.0


def test_single_frame_spike_ignored(det):
    assert feed(det, [0.0, 0.0, 20.0, 0.0, 0.0, 20.0, 0.0]) == []


def test_cooldown(det):
    hits = feed(det, [12.0] * int(10 * FPS))
    assert len(hits) == 3                       # t ≈ 0.1, 4.1, 8.1 s


def test_phase_gate(det):
    assert feed(det, [15.0] * 30, phase_ok=False) == []
    assert det.n_suppressed["phase"] == 30


def test_view_off_silences(det):
    assert feed(det, [15.0] * 30, view_mode="off") == []


def test_degraded_view_relaxes_threshold(det):
    assert feed(det, [9.0] * 30, view_mode="degraded") == []           # 9 < 8 × 1.25
    hits = feed(det, [11.0] * 30, t0=10, view_mode="degraded")
    assert len(hits) == 1 and hits[0].threshold == 10.0 and hits[0].confidence < 0.6


def test_low_keypoint_confidence_silences(det):
    assert feed(det, [15.0] * 30, kp_conf=0.3) == []


def test_missing_signal_resets_onset(det):
    assert feed(det, [12.0, 12.0, None, 12.0, 12.0]) == []


def test_pike_is_not_sag(det):
    assert feed(det, [-20.0] * 30) == []


def test_build_detectors_filters_by_exercise():
    from coach.core.config import load_config

    cfg = load_config(profile="synthetic")
    assert set(build_detectors(cfg.engine, "plank")) == {"PL_SAG"}
    # v1：深蹲有 SQ_VALGUS、伏地挺身有 PU_SAG；變化卡可以只開其中幾個
    assert set(build_detectors(cfg.engine, "squat")) == {"SQ_VALGUS"}
    assert set(build_detectors(cfg.engine, "pushup")) == {"PU_SAG"}
    assert build_detectors(cfg.engine, "pushup", only=[]) == {}


def test_pl_sag_uses_card_signal_override():
    """pl_knee: shins on the floor, so the body line must be shoulder–hip–knee."""
    from coach.catalog import load_catalog
    from coach.core.config import load_config
    from coach.engine.detectors import build_detectors

    cfg = load_config(profile="synthetic")
    knee = load_catalog()["pl_knee"]
    dets = build_detectors(cfg.engine, "plank", only=knee.detectors,
                           overrides=knee.detector_overrides)
    assert dets["PL_SAG"].signal == "body_line_knee_deg"
    std = load_catalog()["pl_std"]
    dets = build_detectors(cfg.engine, "plank", only=std.detectors,
                           overrides=std.detector_overrides)
    assert dets["PL_SAG"].signal == "body_line_deg"
