"""Ground sampling helpers shared by the bank profile builders (SITES §4.5)."""

from __future__ import annotations

import math

import numpy as np

from breakline.contracts import GridSpec


def point_in_channel(channel: np.ndarray, grid: GridSpec, x: float, y: float) -> bool:
    """Return True when (x, y) lies strictly inside a channel cell.

    Cell edges are excluded, so a point on the outer face of a channel cell is
    not in the channel.
    """
    c = math.floor((x - grid.x0) / grid.dx)
    r = math.floor((grid.y_top - y) / grid.dx)
    if not (0 <= r < grid.rows and 0 <= c < grid.cols):
        return False
    if not bool(channel[r, c]):
        return False
    x_lo = grid.x0 + c * grid.dx
    x_hi = x_lo + grid.dx
    y_hi = grid.y_top - r * grid.dx
    y_lo = y_hi - grid.dx
    return x_lo < x < x_hi and y_lo < y < y_hi


def sample_ground(
    dem: np.ndarray,
    channel: np.ndarray,
    grid: GridSpec,
    x: float,
    y: float,
) -> float | None:
    """Bilinear DEM value at (x, y) in metres.

    Returns None when the point is in the channel, outside the grid, or when
    any of the four interpolation cells is NaN.
    """
    x_max = grid.x0 + grid.cols * grid.dx
    y_min = grid.y_top - grid.rows * grid.dx
    if x < grid.x0 or x > x_max or y < y_min or y > grid.y_top:
        return None
    if point_in_channel(channel, grid, x, y):
        return None

    fx = (x - grid.x0) / grid.dx - 0.5
    fy = (grid.y_top - y) / grid.dx - 0.5
    fx = min(max(fx, 0.0), grid.cols - 1.0)
    fy = min(max(fy, 0.0), grid.rows - 1.0)

    c0 = int(math.floor(fx))
    r0 = int(math.floor(fy))
    c1 = min(c0 + 1, grid.cols - 1)
    r1 = min(r0 + 1, grid.rows - 1)
    tx = fx - c0
    ty = fy - r0

    values = (
        float(dem[r0, c0]) * (1 - tx) * (1 - ty)
        + float(dem[r0, c1]) * tx * (1 - ty)
        + float(dem[r1, c0]) * (1 - tx) * ty
        + float(dem[r1, c1]) * tx * ty
    )
    if not math.isfinite(values):
        return None
    return values
