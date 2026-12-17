"""Bank line tracing from the channel mask (SITES §4.4)."""

from __future__ import annotations

import numpy as np
from shapely.geometry import LineString

from breakline.contracts import Bank, GridSpec

SMOOTH_WINDOW = 5
SIMPLIFY_TOLERANCE_M = 2.0
MAX_MISSING_FRACTION = 0.05


def _moving_average(values: np.ndarray, window: int = SMOOTH_WINDOW) -> np.ndarray:
    """Centred moving average; the window shrinks at the ends."""
    if len(values) < 2:
        return values.astype(np.float64)
    half = window // 2
    smoothed = np.empty(len(values), dtype=np.float64)
    for index in range(len(values)):
        lo = max(0, index - half)
        hi = min(len(values), index + half + 1)
        smoothed[index] = values[lo:hi].mean()
    return smoothed


def trace_banks(
    channel: np.ndarray, grid: GridSpec, flow_axis: str
) -> dict[Bank, LineString]:
    """Trace the left and right bank lines downstream (SITES §4.4).

    Bank points sit on the outer face of the first and last channel cell of
    each row (NS) or column (WE), at the cell centre along the flow axis. Each
    bank is smoothed with a 5-point moving average and simplified with a 2 m
    tolerance.
    """
    if flow_axis == "NS":
        lines_axis = range(grid.rows)
        has = channel.any(axis=1)
    elif flow_axis == "WE":
        lines_axis = range(grid.cols)
        has = channel.any(axis=0)
    else:
        raise ValueError(f"unknown flow_axis: {flow_axis}")

    total = len(list(lines_axis))
    missing = int(total - int(has.sum()))
    if missing > MAX_MISSING_FRACTION * total:
        raise ValueError(
            f"{missing} of {total} rows/columns have no channel cell "
            f"(limit {100.0 * MAX_MISSING_FRACTION:.0f}%)"
        )

    left_points: list[tuple[float, float]] = []
    right_points: list[tuple[float, float]] = []
    for index in lines_axis:
        if flow_axis == "NS":
            cells = np.flatnonzero(channel[index, :])
            if len(cells) == 0:
                continue
            first, last = int(cells[0]), int(cells[-1])
            y = grid.y_top - (index + 0.5) * grid.dx
            right_x = grid.x0 + first * grid.dx  # west face
            left_x = grid.x0 + (last + 1) * grid.dx  # east face
            right_points.append((right_x, y))
            left_points.append((left_x, y))
        else:
            cells = np.flatnonzero(channel[:, index])
            if len(cells) == 0:
                continue
            first, last = int(cells[0]), int(cells[-1])
            x = grid.x0 + (index + 0.5) * grid.dx
            left_y = grid.y_top - first * grid.dx  # north face
            right_y = grid.y_top - (last + 1) * grid.dx  # south face
            left_points.append((x, left_y))
            right_points.append((x, right_y))

    banks: dict[Bank, LineString] = {}
    for bank, points in (("left", left_points), ("right", right_points)):
        if len(points) < 2:
            raise ValueError(f"bank {bank!r} has fewer than two points")
        array = np.asarray(points, dtype=np.float64)
        # Smooth the cross-stream coordinate only: x for NS flow, y for WE.
        # The along-stream coordinate (row/column centres) must stay exact.
        cross_stream = 0 if flow_axis == "NS" else 1
        array[:, cross_stream] = _moving_average(array[:, cross_stream])
        line = LineString(array.tolist()).simplify(SIMPLIFY_TOLERANCE_M)
        # NS rows already run north -> south and WE columns west -> east,
        # which is downstream for both axes; orient defensively anyway.
        banks[bank] = _orient_downstream(line, flow_axis)
    return banks


def _orient_downstream(line: LineString, flow_axis: str) -> LineString:
    coords = list(line.coords)
    if flow_axis == "NS":
        downstream = coords[0][1] < coords[-1][1]
    else:
        downstream = coords[0][0] > coords[-1][0]
    if downstream:
        coords.reverse()
        return LineString(coords)
    return line
