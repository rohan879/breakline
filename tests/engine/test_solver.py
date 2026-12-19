"""Tests for the engine wrapper and batch runner (ENGINE §3, CONTRACTS §3)."""

from __future__ import annotations

import math
import time
from dataclasses import replace

import numpy as np
import pytest

from breakline.config import get_settings
from breakline.contracts import Event, Window
from breakline.engine import batch
from breakline.engine.batch import simulate_batch
from breakline.engine.solver import (
    EngineError,
    ParamOverrides,
    RunOutput,
    prepare_inputs,
    simulate,
)
from breakline.sites.sitepack import load

TINY = load("tiny")
EVENT = TINY.events["synth"]


def _interp(event: Event, name: str, times: np.ndarray) -> np.ndarray:
    series = event.series
    t = np.asarray(series.t_s, dtype=np.float64)
    y = np.asarray(getattr(series, name), dtype=np.float64)
    return np.interp(times, t, y)


def _rating(q: np.ndarray) -> np.ndarray:
    rating = TINY.manifest.rating
    assert rating is not None
    return rating.z0 + rating.a * np.power(q, rating.b)


def test_prepare_inputs_steps_and_frames() -> None:
    screen = prepare_inputs(TINY, EVENT, "screen")
    assert screen.steps == round((25200.0 - 3600.0) / 0.45)
    assert screen.n_frames == 12
    assert screen.frame_every == screen.steps // 12
    assert screen.frame_times_s == [
        pytest.approx((i + 1) * screen.frame_every * 0.45) for i in range(12)
    ]
    assert screen.frame_times_s[-1] == pytest.approx(21600.0)

    full = prepare_inputs(TINY, EVENT, "full")
    assert full.steps == round(43200.0 / 0.45)
    assert full.n_frames == 48
    assert full.frame_every == full.steps // 48
    assert full.frame_times_s[-1] == pytest.approx(43200.0)


def test_initial_depth_follows_contract() -> None:
    inp = prepare_inputs(TINY, EVENT, "screen")
    manifest = TINY.manifest
    s0 = float(np.interp(3600.0, EVENT.series.t_s, EVENT.series.stage_ref_m))
    z = TINY.dem.astype(np.float64)
    expected = np.where(
        TINY.channel,
        np.maximum(0.0, s0 - manifest.initial_slope * TINY.chan_dist - z),
        0.0,
    )
    assert np.allclose(inp.h0, expected, atol=1e-4)
    assert np.all(inp.h0[~TINY.channel] == 0.0)


def test_inflow_is_split_over_inflow_cells() -> None:
    inp = prepare_inputs(TINY, EVENT, "screen")
    manifest = TINY.manifest
    times = 3600.0 + np.arange(inp.steps) * manifest.dt_s
    q = _interp(EVENT, "inflow_m3s", times)
    # Manifest boundaries are inclusive at both ends.
    n_cells = sum(
        b.end - b.start + 1 for b in manifest.boundaries if b.kind == "inflow"
    )
    expected = q / (n_cells * manifest.grid.dx)
    assert np.allclose(inp.inflow_q, expected, atol=1e-5)

    up = prepare_inputs(TINY, EVENT, "screen", uplift_pct=30.0)
    assert np.allclose(up.inflow_q, q * 1.3 / (n_cells * manifest.grid.dx), atol=1e-5)


def test_uplift_shifts_stage_by_rating_curve() -> None:
    inp = prepare_inputs(TINY, EVENT, "screen", uplift_pct=30.0)
    manifest = TINY.manifest
    times = 3600.0 + np.arange(inp.steps) * manifest.dt_s
    q = _interp(EVENT, "inflow_m3s", times)
    base = _interp(EVENT, "stage_down_m", times)
    expected = base + _rating(1.3 * q) - _rating(q)
    assert inp.stage is not None
    assert np.max(np.abs(inp.stage - expected)) <= 1e-3  # spec tolerance: 1 mm
    # Stage is shifted up by uplift.
    assert np.all(inp.stage >= base - 1e-6)


def test_uplift_shifts_initial_stage() -> None:
    inp = prepare_inputs(TINY, EVENT, "screen", uplift_pct=30.0)
    manifest = TINY.manifest
    q0 = float(np.interp(3600.0, EVENT.series.t_s, EVENT.series.inflow_m3s))
    s0 = float(np.interp(3600.0, EVENT.series.t_s, EVENT.series.stage_ref_m))
    s0 += float(_rating(np.array([1.3 * q0]))[0] - _rating(np.array([q0]))[0])
    z = TINY.dem.astype(np.float64)
    expected = np.where(
        TINY.channel,
        np.maximum(0.0, s0 - manifest.initial_slope * TINY.chan_dist - z),
        0.0,
    )
    assert np.allclose(inp.h0, expected, atol=1e-4)


def test_uplift_without_rating_raises() -> None:
    site = replace(TINY, manifest=TINY.manifest.model_copy(update={"rating": None}))
    with pytest.raises(EngineError):
        prepare_inputs(site, EVENT, "screen", uplift_pct=30.0)


