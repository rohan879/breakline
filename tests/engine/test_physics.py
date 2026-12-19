"""Physics and ABI tests for the engine kernel (ENGINE §2, §8; CONTRACTS §10).

The kernel is called directly through ctypes with synthetic arrays.
"""

from __future__ import annotations

import concurrent.futures
import ctypes
from dataclasses import dataclass

import numpy as np
import pytest

from breakline.engine import _lib

N, S, E, W = 0, 1, 2, 3
INFLOW, STAGE, FREE = 0, 1, 2


def _edge(edge: int, start: int, end: int, kind: int, free_slope: float = 0.0):
    return _lib.BlEdge(
        edge=edge, start=start, end=end, kind=kind, free_slope=free_slope
    )


def _ptr(arr: np.ndarray | None, ctype=ctypes.c_float):
    if arr is None:
        return None
    return arr.ctypes.data_as(ctypes.POINTER(ctype))  # type: ignore[attr-defined]


@dataclass
class Result:
    code: int
    max_h: np.ndarray
    frames: np.ndarray | None
    outflow: np.ndarray | None
    stats: np.ndarray


def run(
    dem: np.ndarray,
    h0: np.ndarray,
    edges: list | tuple = (),
    inflow_q: np.ndarray | None = None,
    stage: np.ndarray | None = None,
    *,
    dx: float = 10.0,
    dt: float = 0.1,
    steps: int = 1,
    manning_n: float = 0.035,
    active_max_z: float = 1e6,
    max_depth: float = 100.0,
    n_frames: int = 0,
    frame_every: int = 1,
) -> Result:
    lib = _lib.load()
    dem = np.ascontiguousarray(dem, dtype=np.float32)
    h0 = np.ascontiguousarray(h0, dtype=np.float32)
    rows, cols = dem.shape
    edge_arr = (_lib.BlEdge * len(edges))(*edges) if edges else None
    if inflow_q is None:
        inflow_q = np.zeros(steps, dtype=np.float32)
    inflow_q = np.ascontiguousarray(inflow_q, dtype=np.float32)
    stage_arr = None if stage is None else np.ascontiguousarray(stage, dtype=np.float32)
    params = _lib.BlParams(
        rows=rows,
        cols=cols,
        dx=dx,
        dt=dt,
        steps=steps,
        manning_n=manning_n,
        active_max_z=active_max_z,
        max_depth=max_depth,
        n_frames=n_frames,
        frame_every=frame_every,
        n_edges=len(edges),
    )
    max_h = np.zeros((rows, cols), dtype=np.float32)
    stats = np.zeros(4, dtype=np.float64)
    if n_frames:
        frames = np.zeros((n_frames, rows, cols), dtype=np.float32)
        outflow = np.zeros(n_frames, dtype=np.float32)
        frames_ptr = frames.ctypes.data_as(ctypes.POINTER(ctypes.c_float))
        outflow_ptr = outflow.ctypes.data_as(ctypes.POINTER(ctypes.c_float))
    else:
        frames = outflow = None
        frames_ptr = outflow_ptr = None
    code = lib.bl_run(
        ctypes.byref(params),
        edge_arr,
        dem.ctypes.data_as(ctypes.POINTER(ctypes.c_float)),
        h0.ctypes.data_as(ctypes.POINTER(ctypes.c_float)),
        inflow_q.ctypes.data_as(ctypes.POINTER(ctypes.c_float)),
        None
        if stage_arr is None
        else stage_arr.ctypes.data_as(ctypes.POINTER(ctypes.c_float)),
        max_h.ctypes.data_as(ctypes.POINTER(ctypes.c_float)),
        frames_ptr,
        outflow_ptr,
        stats.ctypes.data_as(ctypes.POINTER(ctypes.c_double)),
    )
    return Result(code, max_h, frames, outflow, stats)


def _rot_cw(a: np.ndarray) -> np.ndarray:
    """Rotate a square grid 90 degrees clockwise: old (j, i) -> new (i, n-1-j)."""
    return np.rot90(a, k=-1)


def _rotate_edge(edge: int, start: int, end: int, n: int):
    if edge == N:
        return E, start, end
    if edge == S:
        return W, start, end
    if edge == E:
        return S, n - end, n - start
    assert edge == W
    return N, n - end, n - start


