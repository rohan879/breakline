"""Bank-line geometry helpers shared by the scheme compiler and site builder (ENGINE §6)."""

from __future__ import annotations

import math
from typing import Literal

import numpy as np
from shapely.geometry import LineString
from shapely.ops import substring

from breakline.contracts import Bank, GridSpec
from breakline.sites.sitepack import SitePack

TIE_IN_MAX_M = 300.0
EndName = Literal["start", "end"]


def bank_segment(
    site: SitePack, bank: Bank, from_ch: float, to_ch: float
) -> LineString:
    """Return the part of a bank alignment between two chainages (m from its upstream end)."""
    return substring(site.banks[bank], from_ch, to_ch)


def offset_landward(line: LineString, bank: Bank, setback: float) -> LineString:
    """Offset a downstream-oriented bank line landward by ``setback`` metres.

    Bank lines are oriented downstream, so the land lies to the left of the left
    bank line and to the right of the right bank line. When a tight bend splits
    the offset into several parts, the longest part is kept.
    """
    if setback < 0:
        raise ValueError(f"setback must be >= 0, got {setback}")
    if setback == 0:
        return line
    offset = line.offset_curve(setback if bank == "left" else -setback)
    if isinstance(offset, LineString):
        if offset.is_empty:
            raise ValueError(
                f"offset produced no line for bank {bank!r} at setback {setback} m"
            )
        return offset
    parts = [
        part
        for part in getattr(offset, "geoms", ())
        if isinstance(part, LineString) and not part.is_empty
    ]
    if not parts:
        raise ValueError(
            f"offset produced no line for bank {bank!r} at setback {setback} m"
        )
    return max(parts, key=lambda part: part.length)


def dem_value(dem: np.ndarray, grid: GridSpec, x: float, y: float) -> float | None:
    """Bilinearly sample ``dem`` at (x, y), or return None outside the grid bbox."""
    x_max = grid.x0 + grid.cols * grid.dx
    y_min = grid.y_top - grid.rows * grid.dx
    if not (grid.x0 <= x <= x_max and y_min <= y <= grid.y_top):
        return None
    fx = min(max((x - grid.x0) / grid.dx - 0.5, 0.0), grid.cols - 1.0)
    fy = min(max((grid.y_top - y) / grid.dx - 0.5, 0.0), grid.rows - 1.0)
    i0 = int(math.floor(fx))
    j0 = int(math.floor(fy))
    i1 = min(i0 + 1, grid.cols - 1)
    j1 = min(j0 + 1, grid.rows - 1)
    wx = fx - i0
    wy = fy - j0
    top = float(dem[j0, i0]) * (1 - wx) + float(dem[j0, i1]) * wx
    bottom = float(dem[j1, i0]) * (1 - wx) + float(dem[j1, i1]) * wx
    return top * (1 - wy) + bottom * wy


def _coords(line: LineString) -> list[tuple[float, float]]:
    return [(float(c[0]), float(c[1])) for c in line.coords]


def _end_point(line: LineString, end: EndName) -> tuple[float, float]:
    coords = _coords(line)
    return coords[0] if end == "start" else coords[-1]


def _tangent_at(line: LineString, end: EndName) -> tuple[float, float]:
    """Unit vector of the line's downstream direction at one end."""
    coords = _coords(line)
    pairs = (
        [(a, b) for a, b in zip(coords, coords[1:])]
        if end == "start"
        else [(a, b) for a, b in zip(coords[-2::-1], coords[::-1])]
    )
    for a, b in pairs:
        dx, dy = b[0] - a[0], b[1] - a[1]
        norm = math.hypot(dx, dy)
        if norm > 0:
            return dx / norm, dy / norm
    raise ValueError("line has no direction")


def tie_in(
    site: SitePack,
    line: LineString,
    bank: Bank,
    end: EndName,
    crest_m_aod: float,
    *,
    max_length_m: float = TIE_IN_MAX_M,
) -> LineString | None:
    """Return the straight tie-in from one end of ``line`` to the first point
    landward where the original DEM is at or above ``crest_m_aod``.

    Steps landward perpendicular to the line's end direction in increments of
    ``dx`` for up to ``max_length_m`` (ENGINE §6 step 4). Returns None when no
    point qualifies within that distance or a step leaves the domain.
    """
    grid = site.manifest.grid
    x_min, x_max = grid.x0, grid.x0 + grid.cols * grid.dx
    y_min, y_max = grid.y_top - grid.rows * grid.dx, grid.y_top
    x, y = _end_point(line, end)
    tx, ty = _tangent_at(line, end)
    nx, ny = (-ty, tx) if bank == "left" else (ty, -tx)
    dist = float(grid.dx)
    while dist <= max_length_m + 1e-9:
        px, py = x + nx * dist, y + ny * dist
        # A point on the grid boundary counts as reaching the domain edge.
        if not (x_min < px < x_max and y_min < py < y_max):
            return None
        z = dem_value(site.dem, grid, px, py)
        assert z is not None
        if z >= crest_m_aod:
            return LineString([(x, y), (px, py)])
        dist += grid.dx
    return None
