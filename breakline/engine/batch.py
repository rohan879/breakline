"""Concurrent batch simulation (ENGINE §3)."""

from __future__ import annotations

from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor, as_completed

import numpy as np

from breakline.config import get_settings
from breakline.contracts import Event, WindowName
from breakline.engine.solver import ParamOverrides, RunOutput, simulate
from breakline.sites.sitepack import SitePack


def simulate_batch_as_completed(
    site: SitePack,
    event: Event,
    window: WindowName,
    dems: list[np.ndarray | None],
    *,
    uplift_pct: float = 0.0,
    n_frames: int | None = None,
    overrides: ParamOverrides | None = None,
) -> Iterator[tuple[int, RunOutput]]:
    """Yield ``(input_index, output)`` as each run finishes.

    An unstable run is yielded with ``unstable=True``; an ``EngineError`` is raised
    when its run would be yielded. Closing the iterator early cancels pending runs.
    """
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
        for index, dem in enumerate(dems):
            yield index, run_one(dem)
        return
    pool = ThreadPoolExecutor(max_workers=workers)
    try:
        futures = {pool.submit(run_one, dem): index for index, dem in enumerate(dems)}
        for future in as_completed(futures):
            yield futures[future], future.result()
    finally:
        pool.shutdown(wait=True, cancel_futures=True)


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
    outputs: dict[int, RunOutput] = {}
    for index, output in simulate_batch_as_completed(
        site,
        event,
        window,
        dems,
        uplift_pct=uplift_pct,
        n_frames=n_frames,
        overrides=overrides,
    ):
        outputs[index] = output
    return [outputs[index] for index in range(len(dems))]