# --- ENGINE §8, first five tests ---


def test_lake_at_rest() -> None:
    rng = np.random.default_rng(7)
    dem = (5.0 + rng.uniform(0.0, 2.0, size=(20, 24))).astype(np.float32)
    surface = float(dem.max()) + 1.5
    h0 = (surface - dem).astype(np.float32)
    res = run(
        dem,
        h0,
        dx=10.0,
        dt=0.1,
        steps=1000,
        active_max_z=100.0,
        max_depth=100.0,
        n_frames=1,
        frame_every=1000,
    )
    assert res.code == 0
    assert res.frames is not None
    assert np.max(np.abs(res.frames[0] - h0)) < 1e-4
    assert np.max(res.max_h - h0) < 1e-4


def test_warmup_excludes_startup_spike() -> None:
    # High channel beside a dry floodplain: the cold start (zero flux, zero
    # drag on step 0) sends a spike onto the bank cell within seconds. Running
    # maxima start after the 1 h warm-up and are not seeded with h0 (ENGINE §2.5).
    rows, cols = 12, 16
    dem = np.ones((rows, cols), dtype=np.float32)
    dem[:, 7:9] = 0.0  # channel at 0 m, floodplain at 1 m
    h0 = np.zeros((rows, cols), dtype=np.float32)
    h0[:, 7:9] = 4.0  # surface 4 m above the dry floodplain
    dt = 0.2
    warm_steps = round(3600.0 / dt)

    # A window shorter than the warm-up has no running maximum, while its
    # frames still show the bank-cell spike.
    short = run(
        dem,
        h0,
        dx=8.0,
        dt=dt,
        steps=60,
        active_max_z=100.0,
        n_frames=60,
        frame_every=1,
    )
    assert short.code == 0 and short.frames is not None
    assert short.max_h.max() == 0.0
    bank_spike = float(short.frames[:, 0, 6].max())
    assert bank_spike > 1.5

    steps = warm_steps + 3000  # 10 min past the warm-up: settled
    frame_every = 500  # 100 s
    n_frames = steps // frame_every
    res = run(
        dem,
        h0,
        dx=8.0,
        dt=dt,
        steps=steps,
        active_max_z=100.0,
        n_frames=n_frames,
        frame_every=frame_every,
    )
    assert res.code == 0 and res.frames is not None
    times = np.array([(i + 1) * frame_every * dt for i in range(n_frames)])
    pre = res.frames[times <= 3600.0].max()
    post = res.frames[times > 3600.0].max()
    assert float(pre) > float(res.max_h.max())  # startup overshoot excluded
    assert res.max_h.max() < bank_spike
    assert np.isclose(res.max_h.max(), float(post), rtol=0, atol=1e-6)
    assert np.isclose(res.stats[2], float(res.max_h.max()), rtol=0, atol=1e-6)


def test_warmup_cutoff_excludes_step_just_before_one_hour() -> None:
    # Depth and downstream-stage peaks sit on the last step before the 1 h
    # cutoff (it = warm_steps - 1, ending at 3600.0 s) and again after it.
    # Only the post-cutoff peaks may be reported (ENGINE §2.5).
    dt = 0.2
    warm_steps = round(3600.0 / dt)
    rows = cols = 4
    dem = np.zeros((rows, cols), dtype=np.float32)
    h0 = np.zeros((rows, cols), dtype=np.float32)
    steps = warm_steps + 200
    q = np.zeros(steps, dtype=np.float32)
    q[warm_steps - 20 : warm_steps] = 2.0  # depth peaks at step warm_steps - 1
    stage = np.zeros(steps, dtype=np.float32)
    stage[warm_steps - 1] = 5.0
    stage[warm_steps + 50] = 2.0
    res = run(
        dem,
        h0,
        [_edge(N, 0, cols, INFLOW), _edge(S, 0, cols, STAGE)],
        inflow_q=q,
        stage=stage,
        dx=10.0,
        dt=dt,
        steps=steps,
        active_max_z=100.0,
        n_frames=steps,
        frame_every=1,
    )
    assert res.code == 0 and res.frames is not None
    frame_max = res.frames.reshape(steps, -1).max(axis=1)
    assert frame_max[warm_steps - 1] > frame_max[warm_steps:].max() + 0.01
    assert np.isclose(
        res.max_h.max(), float(frame_max[warm_steps:].max()), rtol=0, atol=1e-6
    )
    assert np.isclose(res.stats[2], float(res.max_h.max()), rtol=0, atol=1e-6)
    assert res.stats[3] == 2.0  # the 5.0 m stage at warm_steps - 1 is excluded


