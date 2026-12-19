"""Tests for the Ironbridge site pack and config (SITES §6, P3-B1)."""

from __future__ import annotations

import json
import math
import shutil
from pathlib import Path

import numpy as np
import pytest
from pydantic import ValidationError
from shapely.geometry import shape
from typer.testing import CliRunner

from breakline.cli import app
from breakline.sites.build import site_boundaries
from breakline.sites.check import SiteCheckError, check_path
from breakline.sites.config_model import SiteConfig, load_config
from breakline.sites.sitepack import SITEPACKS_ROOT, load, load_path

runner = CliRunner()

ROOT = Path(__file__).resolve().parents[2]
PACK = SITEPACKS_ROOT / "ironbridge"
AREAS_PATH = ROOT / "breakline" / "sites" / "config" / "ironbridge_areas.geojson"
VALIDATION_PATH = ROOT / "bench" / "results" / "validation_ironbridge.json"
AREA_IDS = ["wharfage", "town_centre"]


def _read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


# ---------- committed pack (runs in CI without raw data) ----------


def test_committed_pack_passes_cli_check() -> None:
    result = runner.invoke(app, ["site", "check", "ironbridge"])

    assert result.exit_code == 0, result.output
    assert "ok ironbridge" in result.output
    assert "cells=56875" in result.output
    assert "channel=3.1%" in result.output
    assert "buildings=1002" in result.output
    assert "properties=1609" in result.output
    assert "areas=2" in result.output
    assert "events=2" in result.output
    assert "outline_cells=3443" in result.output


def test_pack_is_within_size_limit() -> None:
    size = sum(p.stat().st_size for p in PACK.rglob("*") if p.is_file())
    assert size <= 25 * 1024 * 1024, size


def test_ironbridge_config_matches_spec() -> None:
    cfg = load_config("ironbridge")
    assert cfg.site_id == "ironbridge"
    assert cfg.name == "Ironbridge"
    assert cfg.river == "River Severn"
    assert cfg.bbox == (366000, 302800, 368600, 304200)
    assert cfg.dx == 8
    assert cfg.render_dx == 2
    assert cfg.flow_axis == "WE"
    assert cfg.os_tile == "SJ"
    assert cfg.gauge.station_id == "2134"
    assert cfg.gauge.name == "Buildwas"
    assert (
        cfg.gauge.level_measure
        == "57e8d163-310e-4d4c-a0f2-86055cc91da0-level-i-900-m-qualified"
    )
    assert (
        cfg.gauge.flow_measure
        == "57e8d163-310e-4d4c-a0f2-86055cc91da0-flow-i-900-m3s-qualified"
    )
    assert cfg.gauge.xy is None
    assert cfg.gauge.level_datum_m_aod == 36.0
    assert cfg.channel.max_z == 38.5
    assert cfg.channel.keep == "largest_component"
    assert cfg.channel.bed_depth_m == 1.6
    assert cfg.boundaries.inflow_edge == "W"
    assert cfg.boundaries.outflow_edge == "E"
    assert cfg.boundaries.outflow_kind == "free"
    assert cfg.boundaries.outflow_pad_cells == 0
    assert cfg.manning_n == 0.035
    assert cfg.initial_slope == pytest.approx(5.96e-4)
    assert cfg.active_max_z == 45.0
    assert cfg.max_depth_m == 12.0
    assert cfg.dt_s == 0.35
    assert cfg.setbacks_m == [0, 16, 32, 64, 96]
    assert cfg.screen_hours == 6
    assert list(cfg.events) == ["nov2000", "feb2020"]
    assert list(cfg.events["nov2000"].search) == ["2000-10-28", "2000-11-12"]
    assert list(cfg.events["feb2020"].search) == ["2020-02-12", "2020-03-05"]
    assert cfg.default_event == "nov2000"
    assert [(a.label, a.uplift_pct) for a in cfg.climate_allowances] == [
        ("2050s central", 15),
        ("2050s higher central", 21),
        ("2050s upper end", 38),
        ("2080s central", 30),
        ("2080s higher central", 40),
        ("2080s upper end", 67),
    ]
    assert cfg.ea_crest_fallback_m_aod == 42.5
    assert cfg.ea_crest_overrides == {}
    assert cfg.ea_line_ids == {}


