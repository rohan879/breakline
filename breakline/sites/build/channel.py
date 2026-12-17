"""Channel step: candidate mask, keep rule, hole filling (SITES §4.2)."""

from __future__ import annotations

import math
from typing import Literal

import numpy as np
from scipy.ndimage import binary_fill_holes, label

CHANNEL_FRACTION_RANGE = (0.03, 0.15)


def _row_window_ns(candidate: np.ndarray, dx: float, window_m: float) -> np.ndarray:
    keep = candidate.copy()
    reach = math.floor(window_m / dx + 1e-9)
    for row in range(keep.shape[0]):
        cols = np.flatnonzero(keep[row])
        if len(cols) == 0:
            continue
        east = int(cols[-1])
        keep[row, : max(0, east - reach)] = False
    return keep


def _row_window_we(candidate: np.ndarray, dx: float, window_m: float) -> np.ndarray:
    keep = candidate.copy()
    reach = math.floor(window_m / dx + 1e-9)
    for col in range(keep.shape[1]):
        rows = np.flatnonzero(keep[:, col])
        if len(rows) == 0:
            continue
        south = int(rows[-1])
        keep[: max(0, south - reach), col] = False
    return keep


def _largest_through_component(candidate: np.ndarray, flow_axis: str) -> np.ndarray:
    labelled, count = label(candidate)  # 4-connected by default
    if count == 0:
        raise ValueError("no channel candidate cells")
    if flow_axis == "NS":
        inflow = np.unique(labelled[0, :])
        outflow = np.unique(labelled[-1, :])
    else:
        inflow = np.unique(labelled[:, 0])
        outflow = np.unique(labelled[:, -1])
    through = (set(inflow.tolist()) & set(outflow.tolist())) - {0}
    if not through:
        raise ValueError("no channel component touches both inflow and outflow edges")
    sizes = np.bincount(labelled.ravel())
    best = max(through, key=lambda k: int(sizes[k]))
    return labelled == best


def extract_channel(
    dem8: np.ndarray,
    *,
    dx: float,
    max_z: float,
    keep: Literal["row_window", "largest_component"],
    row_window_m: float,
    flow_axis: str,
) -> np.ndarray:
    """Return the main channel mask from the 8 m DEM (SITES §4.2)."""
    candidate = dem8 < max_z
    if keep == "row_window":
        if flow_axis == "NS":
            mask = _row_window_ns(candidate, dx, row_window_m)
        elif flow_axis == "WE":
            mask = _row_window_we(candidate, dx, row_window_m)
        else:
            raise ValueError(f"unknown flow_axis: {flow_axis}")
    elif keep == "largest_component":
        mask = _largest_through_component(candidate, flow_axis)
    else:
        raise ValueError(f"unknown channel keep rule: {keep}")
    return binary_fill_holes(mask).astype(bool)


def channel_fraction_warning(channel: np.ndarray) -> str | None:
    """Return a warning when channel cells are outside 3–15% of the grid."""
    fraction = float(channel.mean())
    low, high = CHANNEL_FRACTION_RANGE
    if low <= fraction <= high:
        return None
    return f"channel cells are {100.0 * fraction:.1f}% of the grid (expected 3–15%)"