@pytest.mark.parametrize("dt", [1e-6, 1e-16])
def test_tiny_dt_warmup_does_not_overflow(dt: float) -> None:
    # 3600 / dt exceeds LLONG_MAX for tiny dt; warm_steps clamps to the window
    # length before rounding, so a one-step window has no running maximum.
    res = run(
        np.zeros((4, 4), dtype=np.float32),
        np.ones((4, 4), dtype=np.float32),
        dx=10.0,
        dt=dt,
        steps=1,
        active_max_z=100.0,
    )
    assert res.code == 0
    assert res.max_h.max() == 0.0
    assert res.stats[2] == 0.0


def test_closed_box_inflow_volume() -> None:
    rows = cols = 12
    dem = np.zeros((rows, cols), dtype=np.float32)
    h0 = np.zeros((rows, cols), dtype=np.float32)
    q, dx, dt, steps = 0.05, 10.0, 0.1, 200
    res = run(
        dem,
        h0,
        [_edge(N, 3, 8, INFLOW)],
        inflow_q=np.full(steps, q, dtype=np.float32),
        dx=dx,
        dt=dt,
        steps=steps,
        active_max_z=100.0,
        n_frames=1,
        frame_every=steps,
    )
    assert res.code == 0
    assert res.frames is not None
    inflow_vol = q * (8 - 3) * steps * dt * dx
    gain = float(res.frames[0].astype(np.float64).sum()) * dx * dx
    assert abs(gain - inflow_vol) <= 0.001 * inflow_vol
    assert abs(res.stats[1] - inflow_vol) <= 1e-6 * inflow_vol
    assert abs(res.stats[0]) <= 0.001 * inflow_vol


@pytest.mark.parametrize("turns", [0, 1, 2, 3])
def test_rotation(turns: int) -> None:
    n = 16
    rng = np.random.default_rng(11)
    dem = (10.0 + rng.uniform(0.0, 1.0, size=(n, n))).astype(np.float32)
    h0 = np.zeros((n, n), dtype=np.float32)
    h0[4:9, 2:6] = 0.4
    edges = [(N, 3, 8, INFLOW, 0.0), (S, 9, 13, FREE, 0.001)]
    # Four simulated seconds: the frames are non-zero while the running maxima
    # are still inside the warm-up, so compare frames (ENGINE §8, 1e-4 m).
    steps = 40
    q = np.full(steps, 0.01, dtype=np.float32)
    kw = dict(
        inflow_q=q,
        dx=10.0,
        dt=0.1,
        steps=steps,
        active_max_z=100.0,
        n_frames=steps,
        frame_every=1,
    )

    base = run(dem, h0, [_edge(e, s, t, k, sl) for e, s, t, k, sl in edges], **kw)
    assert base.code == 0 and base.frames is not None
    assert base.frames.max() > 0.0

    for _ in range(turns):
        dem = _rot_cw(dem)
        h0 = _rot_cw(h0)
        edges = [(*_rotate_edge(e, s, t, n), k, sl) for e, s, t, k, sl in edges]
    res = run(dem, h0, [_edge(e, s, t, k, sl) for e, s, t, k, sl in edges], **kw)
    assert res.code == 0 and res.frames is not None
    expected = np.rot90(base.frames, k=-turns, axes=(1, 2))
    assert np.max(np.abs(res.frames - expected)) < 1e-4
    assert np.isclose(res.stats[1], base.stats[1], rtol=1e-6)