def test_pack_manifest_matches_config() -> None:
    pack = load("ironbridge")
    cfg = load_config("ironbridge")
    manifest = pack.manifest

    assert manifest.site_id == "ironbridge"
    assert manifest.grid.rows == 175
    assert manifest.grid.cols == 325
    assert manifest.grid.dx == 8
    assert manifest.grid.x0 == 366000
    assert manifest.grid.y_top == 304200
    assert manifest.render_grid.dx == 2
    assert manifest.default_event == "nov2000"
    assert manifest.validation_events == ["nov2000"]
    assert manifest.manning_n == cfg.manning_n
    assert manifest.initial_slope == pytest.approx(cfg.initial_slope)
    assert manifest.dt_s == cfg.dt_s
    assert manifest.active_max_z == cfg.active_max_z
    assert manifest.max_depth_m == cfg.max_depth_m
    assert manifest.gauge.station_id == "2134"
    assert manifest.gauge.xy == (364555.0, 304405.0)
    assert manifest.gauge.level_datum_m_aod == 36.0
    assert manifest.rating is not None
    assert manifest.rating.z0 == pytest.approx(35.578, abs=1e-3)


def test_free_outflow_boundary_carries_initial_slope() -> None:
    # SITES §6: the free edge uses free_slope = initial_slope. A free edge
    # without it passes no water (the engine reads free_slope 0).
    pack = load("ironbridge")
    manifest = pack.manifest
    inflows = [b for b in manifest.boundaries if b.kind == "inflow"]
    outflows = [b for b in manifest.boundaries if b.kind == "free"]
    assert [(b.edge, b.start, b.end) for b in inflows] == [("W", 42, 48)]
    assert [(b.edge, b.start, b.end) for b in outflows] == [("E", 135, 139)]
    assert all(b.free_slope is None for b in inflows)
    assert all(
        b.free_slope is not None
        and math.isclose(b.free_slope, manifest.initial_slope, rel_tol=1e-6)
        for b in outflows
    )


@pytest.mark.parametrize("free_slope", [None, 0.0, 0.00596])
def test_check_rejects_free_slope_not_initial_slope(
    tmp_path: Path, free_slope: float | None
) -> None:
    # SITES §6: free_slope = initial_slope (5.96e-4). 0.00596 is a 10x typo.
    target = tmp_path / "ironbridge"
    shutil.copytree(PACK, target)
    manifest_path = target / "manifest.json"
    manifest = _read_json(manifest_path)
    for boundary in manifest["boundaries"]:
        if boundary["kind"] == "free":
            boundary["free_slope"] = free_slope
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(SiteCheckError, match="must be positive and equal"):
        check_path(target)


@pytest.mark.parametrize("slope", [0.0, -0.000596])
def test_check_rejects_non_positive_slope_even_when_equal(
    tmp_path: Path, slope: float
) -> None:
    # The builder copies initial_slope into free_slope, so equality alone
    # passes a zero or negative pair; both make the nov2000 run unstable.
    target = tmp_path / "ironbridge"
    shutil.copytree(PACK, target)
    manifest_path = target / "manifest.json"
    manifest = _read_json(manifest_path)
    manifest["initial_slope"] = slope
    for boundary in manifest["boundaries"]:
        if boundary["kind"] == "free":
            boundary["free_slope"] = slope
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(SiteCheckError, match="must be positive and equal"):
        check_path(target)


@pytest.mark.parametrize("slope", [0.0, -0.000596, float("nan")])
def test_config_rejects_non_positive_initial_slope(slope: float) -> None:
    raw = load_config("ironbridge").model_dump(by_alias=True)
    raw["initial_slope"] = slope
    with pytest.raises(ValidationError, match="initial_slope"):
        SiteConfig.model_validate(raw)


def test_builder_wires_initial_slope_into_free_boundary() -> None:
    # Exercises the build step itself (not the committed manifest).
    cfg = load_config("ironbridge")
    boundaries = site_boundaries(cfg, load("ironbridge").channel)
    free = [b for b in boundaries if b.kind == "free"]
    assert [(b.edge, b.start, b.end) for b in free] == [("E", 135, 139)]
    assert all(b.free_slope == cfg.initial_slope for b in free)
    assert all(b.free_slope is None for b in boundaries if b.kind != "free")


