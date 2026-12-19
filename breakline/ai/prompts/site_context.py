"""Site context prompt from the site pack and the b-nothing run (AI §3)."""

from __future__ import annotations

import math
from collections.abc import Sequence
from functools import lru_cache

import numpy as np
from shapely.geometry import Point

from breakline.contracts import Bank, Brief, Event
from breakline.impacts.metrics import BaselineState
from breakline.schemes.compiler import (
    MAX_CHANNEL_FRACTION,
    MIN_LENGTH_CELLS,
    _rasterise_element,
)
from breakline.schemes.geometry import bank_segment, dem_value, offset_landward
from breakline.schemes.templates import TemplateLine, template_catalogue
from breakline.sites.sitepack import SitePack

BANK_TABLE_STEP_M = 50.0

COST_LINES = (
    "Unit costs (GBP 2025, screening estimate rounded to £10,000):",
    "wall: h < 1.2 m 2,200/m; 1.2-2.1 m 4,500/m; >= 2.1 m 5,540/m",
    "demountable: 4,200/m",
    "embankment: area = h*(3+3h) m2 per m; fill volume < 500 m3 291/m3; "
    "500-5,000 m3 146/m3; 5,000-15,000 m3 99/m3; > 15,000 m3 51/m3",
    "Constrained urban riverside factor: 6.0 when a building is within 50 m of the line.",
)


def _one_decimal(value: float | None) -> str:
    return "" if value is None else f"{value:.1f}"


def _profile_value(
    site: SitePack, bank: Bank, setback: int, chainage: float
) -> float | None:
    step = float(site.profiles.step_m)
    index = int(round(chainage / step))
    values = site.profiles.profiles[bank].get(str(setback), [])
    if 0 <= index < len(values):
        return values[index]
    return None


def _bank_table(site: SitePack, base: BaselineState) -> str:
    grid = site.manifest.grid
    wse = np.asarray(site.dem, dtype=np.float64) + np.asarray(
        base.h_max, dtype=np.float64
    )
    setbacks = list(site.manifest.setbacks_m)
    header = " | ".join(
        ["ch", *(f"ground@{s}" for s in setbacks), "peak WL (no scheme)"]
    )
    lines = ["Bank table (m AOD, every 50 m; blank = no data):"]
    for bank in ("left", "right"):
        line = site.banks.get(bank)
        if line is None:
            continue
        lines.append(f"{bank}: {header}")
        chainage = 0.0
        while chainage < line.length - 1e-9:
            point = line.interpolate(chainage)
            ground = [
                _one_decimal(_profile_value(site, bank, setback, chainage))
                for setback in setbacks
            ]
            peak = _one_decimal(dem_value(wse, grid, point.x, point.y))
            lines.append(" | ".join([f"{chainage:.0f}", *ground, peak]))
            chainage += BANK_TABLE_STEP_M
    return "\n".join(lines)


def _clear_ranges(
    site: SitePack, bank: Bank, setback: int, kind: str, occupied: np.ndarray
) -> list[tuple[int, int]]:
    """Sample whole main lines, retaining only checked endpoint pairs."""
    grid = site.manifest.grid
    bank_limit = next(b.length_m for b in site.manifest.banks if b.bank == bank)
    end = math.floor(min(site.banks[bank].length, bank_limit))
    step = math.ceil(grid.dx)
    minimum = math.ceil(MIN_LENGTH_CELLS * grid.dx)

    def clear(lo: int, hi: int) -> bool:
        segment = bank_segment(site, bank, lo, hi)
        try:
            line = offset_landward(segment, bank, setback)
        except ValueError:
            return False
        footprint = _rasterise_element(line, kind, grid)
        total = np.count_nonzero(footprint)
        if (
            not total
            or np.count_nonzero(footprint & site.channel) / total
            > MAX_CHANNEL_FRACTION + 1e-12
        ):
            return False
        return not (footprint & occupied & ~site.channel).any()

    ranges = []
    lo = 0
    while lo + minimum <= end:
        hi = lo + minimum
        if not clear(lo, hi):
            lo += step
            continue
        # Grow quickly on long clear reaches, then refine the last extension.
        # Offsetting a curve can change its ends, so check the whole candidate
        # each time. Only the exact pair we advertise has been checked.
        stride = step
        while hi < end:
            candidate = min(hi + stride, end)
            if not clear(lo, candidate):
                break
            hi = candidate
            stride *= 2
        while hi < end and stride > step:
            stride //= 2
            candidate = min(hi + stride, end)
            if clear(lo, candidate):
                hi = candidate
        ranges.append((lo, hi))
        lo = hi
    return ranges


