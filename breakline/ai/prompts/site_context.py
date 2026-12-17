"""Site context prompt from the site pack and the b-nothing run (AI §3)."""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np

from breakline.contracts import Bank, Brief, Event
from breakline.impacts.metrics import BaselineState
from breakline.schemes.geometry import dem_value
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
        _ea_defences(site),
        "\n".join(COST_LINES),
        f"Budget: £{brief.budget_gbp:,.0f}",
    )
    return "\n\n".join(sections)