def test_wall_blocks_flow() -> None:
    rows, cols = 30, 12
    j = np.arange(rows, dtype=np.float32)[:, None]
    base = (10.0 - 0.01 * j + np.zeros((1, cols), dtype=np.float32)).astype(np.float32)
    wall_row = 15
    dem = base.copy()
    dem[wall_row, :] = 50.0
    h0 = np.zeros((rows, cols), dtype=np.float32)
    steps = 20000  # 4000 s: past the 1 h warm-up
    kw = dict(
        inflow_q=np.full(steps, 0.05, dtype=np.float32),
        dx=10.0,
        dt=0.2,
        steps=steps,
        active_max_z=100.0,
    )
    edges = [_edge(N, 2, 10, INFLOW)]
    control = run(base, h0, edges, **kw)
    assert control.code == 0
    assert control.max_h[wall_row + 1 :].max() > 0.01

    res = run(dem, h0, edges, **kw)
    assert res.code == 0
    assert res.max_h[:wall_row].max() > 1e-3
    assert res.max_h[wall_row:].max() == 0.0


def test_diagonal_wall_no_leak() -> None:
    n = 24
    base = np.zeros((n, n), dtype=np.float32)
    dem = base.copy()
    idx = np.arange(n)
    dem[idx, idx] = 50.0
    h0 = np.zeros((n, n), dtype=np.float32)
    steps = 20000  # 4000 s: past the 1 h warm-up
    kw = dict(
        inflow_q=np.full(steps, 0.05, dtype=np.float32),
        dx=10.0,
        dt=0.2,
        steps=steps,
        active_max_z=100.0,
    )
    edges = [_edge(N, 14, 24, INFLOW)]
    sw = np.tril(np.ones((n, n), dtype=bool), -1)  # i > j, away from the inflow
    ne = np.triu(np.ones((n, n), dtype=bool), 1)
    control = run(base, h0, edges, **kw)
    assert control.code == 0
    assert control.max_h[sw].max() > 0.01

    res = run(dem, h0, edges, **kw)
    assert res.code == 0
    assert res.max_h[sw].max() == 0.0
    assert res.max_h[ne].max() > 1e-3


def test_cells_above_active_max_z_are_walls() -> None:
    # Reviewer reproduction: a southern row above active_max_z=10 while water
    # immediately upstream sits above it. The high row must not take water.
    rows = cols = 6
    dem = np.full((rows, cols), 9.8, dtype=np.float32)
    dem[4, :] = 10.1
    h0 = np.zeros((rows, cols), dtype=np.float32)
    h0[:4, :] = 0.5  # surface 10.3 m over the live rows, above the 10.1 m row
    res = run(dem, h0, dx=10.0, dt=0.5, steps=8000, active_max_z=10.0)
    assert res.code == 0
    assert res.max_h[4:].max() == 0.0
    assert res.max_h[3].max() > 0.4
    assert abs(res.stats[0]) < 1e-4


def test_high_elevation_inactive_row_is_a_wall() -> None:
    # Same geometry raised by 990 m: the water surface is above 1000 m, so a
    # sentinel wall height cannot suppress the flux into the inactive row.
    rows = cols = 6
    dem = np.full((rows, cols), 999.8, dtype=np.float32)
    dem[4, :] = 1000.1
    h0 = np.zeros((rows, cols), dtype=np.float32)
    h0[:4, :] = 0.5  # surface 1000.3 m over the live rows, above the row
    res = run(dem, h0, dx=10.0, dt=0.5, steps=8000, active_max_z=1000.0)
    assert res.code == 0
    assert res.max_h[4:].max() == 0.0
    assert res.max_h[3].max() > 0.4
    assert abs(res.stats[0]) < 1e-4


def test_isolated_cell_above_active_max_z_stays_dry() -> None:
    rows = cols = 6
    dem = np.full((rows, cols), 9.8, dtype=np.float32)
    dem[2, 2] = 10.1
    h0 = np.full((rows, cols), 0.5, dtype=np.float32)
    res = run(dem, h0, dx=10.0, dt=0.5, steps=8000, active_max_z=10.0)
    assert res.code == 0
    assert res.max_h[2, 2] == 0.0
    assert res.max_h[0, 0] > 0.4
    assert abs(res.stats[0]) < 1e-3


# --- Edge cases named in P1-A1 ---


