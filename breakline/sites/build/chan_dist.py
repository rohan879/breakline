"""Distance along the flow axis from the gauge (SITES §4.3)."""

from __future__ import annotations

import numpy as np

from breakline.contracts import GridSpec


def chan_dist(
    channel: np.ndarray,
    grid: GridSpec,
    gauge_xy: tuple[float, float],
    flow_axis: str,
) -> np.ndarray:
    """Distance along the flow axis from the gauge, positive downstream.

    NS flow: ``y_gauge - y_cell``; WE flow: ``x_cell - x_gauge``. Channel cells
    get the value; off-channel cells are NaN.
    """
    rows = grid.y_top - (np.arange(grid.rows, dtype=np.float64) + 0.5) * grid.dx
    cols = grid.x0 + (np.arange(grid.cols, dtype=np.float64) + 0.5) * grid.dx
    if flow_axis == "NS":
        values = (gauge_xy[1] - rows)[:, None] * np.ones((1, grid.cols))
    elif flow_axis == "WE":
        values = (cols - gauge_xy[0])[None, :] * np.ones((grid.rows, 1))
    else:
        raise ValueError(f"unknown flow_axis: {flow_axis}")
    dist = np.full((grid.rows, grid.cols), np.nan, dtype=np.float32)
    dist[channel] = values[channel].astype(np.float32)
    return dist
