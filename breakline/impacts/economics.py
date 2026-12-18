"""Damage function and screening-level capital cost (IMPACTS §3.1, §4)."""

from __future__ import annotations

import numpy as np
import shapely

from breakline.schemes.compiler import CompiledScheme
from breakline.sites.sitepack import SitePack

# JRC global flood depth-damage functions: Europe, residential (IMPACTS §3.1).
DAMAGE_DEPTHS_M = np.array(
    [0.0, 0.5, 1.0, 1.5, 2.0, 3.0, 4.0, 5.0, 6.0], dtype=np.float64
)
DAMAGE_FRACTIONS = np.array(
    [0.0, 0.25, 0.40, 0.50, 0.60, 0.75, 0.85, 0.95, 1.00], dtype=np.float64
)
MAX_DAMAGE_GBP_PER_M2 = 1000.0

WALL_RATE_LOW = 2200.0  # h < 1.2 m
WALL_RATE_MID = 4500.0  # 1.2 m <= h < 2.1 m
WALL_RATE_HIGH = 5540.0  # h >= 2.1 m
DEMOUNTABLE_RATE = 4200.0

URBAN_FACTOR = 6.0
URBAN_BUILDING_DISTANCE_M = 50.0
COST_ROUNDING_GBP = 10_000.0


def damage_fraction(depth_m: float | np.ndarray) -> np.ndarray:
    """Linear interpolation of the JRC depth-damage curve; 0 below 0 m, 1 above 6 m."""
    return np.interp(depth_m, DAMAGE_DEPTHS_M, DAMAGE_FRACTIONS, left=0.0, right=1.0)


def damage_gbp(site: SitePack, bld_depth_m: np.ndarray) -> float:
    """Damage in GBP: sum over buildings with units >= 1 of frac(d) * footprint_m2 * £1,000."""
    units = np.array([b["units"] for b in site.buildings], dtype=np.int64)
    footprint = np.array([b["footprint_m2"] for b in site.buildings], dtype=np.float64)
    counts = units >= 1
    if not counts.any():
        return 0.0
    frac = damage_fraction(np.asarray(bld_depth_m, dtype=np.float64))
    return float(np.sum(frac[counts] * footprint[counts] * MAX_DAMAGE_GBP_PER_M2))


def embankment_rate(volume_m3: float) -> float:
    """Embankment fill rate (£/m³) by the scheme's total embankment fill volume."""
    if volume_m3 < 500.0:
        return 291.0
    if volume_m3 < 5000.0:
        return 146.0
    if volume_m3 <= 15000.0:
        return 99.0
    return 51.0


def _wall_rate(mean_height_m: float) -> float:
    if mean_height_m < 1.2:
        return WALL_RATE_LOW
    if mean_height_m < 2.1:
        return WALL_RATE_MID
    return WALL_RATE_HIGH


def _embankment_area_per_m(mean_height_m: float) -> float:
    # 3 m crest, 1:3 slopes (IMPACTS §4).
    return mean_height_m * (3.0 + 3.0 * mean_height_m)


def _building_points(site: SitePack) -> np.ndarray:
    """Cell centres of every building cell (grid coordinates)."""
    cells = np.unique(site.building_cells.bld_cells)
    if cells.size == 0:
        return shapely.points(np.empty(0), np.empty(0))
    grid = site.manifest.grid
    rows, cols = np.divmod(cells, grid.cols)
    x = grid.x0 + (cols + 0.5) * grid.dx
    y = grid.y_top - (rows + 0.5) * grid.dx
    return shapely.points(x, y)


def _element_parts(compiled: CompiledScheme) -> list[list[tuple[str, float, float]]]:
    """(kind, length_m, mean_height_m) for each priced constituent of every element.

    Template elements are priced from their constituents, never from the
    representative kind (IMPACTS §4, ENGINE §6 step 13).
    """
    parts_by_element: list[list[tuple[str, float, float]]] = []
    for index, stat in enumerate(compiled.stats):
        parts = compiled.template_parts.get(index)
        if parts is not None:
            parts_by_element.append(
                [(p.kind, p.length_m, p.mean_height_m) for p in parts]
            )
        else:
            if stat.template_id is not None:
                raise ValueError(f"template element {index} has no template_parts")
            parts_by_element.append([(stat.kind, stat.length_m, stat.mean_height_m)])
    return parts_by_element


def cost_scheme(site: SitePack, compiled: CompiledScheme) -> float:
    """Screening-level capital cost in GBP, rounded to £10,000 (IMPACTS §4)."""
    if not compiled.stats:
        return 0.0

    elements = _element_parts(compiled)
    embankment_volume = sum(
        length_m * _embankment_area_per_m(mean_h)
        for parts in elements
        for kind, length_m, mean_h in parts
        if kind == "embankment"
    )
    emb_rate = embankment_rate(embankment_volume) if embankment_volume > 0.0 else 0.0
    points = _building_points(site)

    total = 0.0
    for parts, line in zip(elements, compiled.element_lines, strict=True):
        element_cost = 0.0
        for kind, length_m, mean_h in parts:
            if kind == "wall":
                element_cost += length_m * _wall_rate(mean_h)
            elif kind == "demountable":
                element_cost += length_m * DEMOUNTABLE_RATE
            elif kind == "embankment":
                element_cost += length_m * _embankment_area_per_m(mean_h) * emb_rate
            else:  # pragma: no cover - ElementKind is a closed Literal
                raise ValueError(f"unknown element kind: {kind}")

        if (
            points.size
            and float(shapely.distance(line, points).min()) <= URBAN_BUILDING_DISTANCE_M
        ):
            element_cost *= URBAN_FACTOR
        total += element_cost

    return float(round(total / COST_ROUNDING_GBP) * COST_ROUNDING_GBP)