@lru_cache(maxsize=2)
def _building_ranges(site: SitePack) -> str:
    """Reuse the static, geometry-only table across strategists and rounds."""
    occupied = np.zeros_like(site.channel, dtype=bool)
    occupied.flat[site.building_cells.bld_cells] = True
    lines = [
        "Sampled building-free main-line chainage pairs (m). Bank setback | wall/demountable | embankment. "
        "Prefer exact listed pairs near flooded areas; do not mix endpoints or bridge gaps. "
        "Recheck changed endpoints and crest-dependent tie-ins. The compiler has the final say."
    ]
    for bank in ("left", "right"):
        if bank not in site.banks:
            continue
        for setback in site.manifest.setbacks_m:
            row = [f"{bank} {setback}"]
            for kind in ("wall", "embankment"):
                spans = _clear_ranges(site, bank, setback, kind, occupied)
                row.append(",".join(f"{lo}-{hi}" for lo, hi in spans) or "none")
            lines.append(" | ".join(row))
    return "\n".join(lines)


def _flooded_by_area(site: SitePack, base: BaselineState) -> dict[str, int]:
    flooded: dict[str, int] = {}
    for building, is_flooded in zip(site.buildings, base.bld_flooded, strict=True):
        area_id = building.get("area_id")
        if is_flooded and area_id:
            flooded[area_id] = flooded.get(area_id, 0) + int(building.get("units", 0))
    return flooded


def _areas(site: SitePack, base: BaselineState) -> str:
    flooded = _flooded_by_area(site, base)
    lines = [
        "Areas (id | name | bank | chainage m | properties | flooded with no scheme):"
    ]
    for area in site.manifest.areas:
        lo, hi = area.chainage_m
        lines.append(
            f"{area.id} | {area.name} | {area.bank} | {lo:.0f}–{hi:.0f} | "
            f"{area.property_count} | {flooded.get(area.id, 0)}"
        )
    return "\n".join(lines)


def _ea_defences(site: SitePack) -> str:
    if not site.defences_ea:
        return "Existing EA defences: none."
    lines = [
        "Existing EA defences (context only; kind | bank | crest m AOD | length m):"
    ]
    entries = sorted(site.defences_ea, key=lambda entry: str(entry.get("asset_id", "")))
    for entry in entries:
        geometry = entry["geometry"]
        centroid = geometry.centroid
        bank = min(
            ("left", "right"), key=lambda name: site.banks[name].distance(centroid)
        )
        lines.append(
            f"{entry['kind']} | {bank} | {float(entry['crest_m_aod']):.1f} | "
            f"{float(geometry.length):.0f}"
        )
    return "\n".join(lines)


def _template_location(site: SitePack, template: TemplateLine) -> str:
    if not site.banks:
        centroid = template.line.centroid
        return f"({centroid.x:.0f}, {centroid.y:.0f}) m"
    centroid = template.line.centroid
    bank = min(site.banks, key=lambda name: site.banks[name].distance(centroid))
    bank_line = site.banks[bank]
    chainages: list[float] = []
    for asset in template.assets:
        geometry = asset["geometry"]
        for part in getattr(geometry, "geoms", (geometry,)):
            for x, y in part.coords:
                chainages.append(float(bank_line.project(Point(x, y))))
    if not chainages:
        return bank
    return f"{bank} ch {min(chainages):.0f}–{max(chainages):.0f}"


@lru_cache(maxsize=2)
def _templates(site: SitePack) -> str:
    """Render the site's trusted EA defence-line template catalogue (AI §3)."""
    catalogue = template_catalogue(site)
    if not catalogue:
        return "EA defence-line templates: none."
    lines = [
        "EA defence-line templates (template_id | bank ch | constituents: kind base crest m AOD (length m) | total length m):"
    ]
    for template_id in sorted(catalogue):
        template = catalogue[template_id]
        location = _template_location(site, template)
        constituents = "; ".join(
            f"{asset['kind']} {float(asset['crest_m_aod']):.1f} m "
            f"({float(asset['geometry'].length):.0f} m)"
            for asset in template.assets
        )
        lines.append(
            f"{template.template_id} | {location} | {constituents} | "
            f"{template.length_m:.0f}"
        )
    lines.append(
        "Templates preserve each constituent's base crest plus a common raise of "
        "0.0–0.5 m in 0.1 m increments. Each template counts as one element and "
        "full construction cost applies, including at 0.0 m raise. Propose a template "
        "with template_id and crest_raise_m only; never provide template coordinates."
    )
    return "\n".join(lines)


def site_context(
    site: SitePack, event: Event, base: BaselineState, brief: Brief
) -> str:
    """Render the site context block (identical across the four calls in a round)."""
    manifest = site.manifest
    banks = ", ".join(f"{info.bank} {info.length_m:.0f} m" for info in manifest.banks)
    setbacks = ", ".join(str(value) for value in manifest.setbacks_m)
    header = (
        f"SITE CONTEXT: {manifest.name} ({manifest.site_id}), {manifest.river}, "
        f"event {event.event_id}.\n"
        f"Banks: {banks}. Allowed setbacks (m): {setbacks}."
    )
    sections: Sequence[str] = (
        header,
        _bank_table(site, base),
        _areas(site, base),
        _building_ranges(site),
        _ea_defences(site),
        _templates(site),
        "\n".join(COST_LINES),
        f"Budget: £{brief.budget_gbp:,.0f}",
    )
    return "\n\n".join(sections)
