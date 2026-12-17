"""Impact diagnostics (IMPACTS §3.2)."""

from __future__ import annotations

import math
from collections import Counter
from typing import TYPE_CHECKING

import numpy as np
import shapely
from rasterio.features import rasterize
from rasterio.transform import from_origin
from scipy.ndimage import distance_transform_edt
from shapely.geometry import LineString, Point, mapping

from breakline.contracts import Brief, Diagnostic, RunMetrics
from breakline.schemes.compiler import CompiledScheme
from breakline.sites.sitepack import SitePack

if TYPE_CHECKING:
    from breakline.impacts.metrics import BaselineState, BuildingState

AFFECTED_DEPTH_M = 0.10
DEEPER_THRESHOLD_M = 0.05
OVERTOP_WARNING_M = 0.05
OVERTOP_CRITICAL_M = 0.30
PROTECTED_ZONE_M = 150.0
OUTFLANKED_CRITICAL_PROPERTIES = 3
DEEPER_AREA_THRESHOLD_M2 = 5000.0
PRIORITY_PROTECTED_SHARE = 0.50


def _building_centroids(site: SitePack) -> np.ndarray:
    """Mean cell centre of each building's cells, in EPSG:27700 (shape [n, 2])."""
    grid = site.manifest.grid
    ptr = site.building_cells.bld_ptr
    cells = site.building_cells.bld_cells
    n = len(ptr) - 1
    rows, cols = np.divmod(cells, grid.cols)
    xs = grid.x0 + (cols + 0.5) * grid.dx
    ys = grid.y_top - (rows + 0.5) * grid.dx
    counts = np.diff(ptr)
    out = np.zeros((n, 2), dtype=np.float64)
    nonempty = counts > 0
    starts = ptr[:-1][nonempty]
    if starts.size:
        out[nonempty, 0] = np.add.reduceat(xs, starts) / counts[nonempty]
        out[nonempty, 1] = np.add.reduceat(ys, starts) / counts[nonempty]
    return out


def _cell_centre(site: SitePack, flat: int) -> tuple[float, float]:
    grid = site.manifest.grid
    row, col = divmod(int(flat), grid.cols)
    return (
        float(grid.x0 + (col + 0.5) * grid.dx),
        float(grid.y_top - (row + 0.5) * grid.dx),
    )


def _area_names(site: SitePack) -> dict[str, str]:
    return {a["id"]: a.get("name") or a["id"] for a in site.areas}


def _majority_area_name(site: SitePack, building_indices: np.ndarray) -> str | None:
    """Area name when more than half of the given buildings share one area."""
    idx = [int(i) for i in building_indices]
    if not idx:
        return None
    ids = [site.buildings[i].get("area_id") for i in idx]
    counts = Counter(area_id for area_id in ids if area_id)
    if not counts:
        return None
    area_id, count = counts.most_common(1)[0]
    if count * 2 > len(idx):
        return _area_names(site).get(area_id, area_id)
    return None


def _chainage(site: SitePack, x: float, y: float) -> int | None:
    """Chainage of (x, y) projected on the nearest bank alignment."""
    if not site.banks:
        return None
    point = Point(x, y)
    line = min(site.banks.values(), key=lambda bank_line: bank_line.distance(point))
    return int(round(line.project(point)))


def _compass_end(line: LineString, end: str, lookback_m: float) -> str:
    """Compass name of one end of ``line`` ("start" or "end").

    Named from the outward direction of the line near that end: the end point
    minus the point ``lookback_m`` along the line from it (capped at half the
    line length). A long tie-in at the other end does not change the name, and
    sub-metre stubs left by offsetting do not either. A tied end is named by its
    tie-in direction.
    """
    length = float(line.length)
    coords = list(line.coords)
    if length <= 0.0:
        return "north"
    back = min(lookback_m, length / 2.0)
    if end == "start":
        tip = coords[0]
        ref = line.interpolate(back)
    else:
        tip = coords[-1]
        ref = line.interpolate(length - back)
    dx = float(tip[0]) - ref.x
    dy = float(tip[1]) - ref.y
    if abs(dy) >= abs(dx):
        return "north" if dy >= 0 else "south"
    return "east" if dx >= 0 else "west"