def test_window_shorter_than_twice_warmup_raises() -> None:
    short = EVENT.model_copy(
        update={"screen_window": Window(start_s=3600.0, end_s=3600.0 + 7199.0)}
    )
    with pytest.raises(ValueError, match="warm-up"):
        prepare_inputs(TINY, short, "screen")
    exact = EVENT.model_copy(
        update={"screen_window": Window(start_s=3600.0, end_s=3600.0 + 7200.0)}
    )
    assert prepare_inputs(TINY, exact, "screen").steps > 0


def test_series_beyond_end_raises() -> None:
    late = EVENT.model_copy(
        update={"screen_window": Window(start_s=0.0, end_s=50000.0)}
    )
    with pytest.raises(ValueError):
        prepare_inputs(TINY, late, "screen")
    early = EVENT.model_copy(
        update={"screen_window": Window(start_s=-100.0, end_s=3600.0)}
    )
    with pytest.raises(ValueError):
        prepare_inputs(TINY, early, "screen")


def test_param_overrides() -> None:
    base = prepare_inputs(TINY, EVENT, "screen")
    overrides = ParamOverrides(manning_n=0.040, bed_delta_m=0.4, inflow_scale=0.9)
    inp = prepare_inputs(TINY, EVENT, "screen", overrides=overrides)

    assert inp.manning_n == pytest.approx(0.040)
    assert np.allclose(
        inp.dem[TINY.channel],
        TINY.dem[TINY.channel] - 0.4,
        atol=1e-5,
    )
    assert np.array_equal(inp.dem[~TINY.channel], TINY.dem[~TINY.channel])
    assert np.allclose(inp.inflow_q, 0.9 * base.inflow_q, atol=1e-6)

    manifest = TINY.manifest
    s0 = float(np.interp(3600.0, EVENT.series.t_s, EVENT.series.stage_ref_m))
    expected_h0 = np.where(
        TINY.channel,
        np.maximum(
            0.0,
            s0 - manifest.initial_slope * TINY.chan_dist - inp.dem.astype(np.float64),
        ),
        0.0,
    )
    assert np.allclose(inp.h0, expected_h0, atol=1e-4)


def test_simulate_tiny_shapes_and_health() -> None:
    out = simulate(TINY, EVENT, "screen")
    assert isinstance(out, RunOutput)
    assert out.max_depth.shape == (40, 60)
    assert out.max_depth.dtype == np.float32
    assert out.frames.shape == (12, 40, 60)
    assert out.frames.dtype == np.float32
    assert len(out.frame_times_s) == 12
    assert out.outflow_m3s.shape == (12,)
    assert not out.unstable
    assert 0.0 <= out.mass_error_pct < 0.1
    assert out.wall_s > 0.0
    assert np.isfinite(out.max_depth).all()
    assert np.isfinite(out.frames).all()
    assert float(out.max_depth.max()) >= float(out.frames.max()) - 1e-5
    assert out.down_stage_max_m > 0.0


def test_simulate_zero_frames() -> None:
    out = simulate(TINY, EVENT, "screen", n_frames=0)
    assert out.frames.shape == (0, 40, 60)
    assert out.frame_times_s == []
    assert out.outflow_m3s.shape == (0,)
    assert not out.unstable


def test_uplift_floods_more_cells_and_raises_downstream_stage() -> None:
    base = simulate(TINY, EVENT, "screen", uplift_pct=0.0)
    up = simulate(TINY, EVENT, "screen", uplift_pct=30.0)
    wet = ~TINY.channel & (base.max_depth >= 0.10)
    wet_up = ~TINY.channel & (up.max_depth >= 0.10)
    assert int(wet_up.sum()) > int(wet.sum())
    assert up.down_stage_max_m > base.down_stage_max_m

    manifest = TINY.manifest
    times = 3600.0 + np.arange(round((25200.0 - 3600.0) / 0.45)) * manifest.dt_s
    q = _interp(EVENT, "inflow_m3s", times)
    expected_down = (
        _interp(EVENT, "stage_down_m", times) + _rating(1.3 * q) - _rating(q)
    )
    assert up.down_stage_max_m == pytest.approx(float(expected_down.max()), abs=1e-3)


def test_unstable_run_is_flagged() -> None:
    dem = TINY.dem.copy()
    dem[20, 30] = np.nan
    out = simulate(TINY, EVENT, "screen", dem=dem, n_frames=0)
    assert out.unstable
    assert math.isnan(out.mass_error_pct)


def test_engine_error_on_rejected_inputs() -> None:
    first = TINY.manifest.boundaries[0]
    overlapping = first.model_copy(update={"start": 28, "end": 31})
    manifest = TINY.manifest.model_copy(update={"boundaries": [first, overlapping]})
    site = replace(TINY, manifest=manifest)
    with pytest.raises(EngineError):
        simulate(site, EVENT, "screen", n_frames=0)