def test_inflow_enters_dry_high_cells() -> None:
    dem = np.full((6, 6), 20.0, dtype=np.float32)
    h0 = np.zeros((6, 6), dtype=np.float32)
    # Two steps keep the depth below the 0.001 m flux floor, so only the
    # inflow faces can wet cells.
    q, dx, dt, steps = 0.02, 10.0, 0.1, 2
    res = run(
        dem,
        h0,
        [_edge(N, 1, 4, INFLOW)],
        inflow_q=np.full(steps, q, dtype=np.float32),
        dx=dx,
        dt=dt,
        steps=steps,
        active_max_z=100.0,
        n_frames=1,
        frame_every=steps,
    )
    assert res.code == 0 and res.frames is not None
    assert res.max_h.max() == 0.0  # inside the 1 h warm-up
    assert res.frames[0][0, 1] > 0.0 and res.frames[0][0, 3] > 0.0
    assert res.frames[0][0, 0] == 0.0 and res.frames[0][0, 4] == 0.0

    # A stage edge below the dry ground level adds nothing.
    stage = np.full(steps, 19.0, dtype=np.float32)
    res_stage = run(
        dem,
        h0,
        [_edge(N, 1, 4, STAGE)],
        stage=stage,
        dx=dx,
        dt=dt,
        steps=steps,
        active_max_z=100.0,
        n_frames=1,
        frame_every=steps,
    )
    assert res_stage.code == 0 and res_stage.frames is not None
    assert res_stage.frames[0].max() == 0.0
    assert res_stage.max_h.max() == 0.0


def test_zero_frames_allowed() -> None:
    dem = np.zeros((6, 6), dtype=np.float32)
    h0 = np.full((6, 6), 0.2, dtype=np.float32)
    res = run(dem, h0, steps=5, n_frames=0, active_max_z=100.0)
    assert res.code == 0
    assert res.frames is None and res.outflow is None
    assert res.max_h.shape == (6, 6)


def test_frames_match_cumulative_inflow_at_snapshots() -> None:
    rows = cols = 8
    dem = np.zeros((rows, cols), dtype=np.float32)
    h0 = np.zeros((rows, cols), dtype=np.float32)
    q, dx, dt, steps = 0.02, 10.0, 0.1, 40000  # 4000 s: past the 1 h warm-up
    res = run(
        dem,
        h0,
        [_edge(N, 2, 6, INFLOW)],
        inflow_q=np.full(steps, q, dtype=np.float32),
        dx=dx,
        dt=dt,
        steps=steps,
        active_max_z=100.0,
        n_frames=2,
        frame_every=10,
    )
    assert res.code == 0
    assert res.frames is not None
    # Closed box: stored volume at snapshot i equals the cumulative inflow
    # after (i+1)*frame_every steps. A frame captured one step early would be
    # 10% low.
    for i, n_steps in enumerate((10, 20)):
        expected = q * (6 - 2) * n_steps * dt * dx
        stored = float(res.frames[i].astype(np.float64).sum()) * dx * dx
        assert np.isclose(stored, expected, rtol=1e-4)
    # Steps after the warm-up lie beyond the last snapshot (step 20).
    assert res.max_h.max() > res.frames[1].max()


# --- Edges, frames, stats and mass balance ---


@pytest.mark.parametrize("edge", [N, S, E, W])
def test_stage_edge_signs(edge: int) -> None:
    rows = cols = 10
    dem = np.zeros((rows, cols), dtype=np.float32)
    h0 = np.full((rows, cols), 0.3, dtype=np.float32)
    steps = 8000  # 4000 s at dt=0.5: past the 1 h warm-up
    hi = run(
        dem,
        h0,
        [_edge(edge, 2, 6, STAGE)],
        stage=np.full(steps, 0.8, dtype=np.float32),
        dx=10.0,
        dt=0.5,
        steps=steps,
        active_max_z=100.0,
        n_frames=1,
        frame_every=steps,
    )
    assert hi.code == 0 and hi.frames is not None and hi.outflow is not None
    assert hi.frames[0].sum() > h0.sum()
    assert hi.outflow[0] < 0
    assert np.isclose(hi.stats[3], 0.8, atol=1e-5)

    lo = run(
        dem,
        h0,
        [_edge(edge, 2, 6, STAGE)],
        stage=np.full(steps, 0.05, dtype=np.float32),
        dx=10.0,
        dt=0.5,
        steps=steps,
        active_max_z=100.0,
        n_frames=1,
        frame_every=steps,
    )
    assert lo.code == 0 and lo.frames is not None and lo.outflow is not None
    assert lo.frames[0].sum() < h0.sum()
    assert lo.outflow[0] > 0


