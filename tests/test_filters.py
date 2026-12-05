"""T-33: One Euro filter + prediction on synthetic sequences (30 fps)."""

import numpy as np
import pytest

from arm.core.filters import (
    IMAGE_PARAMS,
    MAX_PREDICT_MS,
    WORLD_PARAMS,
    LatencyEstimator,
    OneEuroFilter,
)

FPS, N = 30, 33
DT = 1000.0 / FPS


def _run(params, sigma, v, frames=300, seed=0, dims=3):
    rng = np.random.default_rng(seed)
    f = OneEuroFilter(params)
    t = np.arange(frames) * DT
    truth = np.zeros((frames, N, dims))
    truth[:, :, 0] = v * t[:, None] / 1000.0
    meas = truth + rng.normal(0, sigma, truth.shape)
    out = np.array([f(meas[i], t[i]) for i in range(frames)])
    return f, t, truth, meas, out


@pytest.mark.parametrize(("params", "sigma"), [(WORLD_PARAMS, 0.005), (IMAGE_PARAMS, 0.0025)])
def test_static_jitter_reduced_70pct(params, sigma):
    _, _, truth, meas, out = _run(params, sigma, 0.0)
    before = (meas[60:] - truth[60:]).std()
    after = (out[60:] - truth[60:]).std()
    assert 1 - after / before >= 0.70, (before, after)


@pytest.mark.parametrize("v", [0.2, 0.5, 1.0])  # m/s
def test_constant_velocity_lag_under_2_frames(v):
    _, _, truth, _, out = _run(WORLD_PARAMS, 0.0, v)
    lag_frames = (truth[100:, :, 0] - out[100:, :, 0]).mean() / (v * DT / 1000.0)
    assert 0 <= lag_frames < 2.0, lag_frames


@pytest.mark.parametrize("v", [0.1, 0.25, 0.5])  # normalised image units / s
def test_image_constant_velocity_lag_under_2_frames(v):
    _, _, truth, _, out = _run(IMAGE_PARAMS, 0.0, v, dims=2)
    lag_frames = (truth[100:, :, 0] - out[100:, :, 0]).mean() / (v * DT / 1000.0)
    assert 0 <= lag_frames < 2.0, lag_frames


@pytest.mark.parametrize("latency_ms", [33.0, 50.0])
def test_prediction_beats_no_prediction(latency_ms):
    rng = np.random.default_rng(3)
    v = 0.5
    f = OneEuroFilter(WORLD_PARAMS)
    err_plain, err_pred = [], []
    for i in range(300):
        t = i * DT
        x = np.zeros((N, 3))
        x[:, 0] = v * t / 1000.0
        out = f(x + rng.normal(0, 0.002, x.shape), t)
        if i >= 60:  # error vs where the body is when the frame is shown
            target = v * (t + latency_ms) / 1000.0
            err_plain.append(np.abs(out[:, 0] - target).mean())
            err_pred.append(np.abs(f.predict(latency_ms)[:, 0] - target).mean())
    assert np.mean(err_pred) < 0.6 * np.mean(err_plain), (np.mean(err_pred), np.mean(err_plain))


def test_prediction_is_capped():
    f = OneEuroFilter()
    for i in range(100):
        f(np.full((1, 3), i * 0.01), i * DT)
    v = f.dx[0, 0]
    assert f.predict(500)[0, 0] == pytest.approx(f.x[0, 0] + v * MAX_PREDICT_MS / 1000)
    assert f.predict(-10)[0, 0] == pytest.approx(f.x[0, 0])


def test_low_visibility_holds_previous_value():
    f = OneEuroFilter()
    x = np.zeros((2, 3))
    for i in range(30):
        f(x, i * DT)
    jump = np.array([[0.3, 0, 0], [0.3, 0, 0]])
    out = f(jump, 30 * DT, visibility=np.array([1.0, 0.1]))
    assert out[1, 0] == pytest.approx(0.0)  # occluded point: held
    assert out[0, 0] > 0.01  # visible point follows
    for i in range(31, 40):  # stays held while occluded
        out = f(jump, i * DT, visibility=np.array([1.0, 0.0]))
    assert out[1, 0] == pytest.approx(0.0)


def test_first_sample_and_duplicate_timestamp():
    f = OneEuroFilter()
    a = np.array([[1.0, 2.0, 3.0]])
    np.testing.assert_array_equal(f(a, 0.0), a)
    np.testing.assert_array_equal(f(a + 1, 0.0), a)  # same time: ignored
    with pytest.raises(RuntimeError):
        OneEuroFilter().predict(10)


def test_irregular_timestamps_are_handled():
    f = OneEuroFilter()
    rng = np.random.default_rng(5)
    t = np.cumsum(rng.uniform(20, 50, 200))
    for ti in t:
        y = f(np.full((1, 3), 0.5 * ti / 1000), ti)
    assert abs(0.5 * t[-1] / 1000 - y[0, 0]) < 2 * 0.5 * 50 / 1000


def test_latency_estimator():
    est = LatencyEstimator(alpha=0.5)
    assert est.update(40) == 40
    assert est.update(60) == 50
    est.update(500)
    assert est.predict_ms() == MAX_PREDICT_MS


def test_config_defaults_match_module():
    from arm.config import Config

    c = Config().filter
    assert (c.world_min_cutoff, c.world_beta, c.d_cutoff) == (
        WORLD_PARAMS.min_cutoff, WORLD_PARAMS.beta, WORLD_PARAMS.d_cutoff,
    )  # fmt: skip
    assert (c.image_min_cutoff, c.image_beta) == (IMAGE_PARAMS.min_cutoff, IMAGE_PARAMS.beta)