def test_batch_with_one_worker_preserves_order(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("BREAKLINE_SIM_WORKERS", "1")
    get_settings.cache_clear()
    try:
        assert get_settings().sim_workers == 1
        dem_a = TINY.dem.copy()
        dem_b = TINY.dem.copy()
        dem_b[TINY.channel] -= 1.0
        outs = simulate_batch(TINY, EVENT, "screen", [dem_a, dem_b], n_frames=0)
        assert len(outs) == 2
        single_a = simulate(TINY, EVENT, "screen", dem=dem_a, n_frames=0)
        single_b = simulate(TINY, EVENT, "screen", dem=dem_b, n_frames=0)
        np.testing.assert_array_equal(outs[0].max_depth, single_a.max_depth)
        np.testing.assert_array_equal(outs[1].max_depth, single_b.max_depth)
        assert not np.array_equal(outs[0].max_depth, outs[1].max_depth)
    finally:
        get_settings.cache_clear()


def test_batch_threaded_preserves_order(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("BREAKLINE_SIM_WORKERS", raising=False)
    get_settings.cache_clear()
    try:
        dems = []
        for delta in (0.0, 0.5, 1.0, 1.5):
            dem = TINY.dem.copy()
            dem[TINY.channel] -= delta
            dems.append(dem)
        outs = simulate_batch(TINY, EVENT, "screen", dems, n_frames=0)
        assert len(outs) == len(dems)
        for dem, out in zip(dems, outs):
            single = simulate(TINY, EVENT, "screen", dem=dem, n_frames=0)
            np.testing.assert_array_equal(out.max_depth, single.max_depth)
    finally:
        get_settings.cache_clear()


def _fake_simulate(delays: dict[int, float], calls: list[int], fail: int | None = None):
    """Stand-in for solver.simulate that labels each dem by its first value."""

    def fake(site, event, window, dem=None, **kwargs):
        index = int(dem[0])
        calls.append(index)
        time.sleep(delays.get(index, 0.0))
        if index == fail:
            raise EngineError("engine rejected the inputs (bl_run returned 2)")
        return f"out-{index}"

    return fake


def _labelled_dems(n: int) -> list[np.ndarray]:
    return [np.array([float(i)]) for i in range(n)]


@pytest.fixture
def workers(monkeypatch: pytest.MonkeyPatch):
    def set_workers(n: int) -> None:
        monkeypatch.setenv("BREAKLINE_SIM_WORKERS", str(n))
        get_settings.cache_clear()

    yield set_workers
    get_settings.cache_clear()


def test_as_completed_yields_in_completion_order(
    monkeypatch: pytest.MonkeyPatch, workers
) -> None:
    workers(2)
    calls: list[int] = []
    monkeypatch.setattr(batch, "simulate", _fake_simulate({0: 0.3}, calls))
    got = list(
        batch.simulate_batch_as_completed(TINY, EVENT, "screen", _labelled_dems(2))
    )
    assert got == [(1, "out-1"), (0, "out-0")]


def test_simulate_batch_keeps_input_order_when_runs_finish_out_of_order(
    monkeypatch: pytest.MonkeyPatch, workers
) -> None:
    workers(2)
    calls: list[int] = []
    monkeypatch.setattr(batch, "simulate", _fake_simulate({0: 0.3}, calls))
    assert simulate_batch(TINY, EVENT, "screen", _labelled_dems(2)) == [
        "out-0",
        "out-1",
    ]


def test_as_completed_with_one_worker_yields_in_input_order(
    monkeypatch: pytest.MonkeyPatch, workers
) -> None:
    workers(1)
    calls: list[int] = []
    monkeypatch.setattr(batch, "simulate", _fake_simulate({0: 0.1}, calls))
    got = list(
        batch.simulate_batch_as_completed(TINY, EVENT, "screen", _labelled_dems(3))
    )
    assert got == [(0, "out-0"), (1, "out-1"), (2, "out-2")]


def test_as_completed_raises_engine_error(
    monkeypatch: pytest.MonkeyPatch, workers
) -> None:
    workers(2)
    calls: list[int] = []
    monkeypatch.setattr(batch, "simulate", _fake_simulate({}, calls, fail=1))
    with pytest.raises(EngineError):
        list(
            batch.simulate_batch_as_completed(TINY, EVENT, "screen", _labelled_dems(3))
        )


def test_as_completed_cancels_pending_runs_when_closed(
    monkeypatch: pytest.MonkeyPatch, workers
) -> None:
    workers(2)
    calls: list[int] = []
    delays = {i: 0.1 for i in range(8)}
    monkeypatch.setattr(batch, "simulate", _fake_simulate(delays, calls))
    runs = batch.simulate_batch_as_completed(TINY, EVENT, "screen", _labelled_dems(8))
    next(runs)
    runs.close()
    assert len(calls) < 8


def test_as_completed_matches_single_runs_on_tiny(workers) -> None:
    workers(4)
    dems = []
    for delta in (0.0, 0.5, 1.0):
        dem = TINY.dem.copy()
        dem[TINY.channel] -= delta
        dems.append(dem)
    got = dict(
        batch.simulate_batch_as_completed(TINY, EVENT, "screen", dems, n_frames=0)
    )
    assert sorted(got) == [0, 1, 2]
    for index, dem in enumerate(dems):
        single = simulate(TINY, EVENT, "screen", dem=dem, n_frames=0)
        np.testing.assert_array_equal(got[index].max_depth, single.max_depth)
