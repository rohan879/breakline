"""Python wrapper for the flood engine (ENGINE §3, CONTRACTS §3 and §10)."""

from __future__ import annotations

import ctypes
import time
from dataclasses import dataclass
from functools import lru_cache

import numpy as np

from breakline.contracts import Event, SiteManifest, WindowName
from breakline.engine import _lib
from breakline.sites.sitepack import SitePack

EDGE_IDS = {"N": 0, "S": 1, "E": 2, "W": 3}
KIND_IDS = {"inflow": 0, "stage": 1, "free": 2}
DEFAULT_FRAMES = {"screen": 12, "full": 48}
# Running maxima start after this warm-up (ENGINE §2.5); a window must be at
# least 2x it or the kernel returns all-zero maxima.
WARMUP_S = 3600.0
MIN_WINDOW_S = 2 * WARMUP_S


class EngineError(RuntimeError):
    """The engine rejected the inputs or failed (bl_run returned 2 or another code)."""


@dataclass
class ParamOverrides:
    """Parameter perturbations used only by robustness checks (ENGINE §3)."""

    manning_n: float | None = None
    bed_delta_m: float = 0.0
    inflow_scale: float = 1.0


@dataclass
class RunOutput:
    max_depth: np.ndarray  # float32 [rows, cols]
    frames: np.ndarray  # float32 [n_frames, rows, cols]
    frame_times_s: list[float]  # seconds from window start
    outflow_m3s: np.ndarray  # float32 [n_frames]
    down_stage_max_m: float
    mass_error_pct: float
    unstable: bool
    wall_s: float


@dataclass
class SimInputs:
    """Arrays and parameters prepared for one bl_run call."""

    rows: int
    cols: int
    dx: float
    dt: float
    steps: int
    manning_n: float
    active_max_z: float
    max_depth_m: float
    n_frames: int
    frame_every: int
    frame_times_s: list[float]
    dem: np.ndarray  # float32 [rows, cols]
    h0: np.ndarray  # float32 [rows, cols]
    inflow_q: np.ndarray  # float32 [steps]
    stage: np.ndarray | None  # float32 [steps] or None
    edges: list[_lib.BlEdge]
    inflow_cells: int


@lru_cache(maxsize=1)
def _lib_handle() -> ctypes.CDLL:
    return _lib.load()


def engine_version() -> str:
    return _lib_handle().bl_version().decode()


def _interp_series(
    t_s: list[float], values: list[float], times: np.ndarray, name: str
) -> np.ndarray:
    t = np.asarray(t_s, dtype=np.float64)
    y = np.asarray(values, dtype=np.float64)
    if times.size and (times[0] < t[0] or times[-1] > t[-1]):
        raise ValueError(
            f"{name} series spans [{t[0]:g}, {t[-1]:g}] s; "
            f"window needs [{times[0]:g}, {times[-1]:g}] s"
        )
    return np.interp(times, t, y)


def _rating(rating, q: np.ndarray | float) -> np.ndarray:
    return rating.z0 + rating.a * np.power(q, rating.b)


def _uplift_shift(
    manifest: SiteManifest, q_t: np.ndarray, uplift_pct: float
) -> np.ndarray:
    if uplift_pct == 0.0:
        return np.zeros_like(q_t)
    if manifest.rating is None:
        raise EngineError("climate uplift requires manifest.rating")
    q_scaled = q_t * (1.0 + uplift_pct / 100.0)
    return _rating(manifest.rating, q_scaled) - _rating(manifest.rating, q_t)