def test_outflow_and_mass_balance() -> None:
    rows = cols = 10
    dem = np.zeros((rows, cols), dtype=np.float32)
    h0 = np.full((rows, cols), 0.5, dtype=np.float32)
    dx, dt, steps, frame_every, n_frames = 10.0, 0.5, 8000, 2000, 4
    q = 0.01
    res = run(
        dem,
        h0,
        [_edge(N, 2, 8, INFLOW), _edge(S, 1, 9, FREE, free_slope=0.001)],
        inflow_q=np.full(steps, q, dtype=np.float32),
        dx=dx,
        dt=dt,
        steps=steps,
        active_max_z=100.0,
        n_frames=n_frames,
        frame_every=frame_every,
    )
    assert res.code == 0
    assert res.frames is not None and res.outflow is not None
    assert (res.outflow > 0).all()
    inflow_vol = q * 6 * steps * dt * dx
    outflow_vol = float(res.outflow.astype(np.float64).sum()) * frame_every * dt
    storage_change = (
        float(res.frames[-1].astype(np.float64).sum() - h0.astype(np.float64).sum())
        * dx
        * dx
    )
    assert np.isclose(inflow_vol - outflow_vol, storage_change, rtol=1e-3, atol=1e-6)
    assert abs(res.stats[0]) < 1e-3 * inflow_vol + 1e-6
    assert np.isclose(res.stats[1], inflow_vol)
    assert np.isclose(res.stats[2], float(res.max_h.max()), rtol=1e-6)


def test_free_edge_downstream_stage_stat() -> None:
    rows = cols = 6
    # Dry ground at 0.5 m: the free edge reads a - free_slope*dx and adds no
    # water, so the stage is steady across the warm-up.
    dem = np.full((rows, cols), 0.5, dtype=np.float32)
    h0 = np.zeros((rows, cols), dtype=np.float32)
    dx = 10.0
    res = run(
        dem,
        h0,
        [_edge(S, 1, 5, FREE, free_slope=0.001)],
        dx=dx,
        dt=0.5,
        steps=8000,
        active_max_z=100.0,
    )
    assert res.code == 0
    assert np.isclose(res.stats[3], 0.5 - 0.001 * dx, atol=1e-4)


# --- Failure codes and thread safety ---


def test_unstable_returns_1() -> None:
    rows = cols = 6
    dem = np.zeros((rows, cols), dtype=np.float32)
    h0 = np.zeros((rows, cols), dtype=np.float32)
    res = run(
        dem,
        h0,
        [_edge(N, 1, 5, INFLOW)],
        inflow_q=np.full(50, 1.0, dtype=np.float32),
        dx=10.0,
        dt=0.1,
        steps=50,
        max_depth=0.01,
        active_max_z=100.0,
    )
    assert res.code == 1


def test_overflow_in_continuity_returns_1() -> None:
    # A very low finite stage overflows the flux to +inf; the continuity
    # update then produces -inf, which must also trip the stability guard.
    rows = cols = 4
    dem = np.zeros((rows, cols), dtype=np.float32)
    h0 = np.ones((rows, cols), dtype=np.float32)
    res = run(
        dem,
        h0,
        [_edge(S, 1, 3, STAGE)],
        stage=np.full(1, -1e38, dtype=np.float32),
        dx=1.0,
        dt=1.0,
        steps=1,
        max_depth=100.0,
        active_max_z=100.0,
    )
    assert res.code == 1


@pytest.mark.parametrize("edge", [N, S, E, W])
def test_non_finite_outputs_return_1(edge: int) -> None:
    # Finite inputs whose derived outflow or downstream stage overflows.
    kw = dict(
        dx=10.0,
        dt=0.1,
        steps=1,
        max_depth=100.0,
        active_max_z=100.0,
        n_frames=1,
        frame_every=1,
    )
    wet = np.ones((6, 6), dtype=np.float32)
    stage_res = run(
        np.zeros((6, 6), dtype=np.float32),
        wet,
        [_edge(edge, 1, 5, STAGE)],
        stage=np.full(1, -1e38, dtype=np.float32),
        **kw,
    )
    assert stage_res.code == 1
    free_res = run(
        np.zeros((6, 6), dtype=np.float32),
        np.zeros((6, 6), dtype=np.float32),
        [_edge(edge, 1, 5, FREE, free_slope=1e38)],
        **kw,
    )
    assert free_res.code == 1