def test_ironbridge_channel_and_banks() -> None:
    pack = load("ironbridge")
    channel = pack.channel
    assert channel.dtype == np.bool_
    assert 0.03 <= float(channel.mean()) <= 0.15
    assert int(channel.sum()) == 1779
    # The river enters on the W edge and leaves on the E edge, one run each.
    assert np.flatnonzero(channel[:, 0]).tolist() == list(range(42, 49))
    assert np.flatnonzero(channel[:, -1]).tolist() == list(range(135, 140))
    # WE flow: the left bank is the north (top) bank.
    left = pack.banks["left"]
    right = pack.banks["right"]
    assert left.coords[0][0] < left.coords[-1][0]
    assert right.coords[0][0] < right.coords[-1][0]
    assert (
        left.coords[len(left.coords) // 2][1] > right.coords[len(right.coords) // 2][1]
    )


def test_ironbridge_events() -> None:
    pack = load("ironbridge")
    assert set(pack.events) == {"nov2000", "feb2020"}
    nov = pack.events["nov2000"]
    feb = pack.events["feb2020"]
    assert nov.peak_utc == "2000-11-02T01:00:00Z"
    assert nov.peak_inflow_m3s == pytest.approx(638.889, abs=1e-3)
    assert max(nov.series.stage_ref_m) == pytest.approx(43.037, abs=1e-3)
    assert nov.has_outline is True
    assert feb.peak_utc == "2020-02-26T05:15:00Z"
    assert feb.peak_inflow_m3s == pytest.approx(652.759, abs=1e-3)
    assert max(feb.series.stage_ref_m) == pytest.approx(42.796, abs=1e-3)
    assert feb.has_outline is False
    assert "nov2000" in pack.outlines
    assert "feb2020" not in pack.outlines
    assert int(pack.outlines["nov2000"].sum()) == 3443


# ---------- areas (SITES §6) ----------


def _area_polygons() -> dict[str, object]:
    doc = _read_json(AREAS_PATH)
    return {f["properties"]["id"]: shape(f["geometry"]) for f in doc["features"]}


def test_ironbridge_areas_file_ids_and_epsg27700() -> None:
    features = _read_json(AREAS_PATH)["features"]
    assert [f["properties"]["id"] for f in features] == AREA_IDS
    assert [f["properties"]["name"] for f in features] == [
        "The Wharfage",
        "Town centre",
    ]
    polygons = _area_polygons()
    for area_id, polygon in polygons.items():
        assert polygon.geom_type == "Polygon"
        assert polygon.is_valid, area_id
        minx, miny, maxx, maxy = polygon.bounds
        assert 366000 <= minx and maxx <= 368600, area_id
        assert 302800 <= miny and maxy <= 304200, area_id
    overlap = polygons["wharfage"].intersection(polygons["town_centre"]).area
    assert overlap == pytest.approx(0.0, abs=1e-6)


def test_ironbridge_areas_in_committed_pack() -> None:
    pack = load_path(PACK)
    areas = {a.id: a for a in pack.manifest.areas}
    assert list(areas) == AREA_IDS
    assert areas["wharfage"].name == "The Wharfage"
    assert areas["town_centre"].name == "Town centre"
    assert areas["wharfage"].bank == "left"
    assert areas["town_centre"].bank == "left"
    assert (areas["wharfage"].building_count, areas["wharfage"].property_count) == (
        44,
        137,
    )
    assert (
        areas["town_centre"].building_count,
        areas["town_centre"].property_count,
    ) == (
        34,
        122,
    )
    for info in areas.values():
        assert 0.0 <= info.chainage_m[0] < info.chainage_m[1]

    for building, footprint in zip(
        pack.buildings, pack.building_geometries, strict=True
    ):
        centroid = footprint.centroid
        containing = [
            area_id
            for area_id, polygon in pack.area_geometries.items()
            if polygon.contains(centroid)
        ]
        assert len(containing) <= 1, (building["id"], containing)
        assert building["area_id"] == (containing[0] if containing else None), building[
            "id"
        ]


# ---------- validation (unvalidated second site) ----------


def test_ironbridge_validation_report() -> None:
    report = _read_json(VALIDATION_PATH)
    assert report["site_id"] == "ironbridge"
    assert report["primary_event"] == "nov2000"
    for window in ("full", "screen"):
        events = report["windows"][window]["events"]
        assert [item["event_id"] for item in events] == ["nov2000"]
        item = events[0]
        assert item["csi"] == pytest.approx(0.5165, abs=1e-3)
        assert item["hit_rate"] == pytest.approx(0.9165, abs=1e-3)
        assert item["false_alarm_ratio"] == pytest.approx(0.4580, abs=1e-3)
        assert item["bias"] == pytest.approx(1.6908, abs=1e-3)
        assert item["plane_csi"] == pytest.approx(0.5782, abs=1e-3)
        # Below the 0.60 validation threshold: the site stays unvalidated.
        assert item["csi"] < 0.60
    assert report["windows"]["full"]["events"][0]["mass_error_pct"] < 0.01
    assert (
        ROOT / "web" / "public" / "evidence" / "validation_ironbridge_nov2000.png"
    ).is_file()