def prepare_inputs(
    site: SitePack,
    event: Event,
    window: WindowName,
    dem: np.ndarray | None = None,
    uplift_pct: float = 0.0,
    n_frames: int | None = None,
    overrides: ParamOverrides | None = None,
) -> SimInputs:
    """Build the engine inputs for one (site, event, window) run (CONTRACTS §3)."""
    if window not in DEFAULT_FRAMES:
        raise ValueError(f"unknown window: {window!r} (expected 'screen' or 'full')")
    manifest = site.manifest
    grid = manifest.grid
    w = event.screen_window if window == "screen" else event.full_window
    if w.end_s - w.start_s < MIN_WINDOW_S:
        raise ValueError(
            f"window [{w.start_s}, {w.end_s}] s is shorter than 2x the "
            f"{WARMUP_S:g} s warm-up ({MIN_WINDOW_S:g} s)"
        )
    dt = float(manifest.dt_s)
    steps = int(round((w.end_s - w.start_s) / dt))
    if steps <= 0:
        raise ValueError(f"window [{w.start_s}, {w.end_s}] s has no time steps")
    times = float(w.start_s) + np.arange(steps, dtype=np.float64) * dt

    q_t = _interp_series(event.series.t_s, event.series.inflow_m3s, times, "inflow_m3s")
    s_ref = _interp_series(
        event.series.t_s, event.series.stage_ref_m, times, "stage_ref_m"
    )
    shift = _uplift_shift(manifest, q_t, float(uplift_pct))
    q_scaled = q_t * (1.0 + float(uplift_pct) / 100.0)
    inflow_scale = overrides.inflow_scale if overrides is not None else 1.0

    inflow_cells = sum(
        b.end - b.start + 1 for b in manifest.boundaries if b.kind == "inflow"
    )
    if inflow_cells > 0:
        inflow_q = q_scaled * inflow_scale / (inflow_cells * float(grid.dx))
    else:
        inflow_q = np.zeros(steps, dtype=np.float64)

    stage: np.ndarray | None = None
    if any(b.kind == "stage" for b in manifest.boundaries):
        if event.series.stage_down_m is not None:
            base = _interp_series(
                event.series.t_s, event.series.stage_down_m, times, "stage_down_m"
            )
        else:
            base = s_ref
        stage = np.ascontiguousarray(base + shift, dtype=np.float32)

    z = np.array(site.dem if dem is None else dem, dtype=np.float32, copy=True)
    if z.shape != (grid.rows, grid.cols):
        raise ValueError(
            f"dem shape {z.shape} does not match grid {(grid.rows, grid.cols)}"
        )
    if overrides is not None and overrides.bed_delta_m:
        z[site.channel] -= np.float32(overrides.bed_delta_m)

    s0 = float(s_ref[0] + shift[0])
    h0 = np.where(
        site.channel,
        np.maximum(0.0, s0 - manifest.initial_slope * site.chan_dist - z),
        0.0,
    ).astype(np.float32)

    if n_frames is None:
        n_frames = DEFAULT_FRAMES[window]
    n_frames = int(n_frames)
    if n_frames < 0:
        raise ValueError("n_frames must be >= 0")
    if n_frames > 0:
        frame_every = steps // n_frames
        if frame_every <= 0:
            raise ValueError(f"window has {steps} steps, too few for {n_frames} frames")
        frame_times_s = [float((i + 1) * frame_every * dt) for i in range(n_frames)]
    else:
        frame_every = 0
        frame_times_s = []

    manning_n = (
        overrides.manning_n
        if overrides is not None and overrides.manning_n is not None
        else manifest.manning_n
    )
    # Manifest boundaries are inclusive at both ends (site check spans
    # start..end+1); the engine ABI takes an exclusive end (CONTRACTS §10).
    edges = [
        _lib.BlEdge(
            edge=EDGE_IDS[b.edge],
            start=b.start,
            end=b.end + 1,
            kind=KIND_IDS[b.kind],
            free_slope=float(b.free_slope) if b.free_slope is not None else 0.0,
        )
        for b in manifest.boundaries
    ]

    return SimInputs(
        rows=grid.rows,
        cols=grid.cols,
        dx=float(grid.dx),
        dt=dt,
        steps=steps,
        manning_n=float(manning_n),
        active_max_z=float(manifest.active_max_z),
        max_depth_m=float(manifest.max_depth_m),
        n_frames=n_frames,
        frame_every=frame_every,
        frame_times_s=frame_times_s,
        dem=np.ascontiguousarray(z, dtype=np.float32),
        h0=np.ascontiguousarray(h0, dtype=np.float32),
        inflow_q=np.ascontiguousarray(inflow_q, dtype=np.float32),
        stage=stage,
        edges=edges,
        inflow_cells=inflow_cells,
    )


def _f32_ptr(arr: np.ndarray | None):
    if arr is None:
        return None
    return arr.ctypes.data_as(ctypes.POINTER(ctypes.c_float))


def simulate(
    site: SitePack,
    event: Event,
    window: WindowName,
    dem: np.ndarray | None = None,
    uplift_pct: float = 0.0,
    n_frames: int | None = None,
    overrides: ParamOverrides | None = None,
) -> RunOutput:
    """Run one simulation and return its depth fields and statistics."""
    inp = prepare_inputs(
        site,
        event,
        window,
        dem=dem,
        uplift_pct=uplift_pct,
        n_frames=n_frames,
        overrides=overrides,
    )
    lib = _lib_handle()
    params = _lib.BlParams(
        rows=inp.rows,
        cols=inp.cols,
        dx=inp.dx,
        dt=inp.dt,
        steps=inp.steps,
        manning_n=inp.manning_n,
        active_max_z=inp.active_max_z,
        max_depth=inp.max_depth_m,
        n_frames=inp.n_frames,
        frame_every=inp.frame_every,
        n_edges=len(inp.edges),
    )
    edge_arr = (_lib.BlEdge * len(inp.edges))(*inp.edges) if inp.edges else None
    max_h = np.zeros((inp.rows, inp.cols), dtype=np.float32)
    if inp.n_frames > 0:
        frames = np.zeros((inp.n_frames, inp.rows, inp.cols), dtype=np.float32)
        outflow = np.zeros(inp.n_frames, dtype=np.float32)
    else:
        frames = np.empty((0, inp.rows, inp.cols), dtype=np.float32)
        outflow = np.empty(0, dtype=np.float32)
    stats = np.zeros(4, dtype=np.float64)

    t0 = time.perf_counter()
    code = lib.bl_run(
        ctypes.byref(params),
        edge_arr,
        _f32_ptr(inp.dem),
        _f32_ptr(inp.h0),
        _f32_ptr(inp.inflow_q),
        _f32_ptr(inp.stage),
        _f32_ptr(max_h),
        _f32_ptr(frames) if inp.n_frames > 0 else None,
        _f32_ptr(outflow) if inp.n_frames > 0 else None,
        stats.ctypes.data_as(ctypes.POINTER(ctypes.c_double)),
    )
    wall_s = time.perf_counter() - t0

    if code == 2:
        raise EngineError("engine rejected the inputs (bl_run returned 2)")
    if code not in (0, 1):
        raise EngineError(f"engine failed (bl_run returned {code})")

    unstable = code == 1
    if unstable:
        mass_error_pct = float("nan")
        down_stage_max_m = 0.0
    else:
        inflow_volume = float(stats[1])
        mass_error_pct = (
            100.0 * abs(float(stats[0])) / inflow_volume if inflow_volume > 0 else 0.0
        )
        down_stage_max_m = float(stats[3])

    return RunOutput(
        max_depth=max_h,
        frames=frames,
        frame_times_s=inp.frame_times_s,
        outflow_m3s=outflow,
        down_stage_max_m=down_stage_max_m,
        mass_error_pct=mass_error_pct,
        unstable=unstable,
        wall_s=wall_s,
    )