def test_non_finite_inputs_return_1() -> None:
    dem = np.zeros((6, 6), dtype=np.float32)
    h0 = np.full((6, 6), 0.5, dtype=np.float32)
    nan_dem = dem.copy()
    nan_dem[2, 2] = np.nan
    # Wet DEM with a NaN cell (NaN propagates through the flux).
    wet = run(
        nan_dem, h0, dx=10.0, dt=0.1, steps=10, max_depth=10.0, active_max_z=100.0
    )
    assert wet.code == 1
    # Dry DEM with a NaN cell: no flux is computed, so the value must be
    # checked directly.
    dry = run(
        nan_dem,
        np.zeros((6, 6), dtype=np.float32),
        dx=10.0,
        dt=0.1,
        steps=1,
        active_max_z=100.0,
    )
    assert dry.code == 1
    # Non-finite initial depth.
    for bad in (-np.inf, np.nan):
        bad_h0 = h0.copy()
        bad_h0[1, 1] = bad
        res = run(
            dem, bad_h0, dx=10.0, dt=0.1, steps=1, max_depth=10.0, active_max_z=100.0
        )
        assert res.code == 1
    # Non-finite stage and inflow series, even on dry boundary cells.
    dry_dem = np.zeros((6, 6), dtype=np.float32)
    dry_h0 = np.zeros((6, 6), dtype=np.float32)
    bad_stage = run(
        dry_dem,
        dry_h0,
        [_edge(S, 1, 3, STAGE)],
        stage=np.full(5, np.nan, dtype=np.float32),
        steps=5,
        active_max_z=100.0,
    )
    assert bad_stage.code == 1
    bad_q = run(
        dry_dem,
        dry_h0,
        [_edge(N, 1, 3, INFLOW)],
        inflow_q=np.full(5, np.inf, dtype=np.float32),
        steps=5,
        active_max_z=100.0,
    )
    assert bad_q.code == 1


def test_overlapping_edges_return_2() -> None:
    dem = np.zeros((6, 6), dtype=np.float32)
    h0 = np.zeros((6, 6), dtype=np.float32)
    q = np.full(5, 0.01, dtype=np.float32)
    kw = dict(dx=10.0, dt=0.1, steps=5, active_max_z=100.0)
    overlap = run(
        dem,
        h0,
        [_edge(N, 1, 4, INFLOW), _edge(N, 2, 5, INFLOW)],
        inflow_q=q,
        **kw,
    )
    assert overlap.code == 2
    same_range = run(
        dem,
        h0,
        [_edge(N, 1, 4, INFLOW), _edge(N, 1, 4, STAGE)],
        inflow_q=q,
        stage=np.zeros(5, dtype=np.float32),
        **kw,
    )
    assert same_range.code == 2
    adjacent = run(
        dem,
        h0,
        [_edge(N, 0, 2, INFLOW), _edge(N, 2, 4, INFLOW)],
        inflow_q=q,
        **kw,
    )
    assert adjacent.code == 0


