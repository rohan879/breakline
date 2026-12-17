"""Concurrent batch simulation (ENGINE §3)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import numpy as np

from breakline.config import get_settings
from breakline.contracts import Event, WindowName
from breakline.engine.solver import ParamOverrides, RunOutput, simulate
from breakline.sites.sitepack import SitePack


def simulate_batch(
    site: SitePack,
    event: Event,
    window: WindowName,
    dems: list[np.ndarray | None],
    *,
    uplift_pct: float = 0.0,
    n_frames: int | None = None,
    overrides: ParamOverrides | None = None,
) -> list[RunOutput]:
    """Run one simulation per DEM with a thread pool; preserves input order."""
    workers = max(1, int(get_settings().sim_workers))

    def run_one(dem: np.ndarray | None) -> RunOutput:
        return simulate(
            site,
            event,
            window,
            dem=dem,
            uplift_pct=uplift_pct,
            n_frames=n_frames,
            overrides=overrides,
        )

    if workers == 1 or len(dems) <= 1:
        return [run_one(dem) for dem in dems]
    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(run_one, dems))