def _protected_zone(site: SitePack, line: LineString, edt: np.ndarray):
    """Landward side of the element line within 150 m (IMPACTS §3.2).

    Both single-sided 150 m buffers are built and the one whose centroid is
    farther from the channel (``edt = distance_transform_edt(~channel)``, sampled
    at the centroid's cell) is kept. This is the IMPACTS §3.2 polyline rule; it
    is used for bank elements too, because ``evaluate`` receives a
    ``CompiledScheme``, which does not record each element's bank (logged in
    PROGRESS "Decisions and changes"). It is not always the bank-sign side: near
    a bend or a tie-in the centroid rule can pick the other side.

    Tie-break: when both centroids sample the same distance, keep the buffer
    that covers fewer channel cells (the protected zone is land; the river-side
    buffer of a bank wall covers the channel), then the one whose cells are
    farther from the channel on average.
    """
    left = line.buffer(PROTECTED_ZONE_M, single_sided=True)
    right = line.buffer(-PROTECTED_ZONE_M, single_sided=True)
    grid = site.manifest.grid

    def centroid_distance(geom) -> float:
        if geom.is_empty:
            return -1.0
        centroid = geom.centroid
        col = int((centroid.x - grid.x0) // grid.dx)
        row = int((grid.y_top - centroid.y) // grid.dx)
        col = min(max(col, 0), grid.cols - 1)
        row = min(max(row, 0), grid.rows - 1)
        return float(edt[row, col])

    def tie_key(geom) -> tuple[int, float]:
        """(-channel cells, mean channel distance): larger is more landward."""
        if geom.is_empty:
            return (-(grid.rows * grid.cols) - 1, -1.0)
        mask = rasterize(
            [(mapping(geom), 1)],
            out_shape=(grid.rows, grid.cols),
            transform=from_origin(grid.x0, grid.y_top, grid.dx, grid.dx),
            fill=0,
            dtype="uint8",
        ).astype(bool)
        if not mask.any():
            return (0, -1.0)
        return (-int((mask & site.channel).sum()), float(edt[mask].mean()))

    d_left, d_right = centroid_distance(left), centroid_distance(right)
    if d_left != d_right:
        return left if d_left > d_right else right
    return left if tie_key(left) > tie_key(right) else right


def _downstream_edge_centre(site: SitePack) -> tuple[float, float] | None:
    boundaries = site.manifest.boundaries
    boundary = next((b for b in boundaries if b.kind in ("stage", "free")), None)
    if boundary is None:
        boundary = next((b for b in boundaries if b.kind != "inflow"), None)
    if boundary is None:
        return None
    grid = site.manifest.grid
    mid = (boundary.start + boundary.end + 1) / 2.0  # cell boundary centre
    if boundary.edge in ("N", "S"):
        x = grid.x0 + mid * grid.dx
        row = 0 if boundary.edge == "N" else grid.rows - 1
        y = grid.y_top - (row + 0.5) * grid.dx
    else:
        y = grid.y_top - mid * grid.dx
        col = 0 if boundary.edge == "W" else grid.cols - 1
        x = grid.x0 + (col + 0.5) * grid.dx
    return (float(x), float(y))


def _element_line(compiled: CompiledScheme, index: int) -> LineString:
    if index < len(compiled.element_lines):
        return compiled.element_lines[index]
    return LineString(compiled.stats[index].line)


def _element_cells(compiled: CompiledScheme, index: int) -> np.ndarray:
    if index < len(compiled.element_cells):
        return np.asarray(compiled.element_cells[index], dtype=np.int64)
    return np.empty(0, dtype=np.int64)


def diagnostics(
    site: SitePack,
    brief: Brief,
    compiled: CompiledScheme,
    h_max: np.ndarray,
    base: BaselineState,
    state: BuildingState,
    metrics: RunMetrics,
) -> list[Diagnostic]:
    """Build the impacts diagnostics for one evaluated run (IMPACTS §3.2)."""
    grid = site.manifest.grid
    h = np.asarray(h_max, dtype=np.float64)
    hb = np.asarray(base.h_max, dtype=np.float64)
    units = np.array([b["units"] for b in site.buildings], dtype=np.int64)
    centroids = _building_centroids(site)
    points = shapely.points(centroids[:, 0], centroids[:, 1])
    counted = units >= 1
    flooded_both = base.bld_flooded & state.flooded & counted
    edt = distance_transform_edt(~site.channel)
    out: list[Diagnostic] = []

    # Per-element diagnostics: overtopped, else outflanked.
    for index in range(len(compiled.stats)):
        cells = _element_cells(compiled, index)
        line = _element_line(compiled, index)
        element_index = compiled.stats[index].index
        zone = (
            _protected_zone(site, line, edt)
            if not line.is_empty and line.length > 0
            else None
        )
        in_zone = (
            shapely.contains(zone, points)
            if zone is not None and not zone.is_empty and points.size
            else np.zeros(len(site.buildings), dtype=bool)
        )

        overtopped = False
        if cells.size:
            depths = h.ravel()[cells]
            max_index = int(np.argmax(depths))
            max_depth = float(depths[max_index])
            if max_depth >= OVERTOP_WARNING_M:
                overtopped = True
                severity = "critical" if max_depth >= OVERTOP_CRITICAL_M else "warning"
                location = _cell_centre(site, int(cells[max_index]))
                area = _majority_area_name(
                    site, np.flatnonzero(state.flooded & counted & in_zone)
                )
                if area is not None:
                    place = f"in {area}"
                else:
                    chainage = _chainage(site, *location)
                    place = (
                        f"at ch {chainage} m"
                        if chainage is not None
                        else f"at ({location[0]:.0f}, {location[1]:.0f}) m"
                    )
                out.append(
                    Diagnostic(
                        code="overtopped",
                        severity=severity,
                        source="impacts",
                        element_index=element_index,
                        message=f"Overtopped by {max_depth:.2f} m {place}",
                        location=location,
                        value=max_depth,
                    )
                )

        if not overtopped and zone is not None and not zone.is_empty:
            behind = flooded_both & in_zone
            count = int(units[behind].sum())
            if count >= 1:
                building_centroid = centroids[np.flatnonzero(behind)].mean(axis=0)
                coords = list(line.coords)
                start = (float(coords[0][0]), float(coords[0][1]))
                end = (float(coords[-1][0]), float(coords[-1][1]))
                start_dist = math.hypot(
                    start[0] - building_centroid[0], start[1] - building_centroid[1]
                )
                end_dist = math.hypot(
                    end[0] - building_centroid[0], end[1] - building_centroid[1]
                )
                chosen_end = "start" if start_dist <= end_dist else "end"
                chosen = start if chosen_end == "start" else end
                end_name = _compass_end(line, chosen_end, grid.dx)
                severity = (
                    "critical" if count >= OUTFLANKED_CRITICAL_PROPERTIES else "warning"
                )
                noun = "property" if count == 1 else "properties"
                verb = "floods" if count == 1 else "flood"
                out.append(
                    Diagnostic(
                        code="outflanked",
                        severity=severity,
                        source="impacts",
                        element_index=element_index,
                        message=(
                            f"Water got round the {end_name} end: {count} "
                            f"{noun} behind this wall still {verb}"
                        ),
                        location=chosen,
                        value=float(count),
                    )
                )

    # transfers_flooding.
    if metrics.properties_newly_flooded > 0:
        newly = ~base.bld_flooded & state.flooded & counted
        newly_idx = np.flatnonzero(newly)
        location: tuple[float, float] | None = None
        if newly_idx.size:
            centroid = centroids[newly_idx].mean(axis=0)
            location = (float(centroid[0]), float(centroid[1]))
        area = _majority_area_name(site, newly_idx)
        if area is not None:
            place = f"in {area}"
        elif location is not None:
            chainage = _chainage(site, *location)
            place = (
                f"near ch {chainage} m" if chainage is not None else "across the site"
            )
        else:
            place = "across the site"
        severity = (
            "critical"
            if metrics.properties_newly_flooded > brief.max_new_flooded_properties
            else "warning"
        )
        count = metrics.properties_newly_flooded
        noun = "property" if count == 1 else "properties"
        out.append(
            Diagnostic(
                code="transfers_flooding",
                severity=severity,
                source="impacts",
                message=f"+{count} {noun} newly flooded {place}",
                location=location,
                value=float(count),
            )
        )

    # deeper_elsewhere.
    if metrics.deeper_area_m2 >= DEEPER_AREA_THRESHOLD_M2:
        land = ~site.channel & ~compiled.footprint
        deeper = (
            land
            & (h >= AFFECTED_DEPTH_M)
            & (hb >= AFFECTED_DEPTH_M)
            & ((h - hb) > DEEPER_THRESHOLD_M)
        )
        flat = np.flatnonzero(deeper.ravel())
        rows, cols = np.divmod(flat, grid.cols)
        cx = float(np.mean(grid.x0 + (cols + 0.5) * grid.dx))
        cy = float(np.mean(grid.y_top - (rows + 0.5) * grid.dx))
        chainage = _chainage(site, cx, cy)
        place = f"near ch {chainage} m" if chainage is not None else "on land"
        out.append(
            Diagnostic(
                code="deeper_elsewhere",
                severity="warning",
                source="impacts",
                message=f"Deeper water over {metrics.deeper_area_m2:,.0f} m² {place}",
                location=(cx, cy),
                value=float(metrics.deeper_area_m2),
            )
        )

    # downstream_rise.
    rise = metrics.downstream_stage_change_m
    limit = brief.max_downstream_rise_m
    if rise > limit:
        severity = "critical"
    elif rise > limit / 2.0:
        severity = "warning"
    else:
        severity = None
    if severity is not None:
        out.append(
            Diagnostic(
                code="downstream_rise",
                severity=severity,
                source="impacts",
                message=(
                    f"Raises the downstream level by {rise:.2f} m (limit {limit:.2f} m)"
                ),
                location=_downstream_edge_centre(site),
                value=float(rise),
            )
        )

    # over_budget.
    if metrics.cost_gbp > brief.budget_gbp:
        out.append(
            Diagnostic(
                code="over_budget",
                severity="critical",
                source="impacts",
                message=(
                    f"Cost £{metrics.cost_gbp:,.0f} exceeds the "
                    f"£{brief.budget_gbp:,.0f} budget"
                ),
                location=None,
                value=float(metrics.cost_gbp),
            )
        )

    # no_benefit.
    if metrics.properties_protected == 0:
        out.append(
            Diagnostic(
                code="no_benefit",
                severity="warning",
                source="impacts",
                message="Protects no properties in this event",
                location=None,
                value=None,
            )
        )

    # priority_unprotected: one per priority area with baseline flooded properties.
    names = _area_names(site)
    building_areas = [b.get("area_id") for b in site.buildings]
    for area_id in dict.fromkeys(brief.priority_areas):
        in_area = np.array([a == area_id for a in building_areas], dtype=bool)
        baseline_props = int(units[in_area & base.bld_flooded].sum())
        if baseline_props <= 0:
            continue
        protected_props = int(units[in_area & base.bld_flooded & ~state.flooded].sum())
        share = protected_props / baseline_props
        if share >= PRIORITY_PROTECTED_SHARE:
            continue
        members = np.flatnonzero(in_area & counted)
        if not members.size:
            members = np.flatnonzero(in_area & base.bld_flooded)
        centroid = centroids[members].mean(axis=0)
        name = names.get(area_id, area_id)
        out.append(
            Diagnostic(
                code="priority_unprotected",
                severity="warning",
                source="impacts",
                message=(
                    f"{name}: only {share * 100:.1f}% of {baseline_props} "
                    "at-risk properties are protected"
                ),
                location=(float(centroid[0]), float(centroid[1])),
                value=float(share),
            )
        )

    return out
