"""Tests for the Bewdley site pack and build steps (SITES §4, §8, P1-B1)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from shapely.geometry import LineString, box, shape
from shapely.ops import substring
from typer.testing import CliRunner

from breakline.cli import app
from breakline.contracts import BankProfiles, GridSpec, SiteManifest
from breakline.sites.build import (
    banks,
    channel,
    chan_dist,
    defences,
    dem,
    events,
    outlines,
    rating,
)
from breakline.sites.build.areas import build_areas
from breakline.sites.check import check_path
from breakline.sites.config_model import load_config
from breakline.sites.sitepack import SITEPACKS_ROOT, load_path

runner = CliRunner()

ROOT = Path(__file__).resolve().parents[2]
PACK = SITEPACKS_ROOT / "bewdley"
REFERENCE = ROOT / "tests" / "reference"
RAW = ROOT / "data" / "raw" / "bewdley"
BEWDLEY_CFG = ROOT / "breakline" / "sites" / "config" / "bewdley.yaml"
AREAS_PATH = ROOT / "breakline" / "sites" / "config" / "bewdley_areas.geojson"
AREA_IDS = ["severnside_north", "severnside_south", "beales_corner", "load_street"]
AREA_BANKS = {
    "severnside_north": "right",
    "severnside_south": "right",
    "beales_corner": "left",
    "load_street": "right",
}


def _read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


# ---------- committed pack (runs in CI without raw data) ----------


def test_committed_pack_passes_cli_check() -> None:
    result = runner.invoke(app, ["site", "check", "bewdley"])

    assert result.exit_code == 0, result.output
    assert "ok bewdley" in result.output
    assert "cells=28160" in result.output
    assert "buildings=" in result.output
    assert "events=3" in result.output


def test_pack_is_within_size_limit() -> None:
    size = sum(p.stat().st_size for p in PACK.rglob("*") if p.is_file())
    assert size <= 25 * 1024 * 1024, size


def test_bewdley_parity_with_spike() -> None:
    pack = load_path(PACK)
    spike_dem = np.load(REFERENCE / "bewdley_spike_dem.npy")
    spike_channel = np.load(REFERENCE / "bewdley_spike_channel.npy")

    assert pack.manifest.grid.rows == 160
    assert pack.manifest.grid.cols == 176
    assert pack.dem.shape == (160, 176)
    assert pack.dem.dtype == np.float32
    assert np.max(np.abs(pack.dem.astype(np.float64) - spike_dem)) <= 1e-4
    assert pack.channel.shape == (160, 176)
    intersection = int((pack.channel & spike_channel).sum())
    union = int((pack.channel | spike_channel).sum())
    iou = intersection / union
    assert iou >= 0.99, iou
    assert int(pack.channel.sum()) == int(spike_channel.sum()) == 1191


def test_bank_orientation() -> None:
    pack = load_path(PACK)
    left = pack.banks["left"]
    right = pack.banks["right"]

    # NS flow: both banks run downstream (north -> south, y decreasing).
    for line in (left, right):
        assert isinstance(line, LineString)
        assert line.coords[0][1] > line.coords[-1][1]
    # Left bank is east (larger x) of the right bank along the reach.
    for ch in (100.0, 400.0, 800.0, 1100.0):
        lx = left.interpolate(ch).x
        rx = right.interpolate(ch).x
        assert lx > rx, (ch, lx, rx)


def test_chainage_round_trip() -> None:
    pack = load_path(PACK)
    for line in pack.banks.values():
        for a, b in ((0.0, 100.0), (150.0, 400.0), (600.0, 900.0)):
            segment = substring(line, a, b)
            assert segment.length == pytest.approx(b - a, abs=1.0)


def test_buildings_and_properties_thresholds() -> None:
    pack = load_path(PACK)
    # SITES §8 (corrected to the real grid-bbox counts, PROGRESS Decisions).
    assert len(pack.buildings) >= 500
    assert sum(int(b["units"]) for b in pack.buildings) >= 1000
    assert pack.manifest.building_count == len(pack.buildings)
    assert pack.manifest.property_count == sum(int(b["units"]) for b in pack.buildings)


def test_outlines_present_for_validation_events() -> None:
    pack = load_path(PACK)
    nov = pack.events["nov2000"]
    oct_ = pack.events["oct1998"]
    feb = pack.events["feb2020"]

    assert nov.has_outline and oct_.has_outline
    assert not feb.has_outline
    assert set(pack.manifest.validation_events) == {"nov2000", "oct1998"}
    assert int(pack.outlines["nov2000"].sum()) > 0
    assert int(pack.outlines["oct1998"].sum()) > 0
    assert pack.outlines["nov2000"].shape == (160, 176)
    assert pack.outlines["nov2000"].dtype == np.bool_


def test_event_series_values_from_real_data() -> None:
    pack = load_path(PACK)
    nov = pack.events["nov2000"]
    assert nov.peak_utc == "2000-11-02T11:00:00Z"
    assert nov.peak_inflow_m3s == pytest.approx(506.16, abs=1e-3)
    assert nov.start_utc == "2000-10-31T22:00:00Z"  # peak - 37 h
    t = np.asarray(nov.series.t_s)
    assert t[0] == 0.0
    assert t[-1] == 49 * 3600.0
    assert len(t) == 197
    assert np.allclose(np.diff(t), 900.0)
    # Screen window: peak - 5 h .. peak + 1 h; full: peak - 36 h .. peak + 12 h.
    # t_s starts 1 h before the full window (peak - 37 h).
    assert nov.screen_window.start_s == 32 * 3600.0
    assert nov.screen_window.end_s == 38 * 3600.0
    assert nov.full_window.start_s == 3600.0
    assert nov.full_window.end_s == 49 * 3600.0
    stage = np.asarray(nov.series.stage_ref_m)
    inflow = np.asarray(nov.series.inflow_m3s)
    peak_index = int(np.argmax(inflow))
    assert inflow[peak_index] == pytest.approx(506.16, abs=1e-3)
    assert stage[peak_index] == pytest.approx(5.563 + 17.0, abs=1e-3)
    assert nov.series.stage_down_m is not None
    down = np.asarray(nov.series.stage_down_m)
    assert down[peak_index] == pytest.approx(
        stage[peak_index] - 4.03e-4 * 791.0, abs=2e-3
    )
    assert "flow-i-900-m3s-qualified" in nov.source
    assert "level-i-900-m-qualified" in nov.source


def test_feb2020_event() -> None:
    pack = load_path(PACK)
    feb = pack.events["feb2020"]
    assert feb.peak_utc == "2020-02-26T15:00:00Z"
    assert feb.peak_inflow_m3s == pytest.approx(522.676, abs=1e-3)


def test_manifest_values() -> None:
    manifest = SiteManifest.model_validate(_read_json(PACK / "manifest.json"))
    assert manifest.grid.rows == 160 and manifest.grid.cols == 176
    assert manifest.grid.dx == 8.0
    assert manifest.grid.x0 == 377550.0 and manifest.grid.y_top == 276650.0
    assert manifest.render_grid.dx == 2.0
    assert manifest.render_grid.rows == 640 and manifest.render_grid.cols == 704
    assert manifest.gauge.station_id == "2001"
    assert manifest.gauge.xy == (378235.0, 276165.0)
    assert manifest.gauge.level_datum_m_aod == 17.0
    assert manifest.setbacks_m == [0, 16, 32, 64, 96]
    assert manifest.bed_depth_m == 1.6
    assert manifest.manning_n == 0.035
    assert manifest.initial_slope == pytest.approx(4.03e-4)
    assert manifest.events == ["nov2000", "oct1998", "feb2020"]
    assert manifest.default_event == "nov2000"
    assert manifest.rating is not None
    assert len(manifest.climate_allowances) == 5
    assert manifest.attribution
    inflow = [b for b in manifest.boundaries if b.kind == "inflow"]
    outflow = [b for b in manifest.boundaries if b.kind == "stage"]
    assert inflow and all(b.edge == "N" for b in inflow)
    assert outflow and all(b.edge == "S" for b in outflow)


def test_defences_in_pack() -> None:
    pack = load_path(PACK)
    by_id = {str(d["asset_id"]): d for d in pack.defences_ea}
    # 17 assets in the bbox with a kept asset_sub_type.
    assert len(by_id) == 17
    assert by_id["164677"]["kind"] == "wall"
    assert by_id["164677"]["crest_m_aod"] == pytest.approx(23.3)
    assert by_id["164677"]["crest_source"] == "override"
    assert by_id["164677"]["built"] == "2007"
    assert by_id["77860"]["kind"] == "demountable"
    assert by_id["77860"]["crest_m_aod"] == pytest.approx(23.3)
    assert by_id["77860"]["crest_source"] == "effective"
    assert by_id["793195"]["kind"] == "wall"  # Flood Gate counts as wall
    assert by_id["793195"]["crest_source"] == "fallback"
    assert by_id["793195"]["crest_m_aod"] == pytest.approx(22.9)
    # Kept geometries are EPSG:27700 lines inside/near the bbox.
    for d in pack.defences_ea:
        assert d["geometry"].bounds[0] > 370000


def test_bank_profiles_in_pack() -> None:
    profiles = BankProfiles.model_validate(_read_json(PACK / "bank_profiles.json"))
    manifest = SiteManifest.model_validate(_read_json(PACK / "manifest.json"))
    assert profiles.step_m == 25.0
    for info in manifest.banks:
        values = profiles.profiles[info.bank]
        assert set(values) == {"0", "16", "32", "64", "96"}
        expected = len(np.arange(0.0, info.length_m, 25.0))
        for series in values.values():
            assert len(series) == expected
        # At least some floodplain ground values exist.
        assert any(v is not None for v in values["16"])


def test_bank_profiles_sample_pre_bed_lowering_dem() -> None:
    """SITES §4.5: profile values come from the 8 m DEM before bed lowering.

    Setback-0 points sit on the outer face of channel cells, so the bilinear
    stencil is half channel cell: sampling the lowered bed biased every
    setback-0 value low (by up to 0.96 m in the first pack).
    """
    from breakline.sites.build.profiles import sample_ground

    pack = load_path(PACK)
    manifest = pack.manifest
    dem_pre = pack.dem.astype(np.float64) + manifest.bed_depth_m * pack.channel
    for info in manifest.banks:
        line = pack.banks[info.bank]
        values = pack.profiles.profiles[info.bank]["0"]
        checked = 0
        for index, value in enumerate(values):
            if value is None:
                continue
            chainage = 25.0 * index
            if chainage >= line.length:
                x, y = line.coords[-1]
            else:
                x, y = substring(line, 0.0, chainage).coords[-1]
            expected = sample_ground(dem_pre, pack.channel, manifest.grid, x, y)
            assert expected is not None
            assert value == pytest.approx(expected, abs=2e-3)
            checked += 1
        assert checked >= 20  # the series is real data, not all-null


def test_bank_profiles_follow_compiler_points() -> None:
    """SITES §4.5 / ENGINE §6 step 3: the point at chainage ``ch`` and setback
    ``s`` is the start of ``offset(substring(bank, ch, ...), s)``, the point the
    compiler uses for an element starting at ``ch``; chainage is measured along
    the bank, not along the offset curve."""
    from breakline.schemes.geometry import offset_landward
    from breakline.sites.build.profiles import sample_ground

    pack = load_path(PACK)
    manifest = pack.manifest
    step = pack.profiles.step_m
    dem_pre = pack.dem.astype(np.float64) + manifest.bed_depth_m * pack.channel
    checked = 0
    for info in manifest.banks:
        line = pack.banks[info.bank]
        for setback in manifest.setbacks_m:
            values = pack.profiles.profiles[info.bank][str(setback)]
            for index, value in enumerate(values):
                chainage = step * index
                segment = substring(line, chainage, min(chainage + step, line.length))
                x, y = offset_landward(segment, info.bank, setback).coords[0]
                expected = sample_ground(dem_pre, pack.channel, manifest.grid, x, y)
                if expected is None:
                    assert value is None, (info.bank, setback, chainage)
                    continue
                assert value == pytest.approx(expected, abs=2e-3), (
                    info.bank,
                    setback,
                    chainage,
                )
                checked += 1
    assert checked >= 400

    # Cross-review value: left bank, ch 1,425 m, setback 96 m. The ground at the
    # compiler's point is 23.120 m; the first pack stored 24.291 m, sampled
    # about 75 m downstream along the offset curve.
    assert pack.profiles.profiles["left"]["96"][57] == pytest.approx(23.120, abs=1e-3)


def test_committed_building_cells_rasterise_each_footprint() -> None:
    """SITES §4.6: each footprint is rasterised on its own (all_touched), so a
    cell touched by two buildings belongs to both; channel cells are dropped and
    a building with no cell left gets one nearest non-channel cell."""
    from rasterio.features import rasterize
    from rasterio.transform import from_origin

    pack = load_path(PACK)
    grid = pack.manifest.grid
    transform = from_origin(grid.x0, grid.y_top, grid.dx, grid.dx)
    channel = pack.channel.ravel()
    cells = pack.building_cells
    shared = np.zeros(grid.rows * grid.cols, dtype=np.int32)
    for index, footprint in enumerate(pack.building_geometries):
        own = rasterize(
            [(footprint, 1)],
            out_shape=(grid.rows, grid.cols),
            transform=transform,
            fill=0,
            all_touched=True,
            dtype="uint8",
        ).ravel()
        expected = np.flatnonzero(own & ~channel)
        stored = cells.bld_cells[cells.bld_ptr[index] : cells.bld_ptr[index + 1]]
        if len(expected):
            assert stored.tolist() == expected.tolist(), index
            shared[expected] += 1
        else:
            assert len(stored) == 1 and not channel[stored[0]], index
    # Real overlap exists in Bewdley, so the rule matters for this pack.
    assert int((shared > 1).sum()) > 0

    web = _read_json(PACK / "web" / "buildings.geojson")["features"]
    for index, feat in enumerate(web):
        stored = cells.bld_cells[cells.bld_ptr[index] : cells.bld_ptr[index + 1]]
        assert feat["properties"]["cells"] == stored.tolist(), index


# ---------- rating fit ----------


def test_rating_fit_recovers_known_curve() -> None:
    q = np.linspace(5.0, 500.0, 400)
    stage = 16.2 + 0.21 * q**0.58
    curve, rmse = rating.fit_rating(list(zip(q.tolist(), stage.tolist())))
    # z0 is grid-searched in 0.05 m steps, so it lands within one step of 16.2.
    assert curve.z0 == pytest.approx(16.2, abs=0.051)
    assert curve.a == pytest.approx(0.21, rel=0.06)
    assert curve.b == pytest.approx(0.58, abs=0.03)
    assert rmse < 0.01


@pytest.mark.skipif(not RAW.is_dir(), reason="raw Bewdley data not downloaded")
def test_bewdley_rating_rmse() -> None:
    cfg = load_config("bewdley")
    pairs = events.collect_q_stage_pairs(cfg, RAW)
    curve, rmse = rating.fit_rating(pairs)
    assert rmse <= 0.15, rmse
    manifest = SiteManifest.model_validate(_read_json(PACK / "manifest.json"))
    assert manifest.rating is not None
    assert manifest.rating.z0 == pytest.approx(curve.z0, abs=0.051)
    assert manifest.rating.a == pytest.approx(curve.a, rel=1e-6)
    assert manifest.rating.b == pytest.approx(curve.b, rel=1e-6)


# ---------- step-level edge cases ----------


def test_fill_nans_nearest_valid_and_fraction_limit() -> None:
    arr = np.array([[1.0, np.nan, np.nan], [2.0, np.nan, 5.0]], dtype=np.float32)
    filled, count = dem.fill_nans(arr, max_fraction=0.5)
    assert count == 3
    assert np.isfinite(filled).all()
    assert filled[0, 1] == pytest.approx(1.0)
    assert filled[0, 2] == pytest.approx(5.0)
    assert filled[1, 1] in (2.0, 5.0)  # equidistant neighbours

    mostly_nan = np.full((10, 10), np.nan, dtype=np.float32)
    mostly_nan[0, 0] = 1.0
    with pytest.raises(ValueError):
        dem.fill_nans(mostly_nan)


def test_read_dtm_masks_nodata_before_block_mean(tmp_path: Path) -> None:
    """SITES §4.1: a NoData pixel is a void, filled from its nearest valid
    neighbour, not a −9999 value averaged into the 8 m cell."""
    import rasterio
    import yaml
    from rasterio.transform import from_origin

    from breakline.sites.config_model import SiteConfig

    raw = yaml.safe_load(BEWDLEY_CFG.read_text())
    raw["bbox"] = [1000.0, 2000.0, 1016.0, 2016.0]
    cfg = SiteConfig.model_validate(raw)
    data = np.full((16, 16), 25.0, dtype=np.float32)
    data[3, 5] = -9999.0
    path = tmp_path / "lidar.tif"
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        height=16,
        width=16,
        count=1,
        dtype="float32",
        crs="EPSG:27700",
        transform=from_origin(1000.0, 2016.0, 1.0, 1.0),
        nodata=-9999.0,
    ) as ds:
        ds.write(data, 1)

    dtm, _ = dem.read_dtm(path, cfg)
    assert np.isnan(dtm[3, 5])
    assert int(np.isnan(dtm).sum()) == 1

    result = dem.build_dem(path, cfg)
    assert result.nan_count == 1
    assert result.dem.shape == (2, 2)
    assert np.all(result.dem == 25.0)
    assert np.all(result.render_dem == 25.0)


def test_rasterise_cells_keeps_cells_shared_by_two_buildings() -> None:
    """SITES §4.6: each footprint is rasterised on its own, so a cell touched by
    two buildings is linked to both."""
    from breakline.sites.build.buildings import _rasterise_cells

    grid = GridSpec(x0=0.0, y_top=32.0, dx=8.0, rows=4, cols=4)
    channel = np.zeros((4, 4), dtype=bool)
    first = box(1.0, 17.0, 7.0, 31.0)  # column 0, rows 0-1 -> cells 0, 4
    second = box(2.0, 26.0, 14.0, 30.0)  # row 0, columns 0-1 -> cells 0, 1
    building_ids, cell_ids = _rasterise_cells([first, second], channel, grid)
    assert list(zip(building_ids.tolist(), cell_ids.tolist(), strict=True)) == [
        (0, 0),
        (0, 4),
        (1, 0),
        (1, 1),
    ]


def test_bank_profiles_measure_chainage_along_the_bank() -> None:
    """SITES §4.5 / ENGINE §6 step 3: substring first, then offset.

    Bank: south from (0, 200) to (0, 100), then east to (100, 100); the left
    bank's land is to the east, then north (the inside of the bend). On a DEM
    z = 10 + 0.01·x (exact under bilinear sampling), the 20 m setback point at
    chainage 150 is (50, 120), z = 10.5; at chainage 100 (the corner) the
    element runs east, so the point is (0, 120), z = 10.0.
    """
    from breakline.sites.build.bank_profiles import build_bank_profiles

    grid = GridSpec(x0=-40.0, y_top=240.0, dx=8.0, rows=40, cols=40)
    x_centres = grid.x0 + (np.arange(grid.cols) + 0.5) * grid.dx
    dem_arr = np.tile(10.0 + 0.01 * x_centres, (grid.rows, 1)).astype(np.float32)
    channel = np.zeros((grid.rows, grid.cols), dtype=bool)
    bend = LineString([(0.0, 200.0), (0.0, 100.0), (100.0, 100.0)])
    straight = LineString([(-20.0, 200.0), (-20.0, 0.0)])
    profiles = build_bank_profiles(
        dem_arr,
        channel,
        grid,
        {"left": bend, "right": straight},
        [0, 20],
        step_m=50.0,
    )
    left = profiles.profiles["left"]
    assert left["0"] == pytest.approx([10.0, 10.0, 10.0, 10.5], abs=1e-6)
    assert left["20"] == pytest.approx([10.2, 10.2, 10.0, 10.5], abs=1e-6)


def test_bank_profile_empty_offset_is_null() -> None:
    """SITES §4.5 / ENGINE §6 step 3: a short bank substring whose landward
    offset is empty gives ``null`` for that point, as the compiler rejects such
    an element with ``bad_setback``; neighbouring samples stay valid."""
    from breakline.sites.build.bank_profiles import build_bank_profiles

    pack = load_path(PACK)
    grid = pack.manifest.grid
    channel = np.zeros((grid.rows, grid.cols), dtype=bool)
    channel[:11, 40:50] = True
    channel[11:, 42:52] = True
    traced = banks.trace_banks(channel, grid, "NS")
    dem = np.full((grid.rows, grid.cols), 20.0, dtype=np.float32)
    profiles = build_bank_profiles(dem, channel, grid, traced, [96], step_m=25.0)
    left = profiles.profiles["left"]["96"]
    # ch 50 m (index 2) has no offset at setback 96 m.
    assert left[2] is None
    assert left[1] is not None and left[3] is not None
    assert left[:2] == [20.0, 20.0]
    assert all(value is not None for value in left[3:])


def test_build_event_peak_inflow_is_flow_at_peak_in_search(tmp_path: Path) -> None:
    """SITES §4.8: peak_utc is the maximum flow inside ``search``; the event's
    peak_inflow_m3s is the flow at that time, even when the full window holds
    a higher flow just after the search window."""
    cfg = load_config("bewdley")
    search_end = datetime(2000, 11, 13, tzinfo=UTC)  # end of search day 12 Nov
    peak = search_end - timedelta(hours=4)
    start = peak - timedelta(hours=40)
    times = [start + timedelta(minutes=15 * i) for i in range(4 * 60)]
    spike = search_end + timedelta(hours=1)

    def flow_at(t: datetime) -> float:
        if t == peak:
            return 300.0
        if t == spike:
            return 400.0
        return 100.0

    def items(fn) -> dict:
        return {
            "items": [
                {"dateTime": t.strftime("%Y-%m-%dT%H:%M:%SZ"), "value": fn(t)}
                for t in times
            ]
        }

    (tmp_path / "hydrology_nov2000_flow.json").write_text(json.dumps(items(flow_at)))
    (tmp_path / "hydrology_nov2000_level.json").write_text(
        json.dumps(items(lambda t: 2.0))
    )
    event, suspect = events.build_event(cfg, tmp_path, "nov2000", outflow_dist=791.0)
    assert suspect == 0
    assert event.peak_utc == peak.strftime("%Y-%m-%dT%H:%M:%SZ")
    assert event.peak_inflow_m3s == 300.0
    assert max(event.series.inflow_m3s) == 400.0  # the spike is in the series


def test_event_gap_touching_full_window_end_is_outside() -> None:
    """SITES §4.8: only gaps inside the full window fail. A gap that starts
    exactly at the full-window end has no time inside it."""
    peak = datetime(2000, 1, 2, 12, 0, tzinfo=UTC)
    full_start = peak - timedelta(hours=36)
    full_end = peak + timedelta(hours=12)
    series_start = full_start - timedelta(hours=1)
    grid = [series_start + timedelta(minutes=15 * i) for i in range(4 * 56)]

    def make(gap_from: datetime, gap_to: datetime) -> list[tuple[datetime, float]]:
        return [(t, 1.0) for t in grid if not gap_from < t < gap_to]

    kwargs: dict[str, Any] = dict(
        label="Test",
        peak=peak,
        datum=17.0,
        screen_hours=6,
        initial_slope=4.03e-4,
        outflow_dist=791.0,
        source="x",
    )
    flow = [(t, 100.0) for t in grid]
    # 3 h gap starting at full_end; the series ends at full_end, so it is fine.
    after = make(full_end, full_end + timedelta(hours=3))
    events.assemble_event("test", flow=flow, level=after, **kwargs)
    # 3 h gap starting 15 min before full_end fails.
    inside = make(full_end - timedelta(minutes=15), full_end + timedelta(hours=3))
    with pytest.raises(ValueError, match="inside the full window"):
        events.assemble_event("test", flow=flow, level=inside, **kwargs)


def test_event_gap_bounds_are_strict() -> None:
    """SITES §4.8: a gap fails only if it overlaps the interior of the full
    window. A 3 h gap ending exactly at full_start or starting exactly at
    full_end passes; a gap crossing either bound fails."""
    peak = datetime(2000, 1, 2, 12, 0, tzinfo=UTC)
    full_start = peak - timedelta(hours=36)
    full_end = peak + timedelta(hours=12)
    grid_start = full_start - timedelta(hours=4)
    grid_end = full_end + timedelta(hours=4)
    grid = [
        grid_start + timedelta(minutes=15 * i)
        for i in range(int((grid_end - grid_start).total_seconds() // 900) + 1)
    ]

    def make(gap_from: datetime, gap_to: datetime) -> list[tuple[datetime, float]]:
        return [(t, 1.0) for t in grid if not gap_from < t < gap_to]

    kwargs: dict[str, Any] = dict(
        label="Test",
        peak=peak,
        datum=17.0,
        screen_hours=6,
        initial_slope=4.03e-4,
        outflow_dist=791.0,
        source="x",
    )
    flow = [(t, 100.0) for t in grid]
    # 3 h gap ending exactly at full_start: passes.
    events.assemble_event(
        "test",
        flow=flow,
        level=make(full_start - timedelta(hours=3), full_start),
        **kwargs,
    )
    # 3 h gap starting exactly at full_end: passes.
    events.assemble_event(
        "test",
        flow=flow,
        level=make(full_end, full_end + timedelta(hours=3)),
        **kwargs,
    )
    # Gap crossing full_start: fails.
    crossing_start = make(
        full_start - timedelta(hours=1), full_start + timedelta(hours=2)
    )
    with pytest.raises(ValueError, match="inside the full window"):
        events.assemble_event("test", flow=flow, level=crossing_start, **kwargs)
    # Gap crossing full_end: fails.
    crossing_end = make(full_end - timedelta(hours=1), full_end + timedelta(hours=2))
    with pytest.raises(ValueError, match="inside the full window"):
        events.assemble_event("test", flow=flow, level=crossing_end, **kwargs)


def test_row_window_channel_rule() -> None:
    dem8 = np.full((3, 20), 25.0, dtype=np.float32)
    dem8[0, 2:5] = 18.0  # western tributary
    dem8[0, 14:16] = 18.0  # main channel
    dem8[1, 10:12] = 18.0
    dem8[2, 0:20] = 18.0
    mask = channel.extract_channel(
        dem8,
        dx=8.0,
        max_z=19.0,
        keep="row_window",
        row_window_m=105.0,
        flow_axis="NS",
    )
    # Row 0: easternmost channel cell is 15; keep cells within 105 m west (>= 2).
    assert (
        mask[0].tolist()
        == [False] * 2 + [True] * 3 + [False] * 9 + [True, True] + [False] * 4
    )
    assert mask[1, 10:12].all() and mask[1].sum() == 2
    # Row 2 is all channel: keep the 105 m (13 cells) west of the east cell 19.
    assert not mask[2, :6].any()
    assert mask[2, 6:].all()


def test_largest_component_channel_rule() -> None:
    dem8 = np.full((6, 8), 25.0, dtype=np.float32)
    dem8[:, 3:5] = 18.0  # touches N and S
    dem8[2:4, 0:2] = 18.0  # disconnected blob
    mask = channel.extract_channel(
        dem8,
        dx=8.0,
        max_z=19.0,
        keep="largest_component",
        row_window_m=0.0,
        flow_axis="NS",
    )
    assert mask[:, 3:5].all()
    assert not mask[2:4, 0:2].any()


def test_chan_dist_sign_and_nan() -> None:
    grid = GridSpec(rows=4, cols=3, dx=8.0, x0=100.0, y_top=200.0)
    mask = np.zeros((4, 3), dtype=bool)
    mask[:, 1] = True
    dist = chan_dist.chan_dist(mask, grid, (112.0, 200.0), "NS")
    assert np.isnan(dist[~mask]).all()
    # Positive downstream: the gauge is at the north edge, so cells south of it are positive.
    assert dist[0, 1] == pytest.approx(4.0)
    assert dist[3, 1] == pytest.approx(28.0)


def test_bank_trace_skips_and_limits_missing_rows() -> None:
    grid = GridSpec(rows=10, cols=8, dx=8.0, x0=0.0, y_top=80.0)
    mask = np.zeros((10, 8), dtype=bool)
    mask[:, 3:5] = True
    mask[4, :] = False  # one row missing (10% > 5%)
    with pytest.raises(ValueError):
        banks.trace_banks(mask, grid, "NS")

    mask[4, 3:5] = True
    traced = banks.trace_banks(mask, grid, "NS")
    left, right = traced["left"], traced["right"]
    # Outer faces of channel cells 3..4: west face x=24, east face x=40.
    assert left.coords[0][0] == pytest.approx(40.0)
    assert right.coords[0][0] == pytest.approx(24.0)
    assert left.coords[0][1] > left.coords[-1][1]


def test_bank_trace_smooths_cross_stream_for_we_flow() -> None:
    """SITES §4.4 for WE flow: smooth y (cross-stream), keep x (column centres).

    The first pack smoothed x for both axes, leaving WE banks jagged and
    displacing the first vertex downstream.
    """
    grid = GridSpec(rows=30, cols=8, dx=8.0, x0=0.0, y_top=240.0)
    mask = np.zeros((30, 8), dtype=bool)
    for col in range(8):
        top = 10 + (col % 4)  # jagged north face: rows 10, 11, 12, 13, ...
        mask[top : top + 6, col] = True
    traced = banks.trace_banks(mask, grid, "WE")
    for bank, line in traced.items():
        coords = np.asarray(line.coords)
        # Along-bank x stays on the column centres: 4, 12, 20, ...
        assert coords[0, 0] == pytest.approx(4.0)
        assert coords[-1, 0] == pytest.approx(4.0 + 7 * 8.0)
        # Cross-stream y is smoothed: no raw 16 m jumps between neighbours.
        assert int(np.max(np.abs(np.diff(coords[:, 1])))) <= 8
        # WE banks run west -> east (downstream).
        assert coords[0, 0] < coords[-1, 0]


def test_outline_interval_matching() -> None:
    features = [
        {
            "properties": {
                "name": "Autumn 2000",
                "start_date": "2000-09-01T00:00:00Z",
                "end_date": "2000-11-15T00:00:00Z",
            }
        },
        {
            "properties": {
                "name": "Oct 1998",
                "start_date": "1998-10-26T00:00:00Z",
                "end_date": "1998-10-31T00:00:00Z",
            }
        },
        {
            "properties": {
                "name": "Dec 1960",
                "start_date": "1960-12-01T00:00:00Z",
                "end_date": "1960-12-01T00:00:00Z",
            }
        },
    ]
    cfg = load_config("bewdley")
    matched = outlines.match_outlines(features, cfg.events)
    assert [f["properties"]["name"] for f in matched["nov2000"]] == ["Autumn 2000"]
    assert [f["properties"]["name"] for f in matched["oct1998"]] == ["Oct 1998"]
    assert matched["feb2020"] == []


def test_outline_rasterisation_clips_to_bbox() -> None:
    grid = GridSpec(rows=4, cols=4, dx=8.0, x0=0.0, y_top=32.0)
    huge = box(-1000.0, -1000.0, 1000.0, 1000.0)
    raster = outlines.rasterise_outline([huge], grid)
    assert raster.shape == (4, 4)
    assert raster.all()
    # Cell-centre rule: a polygon covering only the left half of cell (0,0) is off.
    corner = box(0.0, 28.0, 2.0, 32.0)
    raster2 = outlines.rasterise_outline([corner], grid)
    assert not raster2.any()


def test_defences_mapping_and_fallback() -> None:
    fallback = 22.9
    features = [
        {
            "type": "Feature",
            "properties": {
                "asset_id": "1",
                "asset_sub_type": "Natural High Ground",
                "asset_start_date": None,
                "actual_dcl": None,
                "effective_cl": None,
            },
            "geometry": {
                "type": "LineString",
                "coordinates": [[-2.32, 52.38], [-2.31, 52.38]],
            },
        },
        {
            "type": "Feature",
            "properties": {
                "asset_id": "2",
                "asset_sub_type": "Wall",
                "asset_start_date": "01/05/2007",
                "actual_dcl": 22.3,
                "effective_cl": None,
            },
            "geometry": {
                "type": "LineString",
                "coordinates": [[-2.32, 52.38], [-2.31, 52.38]],
            },
        },
        {
            "type": "Feature",
            "properties": {
                "asset_id": "3",
                "asset_sub_type": "Flood Gate",
                "asset_start_date": "01/08/2025",
                "actual_dcl": None,
                "effective_cl": None,
            },
            "geometry": {
                "type": "LineString",
                "coordinates": [[-2.32, 52.38], [-2.31, 52.38]],
            },
        },
    ]
    result = defences.build_defences(features, fallback_m=fallback)
    assert [f["properties"]["asset_id"] for f in result["features"]] == ["2", "3"]
    by_id = {f["properties"]["asset_id"]: f["properties"] for f in result["features"]}
    assert by_id["2"]["kind"] == "wall"
    assert by_id["2"]["crest_source"] == "actual"
    assert by_id["2"]["built"] == "2007"
    assert by_id["3"]["kind"] == "wall"
    assert by_id["3"]["crest_source"] == "fallback"
    assert by_id["3"]["crest_m_aod"] == pytest.approx(22.9)
    # WGS84 -> EPSG:27700
    x, y = result["features"][0]["geometry"]["coordinates"][0]
    assert 377000 < x < 380000 and 275000 < y < 277000

    overridden = defences.build_defences(
        features, fallback_m=fallback, overrides={"2": 23.3}
    )
    over_by_id = {
        f["properties"]["asset_id"]: f["properties"] for f in overridden["features"]
    }
    assert over_by_id["2"]["crest_m_aod"] == pytest.approx(23.3)
    assert over_by_id["2"]["crest_source"] == "override"
    assert over_by_id["3"]["crest_source"] == "fallback"


def _defence_features():
    geometry = {
        "type": "LineString",
        "coordinates": [[-2.32, 52.38], [-2.31, 52.38]],
    }
    return [
        {
            "type": "Feature",
            "properties": {
                "asset_id": "2",
                "asset_sub_type": "Wall",
                "asset_start_date": "01/05/2007",
                "actual_dcl": 22.3,
                "effective_cl": None,
            },
            "geometry": geometry,
        },
        {
            "type": "Feature",
            "properties": {
                "asset_id": "3",
                "asset_sub_type": "Demountable Defence",
                "asset_start_date": "01/08/2025",
                "actual_dcl": None,
                "effective_cl": None,
            },
            "geometry": geometry,
        },
    ]


def test_defences_writes_line_id_from_config() -> None:
    result = defences.build_defences(
        _defence_features(), fallback_m=22.9, line_ids={"2": "severnside_north"}
    )
    by_id = {f["properties"]["asset_id"]: f["properties"] for f in result["features"]}
    assert by_id["2"]["line_id"] == "severnside_north"
    assert "line_id" not in by_id["3"]

    for bad in ("", " severnside_north", "severnside_north "):
        with pytest.raises(ValueError):
            defences.build_defences(
                _defence_features(), fallback_m=22.9, line_ids={"2": bad}
            )


BEWDLEY_LINE_IDS = {
    "164677": "severnside_north",
    "77860": "severnside_north",
    "78462": "severnside_north",
    "492599": "severnside_south",
    "96560": "severnside_south",
    "96561": "severnside_south",
    "793186": "beales_corner_north",
    "793637": "beales_corner_north",
    "793638": "beales_corner_north",
    "794672": "beales_corner_north",
    "793188": "beales_corner_south",
    "793189": "beales_corner_south",
    "793191": "beales_corner_south",
    "793195": "beales_corner_south",
    "793196": "beales_corner_south",
    "793197": "beales_corner_south",
}


def test_committed_pack_line_ids_match_config_and_catalogue() -> None:
    from breakline.schemes.templates import template_catalogue

    assert load_config("bewdley").ea_line_ids == BEWDLEY_LINE_IDS
    pack = load_path(PACK)
    pack_ids = {a["asset_id"]: a["line_id"] for a in pack.defences_ea if "line_id" in a}
    assert pack_ids == BEWDLEY_LINE_IDS
    assert "794671" not in pack_ids

    catalogue = template_catalogue(pack)
    assert {
        template_id: tuple(a["asset_id"] for a in line.assets)
        for template_id, line in catalogue.items()
    } == {
        "beales_corner_north": ("793186", "793637", "793638", "794672"),
        "beales_corner_south": (
            "793188",
            "793189",
            "793191",
            "793195",
            "793196",
            "793197",
        ),
        "severnside_north": ("164677", "77860", "78462"),
        "severnside_south": ("492599", "96560", "96561"),
    }
    assert catalogue["severnside_north"].kind == "demountable"
    assert catalogue["severnside_north"].length_m == pytest.approx(256.9, abs=0.1)
    assert catalogue["severnside_south"].kind == "demountable"
    assert catalogue["severnside_south"].length_m == pytest.approx(238.4, abs=0.1)
    assert catalogue["beales_corner_north"].kind == "wall"
    assert catalogue["beales_corner_north"].length_m == pytest.approx(61.4, abs=0.1)
    assert catalogue["beales_corner_south"].kind == "wall"
    assert catalogue["beales_corner_south"].length_m == pytest.approx(184.4, abs=0.1)


def test_config_rejects_invalid_line_id_values() -> None:
    import yaml
    from pydantic import ValidationError
    from breakline.sites.config_model import SiteConfig

    raw = yaml.safe_load(BEWDLEY_CFG.read_text())
    for bad in ("", " severnside_north", "severnside_north "):
        raw["ea_line_ids"] = {"164677": bad}
        with pytest.raises(ValidationError):
            SiteConfig.model_validate(raw)


def test_config_rejects_short_screen_window() -> None:
    import yaml
    from pydantic import ValidationError
    from breakline.sites.config_model import SiteConfig

    raw = yaml.safe_load(BEWDLEY_CFG.read_text())
    for bad in (1.5, 2.0):
        raw["screen_hours"] = bad
        with pytest.raises(ValidationError):
            SiteConfig.model_validate(raw)
    raw["screen_hours"] = 2.1
    assert SiteConfig.model_validate(raw).screen_hours == 2.1


def test_hydrology_timestamps_with_z_and_suspect_quality() -> None:
    items = [
        {"dateTime": "2000-10-28T00:00:00Z", "value": 100.0, "quality": "Good"},
        {"dateTime": "2000-10-28T00:15:00Z", "value": 110.0, "quality": "Suspect"},
        {"dateTime": "2000-10-28T00:30:00Z", "value": None, "quality": "Good"},
        {"dateTime": "2000-10-28T00:45:00Z", "value": 120.0, "quality": "Good"},
    ]
    parsed, suspect = events.parse_readings(items)
    assert len(parsed) == 3
    assert suspect == 1
    assert parsed[0][0] == datetime(2000, 10, 28, 0, 0, tzinfo=UTC)
    assert parsed[1][1] == 110.0


def test_event_gap_rules() -> None:
    peak = datetime(2000, 1, 2, 12, 0, tzinfo=UTC)
    start = peak - timedelta(hours=40)
    times = [start + timedelta(minutes=15 * i) for i in range(220)]
    flow = [(t, 100.0) for t in times]
    # 90-min level gap (within 2 h) interpolates.
    level = [(t, 1.0 + 0.01 * i) for i, t in enumerate(times) if not (10 <= i < 16)]
    event = events.assemble_event(
        "test",
        label="Test",
        peak=peak,
        flow=flow,
        level=level,
        datum=17.0,
        screen_hours=6,
        initial_slope=4.03e-4,
        outflow_dist=791.0,
        source="x",
    )
    stage = np.asarray(event.series.stage_ref_m)
    assert len(stage) == 197
    assert event.series.stage_down_m is not None

    # 3-hour gap inside the full window fails.
    level_bad = [(t, 1.0) for i, t in enumerate(times) if not (10 <= i < 22)]
    with pytest.raises(ValueError):
        events.assemble_event(
            "test",
            label="Test",
            peak=peak,
            flow=flow,
            level=level_bad,
            datum=17.0,
            screen_hours=6,
            initial_slope=4.03e-4,
            outflow_dist=791.0,
            source="x",
        )


def test_build_areas_counts_and_chainage(tmp_path: Path) -> None:
    banks_map = {
        "left": LineString([(100.0, 100.0), (100.0, 0.0)]),
        "right": LineString([(60.0, 100.0), (60.0, 0.0)]),
    }
    area_doc = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {"id": "east", "name": "East"},
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [
                        [
                            [110.0, 80.0],
                            [130.0, 80.0],
                            [130.0, 50.0],
                            [110.0, 50.0],
                            [110.0, 80.0],
                        ]
                    ],
                },
            }
        ],
    }
    tmp = tmp_path / "areas.geojson"
    tmp.write_text(json.dumps(area_doc), encoding="utf-8")
    geojson, infos = build_areas(
        tmp,
        buildings=[
            {"area_id": "east", "units": 3},
            {"area_id": "east", "units": 2},
            {"area_id": None, "units": 1},
        ],
        banks=banks_map,
    )
    assert geojson["features"][0]["properties"]["id"] == "east"
    assert len(infos) == 1
    info = infos[0]
    assert info.bank == "left"
    assert info.building_count == 2
    assert info.property_count == 5
    assert info.chainage_m == pytest.approx((20.0, 50.0))


def test_build_areas_missing_file_is_empty(tmp_path: Path) -> None:
    geojson, infos = build_areas(tmp_path / "absent.geojson", buildings=[], banks={})
    assert infos == []
    assert geojson["features"] == []


# ---------- Bewdley areas (P1-B2, SITES §5) ----------


def _area_polygons() -> dict[str, object]:
    doc = _read_json(AREAS_PATH)
    return {f["properties"]["id"]: shape(f["geometry"]) for f in doc["features"]}


def test_bewdley_areas_file_ids_and_epsg27700() -> None:
    features = _read_json(AREAS_PATH)["features"]
    assert [f["properties"]["id"] for f in features] == AREA_IDS
    assert all(f["properties"]["name"] for f in features)
    polygons = _area_polygons()
    for area_id, polygon in polygons.items():
        assert polygon.geom_type == "Polygon"
        assert polygon.is_valid, area_id
        minx, miny, maxx, maxy = polygon.bounds
        # EPSG:27700 eastings/northings, on the Bewdley grid bbox (small margin).
        assert 377550 - 50 <= minx and maxx <= 378958 + 50, area_id
        assert 275370 - 50 <= miny and maxy <= 276650 + 50, area_id
    for index, first in enumerate(AREA_IDS):
        for second in AREA_IDS[index + 1 :]:
            overlap = polygons[first].intersection(polygons[second]).area
            assert overlap == pytest.approx(0.0, abs=1e-6), (first, second)


def test_bewdley_areas_in_committed_pack() -> None:
    pack = load_path(PACK)
    areas = {a.id: a for a in pack.manifest.areas}
    assert list(areas) == AREA_IDS
    for area_id, info in areas.items():
        assert info.bank == AREA_BANKS[area_id]
        assert info.building_count > 0
        assert info.property_count > 0
        assert 0.0 <= info.chainage_m[0] < info.chainage_m[1]

    # The committed manifest areas are what build_areas derives from the config.
    _, infos = build_areas(
        AREAS_PATH,
        buildings=pack.buildings,
        banks=pack.banks,
    )
    assert infos == pack.manifest.areas

    for rel in ("areas.geojson", "web/areas.geojson"):
        doc = _read_json(PACK / rel)
        assert [f["properties"]["id"] for f in doc["features"]] == AREA_IDS

    # SITES §4.6: area_id is the area polygon containing the footprint centroid.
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

    buildings = _read_json(PACK / "buildings.geojson")["features"]
    by_area: dict[str, list[dict]] = {area_id: [] for area_id in AREA_IDS}
    for feat in buildings:
        area_id = feat["properties"]["area_id"]
        if area_id is not None:
            by_area[area_id].append(feat["properties"])
    for area_id, info in areas.items():
        assert len(by_area[area_id]) == info.building_count
        assert sum(int(p["units"]) for p in by_area[area_id]) == info.property_count


def test_bewdley_areas_each_have_properties_flooded_in_nov2000_outline() -> None:
    pack = load_path(PACK)
    outline = pack.outlines["nov2000"].ravel()
    cells = pack.building_cells
    for area in pack.manifest.areas:
        flooded_units = 0
        for index, building in enumerate(pack.buildings):
            if building.get("area_id") != area.id:
                continue
            start = int(cells.bld_ptr[index])
            end = int(cells.bld_ptr[index + 1])
            if bool(outline[cells.bld_cells[start:end]].any()):
                flooded_units += int(building["units"])
        assert flooded_units > 0, area.id


def test_cli_check_lists_areas_with_property_counts() -> None:
    result = runner.invoke(app, ["site", "check", "bewdley"])

    assert result.exit_code == 0, result.output
    assert "areas=4" in result.output
    manifest = SiteManifest.model_validate(_read_json(PACK / "manifest.json"))
    for area in manifest.areas:
        line = next(
            (ln for ln in result.output.splitlines() if ln.strip().startswith(area.id)),
            None,
        )
        assert line is not None, result.output
        assert line.split() == [
            f"{area.id}:",
            f"buildings={area.building_count}",
            f"properties={area.property_count}",
        ], line
        assert area.property_count > 0, line


# ---------- full build from cached raw data ----------


@pytest.mark.skipif(not RAW.is_dir(), reason="raw Bewdley data not downloaded")
def test_build_from_cache_matches_committed_and_is_deterministic(
    tmp_path: Path,
) -> None:
    from breakline.sites.build import build

    first = build("bewdley", out_dir=tmp_path / "one")
    second = build("bewdley", out_dir=tmp_path / "two")
    result = check_path(first)
    assert result.site_id == "bewdley"
    assert result.channel_pct == pytest.approx(1191 / 28160 * 100, abs=0.01)

    for rel in (
        "dem.npy",
        "channel.npy",
        "chan_dist.npy",
        "outlines/nov2000.npy",
        "outlines/oct1998.npy",
    ):
        assert (first / rel).read_bytes() == (second / rel).read_bytes(), rel
        assert (first / rel).read_bytes() == (PACK / rel).read_bytes(), rel


def test_config_validates_and_rejects_unknown_keys() -> None:
    cfg = load_config("bewdley")
    assert cfg.site_id == "bewdley"
    assert cfg.bbox == (377550.0, 275370.0, 378958.0, 276650.0)
    import yaml
    from pydantic import ValidationError
    from breakline.sites.config_model import SiteConfig

    raw = yaml.safe_load(BEWDLEY_CFG.read_text())
    raw["unknown_key"] = 1
    with pytest.raises(ValidationError):
        SiteConfig.model_validate(raw)


def test_outflow_boundary_is_unpadded() -> None:
    pack = load_path(PACK)
    outflow = [b for b in pack.manifest.boundaries if b.kind == "stage"]
    assert len(outflow) == 1
    channel_cells = np.flatnonzero(pack.channel[-1, :])
    assert outflow[0].edge == "S"
    assert (outflow[0].start, outflow[0].end) == (
        int(channel_cells.min()),
        int(channel_cells.max()),
    )
