import numpy as np

from coach.filtering.one_euro import OneEuro, PassThrough


def _run(f, xs, dt=1 / 30, valid=None):
    return np.array([f(np.array([x]), i * dt, None if valid is None else valid[i])[0]
                     for i, x in enumerate(xs)])


def test_static_jitter_is_suppressed(rng):
    xs = 1.0 + rng.normal(0, 0.01, 300)
    out = _run(OneEuro(1.0, 0.7), xs)
    assert np.std(out[30:]) < 0.4 * np.std(xs[30:])


def test_beta_reduces_lag_on_fast_motion():
    t = np.arange(90) / 30
    xs = np.where(t > 1.0, 2.0, 0.0)          # 一個 2 軀幹長的階躍（快速動作）
    slow = _run(OneEuro(1.0, 0.0), xs)
    fast = _run(OneEuro(1.0, 0.7), xs)
    k = 30 + 3                                 # 階躍後 100 ms
    assert fast[k] > slow[k] + 0.1


def test_invalid_samples_hold_previous_estimate():
    xs = [0.0] * 10 + [5.0] * 5 + [0.0] * 5
    valid = [True] * 10 + [False] * 5 + [True] * 5
    out = _run(OneEuro(1.0, 0.7), xs, valid=np.array(valid))
    assert np.all(np.abs(out[10:15]) < 1e-9)


def test_nan_then_valid_initialises_cleanly():
    f = OneEuro()
    f(np.array([np.nan, 1.0]), 0.0)
    out = f(np.array([3.0, 1.0]), 1 / 30)
    assert out[0] == 3.0


def test_velocity_is_exposed():
    f = OneEuro()
    for i in range(30):
        f(np.array([i / 30.0]), i / 30)
    assert 0.5 < f.velocity[0] < 1.5


def test_passthrough():
    f = PassThrough()
    np.testing.assert_array_equal(f(np.array([1.0, 2.0]), 0.0), [1.0, 2.0])
