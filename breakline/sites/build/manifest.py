"""Generic manifest step (SITES §4.13)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import numpy as np

from breakline.contracts import (
    AreaInfo,
    BankInfo,
    ClimateAllowance,
    EdgeBoundary,
    GaugeInfo,
    GridSpec,
    RatingCurve,
    SiteManifest,
)


def _edge_vector(channel: np.ndarray, edge: str) -> np.ndarray:
    if edge == "N":
        return channel[0, :].astype(bool)
    if edge == "S":
        return channel[-1, :].astype(bool)
    if edge == "W":
        return channel[:, 0].astype(bool)
    if edge == "E":
        return channel[:, -1].astype(bool)
    raise ValueError(f"unknown edge: {edge}")


def _runs(mask: np.ndarray) -> list[tuple[int, int]]:
    runs: list[tuple[int, int]] = []
    start: int | None = None
    for index, value in enumerate(mask.tolist()):
        if value and start is None:
            start = index
        elif not value and start is not None:
            runs.append((start, index - 1))
            start = None
    if start is not None:
        runs.append((start, len(mask) - 1))
    return runs


def compute_boundaries(
    channel: np.ndarray,
    *,
    flow_axis: str,
    inflow_edge: str,
    outflow_edge: str,
    outflow_kind: str,
    outflow_pad_cells: int = 0,
    free_slope: float | None = None,
) -> list[EdgeBoundary]:
    """Build the edge boundaries from the channel mask (SITES §4.13).

    Inflow spans the channel cells on the inflow edge (no padding). Outflow
    spans the channel cells on the outflow edge widened by ``outflow_pad_cells``
    on each side, clipped to the grid. Each contiguous run is one entry.
    """
    valid_edges = {"NS": {"N", "S"}, "WE": {"W", "E"}}.get(flow_axis)
    if valid_edges is None:
        raise ValueError(f"unknown flow_axis: {flow_axis}")
    if inflow_edge not in valid_edges or outflow_edge not in valid_edges:
        raise ValueError(
            f"edges {inflow_edge}/{outflow_edge} do not match flow_axis {flow_axis}"
        )
    if outflow_kind not in ("stage", "free"):
        raise ValueError(f"unknown outflow_kind: {outflow_kind}")
    if outflow_pad_cells < 0:
        raise ValueError("outflow_pad_cells must be non-negative")

    boundaries: list[EdgeBoundary] = []
    inflow_mask = _edge_vector(channel, inflow_edge)
    for start, end in _runs(inflow_mask):
        boundaries.append(
            EdgeBoundary(edge=inflow_edge, start=start, end=end, kind="inflow")
        )

    outflow_mask = _edge_vector(channel, outflow_edge)
    if outflow_pad_cells:
        padded = outflow_mask.copy()
        for shift in range(1, outflow_pad_cells + 1):
            padded[shift:] |= outflow_mask[:-shift]
            padded[:-shift] |= outflow_mask[shift:]
        outflow_mask = padded
    slope = free_slope if outflow_kind == "free" else None
    for start, end in _runs(outflow_mask):
        boundaries.append(
            EdgeBoundary(
                edge=outflow_edge,
                start=start,
                end=end,
                kind=outflow_kind,
                free_slope=slope,
            )
        )
    return boundaries


def build_manifest(
    *,
    site_id: str,
    name: str,
    river: str,
    grid: GridSpec,
    render_grid: GridSpec,
    boundaries: list[EdgeBoundary],
    manning_n: float,
    bed_depth_m: float,
    initial_slope: float,
    active_max_z: float,
    max_depth_m: float,
    dt_s: float,
    rating: RatingCurve | None,
    gauge: GaugeInfo,
    climate_allowances: list[ClimateAllowance],
    banks: list[BankInfo],
    setbacks_m: list[int],
    areas: list[AreaInfo],
    events: list[str],
    validation_events: list[str],
    default_event: str,
    building_count: int,
    property_count: int,
    attribution: list[str],
    limitations: list[str],
    built_utc: str | None = None,
) -> SiteManifest:
    """Assemble and validate a SiteManifest (SITES §4.13)."""
    if built_utc is None:
        built_utc = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    return SiteManifest(
        site_id=site_id,
        name=name,
        river=river,
        grid=grid,
        render_grid=render_grid,
        boundaries=boundaries,
        manning_n=manning_n,
        bed_depth_m=bed_depth_m,
        initial_slope=initial_slope,
        active_max_z=active_max_z,
        max_depth_m=max_depth_m,
        dt_s=dt_s,
        rating=rating,
        gauge=gauge,
        climate_allowances=climate_allowances,
        banks=banks,
        setbacks_m=setbacks_m,
        areas=areas,
        events=events,
        validation_events=validation_events,
        default_event=default_event,
        building_count=building_count,
        property_count=property_count,
        attribution=attribution,
        limitations=limitations,
        built_utc=built_utc,
    )


def write_manifest(out_dir: Path, manifest: SiteManifest) -> Path:
    """Write manifest.json into the site pack directory."""
    path = Path(out_dir) / "manifest.json"
    path.write_text(
        json.dumps(manifest.model_dump(mode="json"), indent=2) + "\n",
        encoding="utf-8",
    )
    return path
