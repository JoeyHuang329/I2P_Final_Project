"""T2.4 擬合工具的純函式部分（切分、標籤、閾值）。"""

import importlib.util

import numpy as np
import pytest

from coach.core.paths import REPO_ROOT

spec = importlib.util.spec_from_file_location("fit_fsm", REPO_ROOT / "tools" / "fit_fsm.py")
fit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fit)


def test_rep_labels():
    assert fit.rep_labels("normal") == "normal"
    assert fit.rep_labels("half") == "half"
    assert fit.rep_labels("pattern:FFH") == ["normal", "normal", "half"]
    assert fit.rep_labels("pattern:ffh") == ["normal", "normal", "half"]
    assert fit.rep_labels("pattern:FXH") is None
    assert fit.rep_labels("error:SQ_VALGUS") is None


def test_best_threshold_separable_and_overlap():
    c, err, note = fit.best_threshold(np.array([75, 80, 85.0]), np.array([120, 130.0]))
    assert c == pytest.approx(102.5) and err == 0 and "separable" in note
    c, err, note = fit.best_threshold(np.array([75, 80, 110.0]), np.array([100, 130.0]))
    assert err == 1 and "OVERLAP" in note
    assert np.isnan(fit.best_threshold(np.array([]), np.array([120.0]))[0])


def test_segment_counts_last_rep_at_end_of_recording():
    fps = 30
    t = np.arange(0, 1.5 + 2.5 * 4, 1 / fps)
    depth = np.array([1, 1, 0.45, 1])
    sig = np.full_like(t, 178.0)
    m = t >= 1.5
    k = ((t[m] - 1.5) // 2.5).astype(int)
    ph = ((t[m] - 1.5) % 2.5) / 2.5
    sig[m] = 178 - 100 * depth[k] * (0.5 - 0.5 * np.cos(2 * np.pi * ph))
    reps = fit.segment(t, sig)
    assert [round(r["min"]) for r in reps] == [78, 78, 133, 78]
    assert all(0.7 < r["ecc_s"] < 1.3 for r in reps)          # 起點 = 離頂端 10°


def test_segment_skips_rep_cut_by_end_of_recording():
    fps = 30
    t = np.arange(0, 3.0, 1 / fps)
    sig = np.where(t < 1.5, 178.0, 178 - 100 * (0.5 - 0.5 * np.cos(2 * np.pi * (t - 1.5) / 2.5)))
    assert fit.segment(t, sig) == []                    # 在最低點附近就結束：不算