def test_invalid_arguments_return_2() -> None:
    lib = _lib.load()
    rows = cols = 4
    dem = np.zeros((rows, cols), dtype=np.float32)
    h0 = np.zeros((rows, cols), dtype=np.float32)
    q = np.zeros(5, dtype=np.float32)
    max_h = np.zeros((rows, cols), dtype=np.float32)
    frames = np.zeros((2, rows, cols), dtype=np.float32)
    outflow = np.zeros(2, dtype=np.float32)
    stats = np.zeros(4, dtype=np.float64)
    edges = (_lib.BlEdge * 1)(_edge(N, 0, 2, INFLOW))
    base = dict(
        rows=rows,
        cols=cols,
        dx=10.0,
        dt=0.1,
        steps=5,
        manning_n=0.035,
        active_max_z=100.0,
        max_depth=10.0,
        n_frames=0,
        frame_every=1,
        n_edges=1,
    )

    def call(edge_arr=edges, **kw):
        params = _lib.BlParams(**{**base, **kw})
        return lib.bl_run(
            ctypes.byref(params),
            edge_arr,
            _ptr(dem),
            _ptr(h0),
            _ptr(q),
            None,
            _ptr(max_h),
            None,
            None,
            _ptr(stats, ctypes.c_double),
        )

    assert call() == 0
    assert (
        lib.bl_run(
            None,
            edges,
            _ptr(dem),
            _ptr(h0),
            _ptr(q),
            None,
            _ptr(max_h),
            None,
            None,
            _ptr(stats, ctypes.c_double),
        )
        == 2
    )
    assert call(rows=0) == 2
    assert call(cols=-1) == 2
    assert call(dx=0.0) == 2
    assert call(dt=-0.1) == 2
    assert call(steps=-1) == 2
    assert call(manning_n=-0.1) == 2
    assert call(max_depth=0.0) == 2
    assert call(n_edges=-1) == 2
    assert call(n_edges=1, edge_arr=None) == 2
    assert call(n_frames=-1) == 2
    assert call(n_frames=1, frame_every=0) == 2
    assert call(n_frames=2, frame_every=3) == 2  # 5 // 3 = 1 < 2

    def call_bad_edge(edge: _lib.BlEdge) -> int:
        arr = (_lib.BlEdge * 1)(edge)
        params = _lib.BlParams(**base)
        return lib.bl_run(
            ctypes.byref(params),
            arr,
            _ptr(dem),
            _ptr(h0),
            _ptr(q),
            None,
            _ptr(max_h),
            None,
            None,
            _ptr(stats, ctypes.c_double),
        )

    assert call_bad_edge(_edge(4, 0, 2, INFLOW)) == 2
    assert call_bad_edge(_edge(N, 0, 2, 3)) == 2
    assert call_bad_edge(_edge(N, 0, cols + 1, INFLOW)) == 2
    assert call_bad_edge(_edge(N, 2, 1, INFLOW)) == 2
    assert call_bad_edge(_edge(W, 0, rows + 1, INFLOW)) == 2
    assert call_bad_edge(_edge(S, 0, 2, FREE, float("nan"))) == 2

    params = _lib.BlParams(**{**base, "n_frames": 1})
    assert (
        lib.bl_run(
            ctypes.byref(params),
            edges,
            _ptr(dem),
            _ptr(h0),
            _ptr(q),
            None,
            _ptr(max_h),
            None,
            _ptr(outflow),
            _ptr(stats, ctypes.c_double),
        )
        == 2
    )
    assert (
        lib.bl_run(
            ctypes.byref(params),
            edges,
            _ptr(dem),
            _ptr(h0),
            _ptr(q),
            None,
            _ptr(max_h),
            _ptr(frames),
            _ptr(outflow),
            _ptr(stats, ctypes.c_double),
        )
        == 0
    )
    params = _lib.BlParams(**base)
    assert (
        lib.bl_run(
            ctypes.byref(params),
            edges,
            _ptr(dem),
            _ptr(h0),
            None,
            None,
            _ptr(max_h),
            None,
            None,
            _ptr(stats, ctypes.c_double),
        )
        == 2
    )


def test_concurrent_calls_are_independent() -> None:
    dem_a = np.zeros((12, 12), dtype=np.float32)
    h0_a = np.full((12, 12), 0.3, dtype=np.float32)
    dem_b = _rot_cw(dem_a)
    h0_b = _rot_cw(h0_a)
    q = np.full(50, 0.02, dtype=np.float32)

    def one(dem, h0, edge):
        return run(
            dem,
            h0,
            [_edge(edge, 3, 8, INFLOW)],
            inflow_q=q,
            dx=10.0,
            dt=0.1,
            steps=50,
            active_max_z=100.0,
            n_frames=2,
            frame_every=25,
        )

    serial_a = one(dem_a, h0_a, N)
    serial_b = one(dem_b, h0_b, E)
    jobs = [(dem_a, h0_a, N), (dem_b, h0_b, E)] * 4
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda args: one(*args), jobs))
    for i, res in enumerate(results):
        ref = serial_a if i % 2 == 0 else serial_b
        assert res.code == ref.code == 0
        np.testing.assert_array_equal(res.max_h, ref.max_h)
        assert res.frames is not None and ref.frames is not None
        np.testing.assert_array_equal(res.frames, ref.frames)
