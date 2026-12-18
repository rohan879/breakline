"""Tests for the tiny synthetic site pack (SITES §7), loader and checker."""

from __future__ import annotations

import json
import math
import shutil
from pathlib import Path

import numpy as np
import pytest
from PIL import Image
from shapely.geometry import LineString, MultiPolygon, Polygon, shape
from shapely.ops import substring
from typer.testing import CliRunner

from breakline.cli import app
from breakline.contracts import BankProfiles, Event, SiteManifest
from breakline.sites.build.manifest import compute_boundaries
from breakline.sites.build.profiles import sample_ground
from breakline.sites.build.tiny import build_tiny
from breakline.sites.check import SiteCheckError, check_path
from breakline.sites.sitepack import SITEPACKS_ROOT, load_path

runner = CliRunner()

EAST_CELLS = [(12, 40), (12, 43), (12, 46), (15, 40), (15, 43), (15, 46)]
WEST_CELLS = [(24, 14), (24, 17), (24, 20), (27, 14), (27, 17), (27, 20)]


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = tmp_path_factory.mktemp("packs") / "tiny"
    build_tiny(out)
    return out


def _spec_dem() -> np.ndarray:
    rows, cols = 40, 60
    z = np.empty((rows, cols), dtype=np.float64)
    for r in range(rows):
        for c in range(cols):
            d = abs(c - 29.5) * 8.0
            if abs(c - 29.5) <= 3:
                z[r, c] = 15.0 - 0.0032 * r
            else:
                z[r, c] = 18.0 - 0.0032 * r + 0.012 * max(0.0, d - 24.0)
    return z.astype(np.float32)


def _read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_pack_contains_every_contract_file(built: Path) -> None:
    expected = [
        "manifest.json",
        "dem.npy",
        "channel.npy",
        "chan_dist.npy",
        "building_cells.npz",
        "buildings.geojson",
        "areas.geojson",
        "alignments.geojson",
        "bank_profiles.json",
        "defences_ea.geojson",
        "events/synth.json",
        "web/basemap.png",
        "web/dem_2m.bin",
        "web/buildings.geojson",
        "web/dem.bin",
        "web/alignments.geojson",
        "web/areas.geojson",
        "web/defences_ea.geojson",
    ]
    for rel in expected:
        assert (built / rel).is_file(), rel
    # No outline for the synthetic event.
    assert not (built / "outlines").exists()


def test_check_passes_with_spec_counts(built: Path) -> None:
    result = check_path(built)

    assert result.site_id == "tiny"
    assert result.cells == 2400
    assert result.channel_pct == pytest.approx(10.0)
    assert result.buildings == 12
    assert result.properties == 12
    assert result.areas == 2
    assert result.events == 1
    assert result.outline_cells == 0


def test_terrain_and_channel_follow_spec(built: Path) -> None:
    dem = np.load(built / "dem.npy")
    channel = np.load(built / "channel.npy")
    chan_dist = np.load(built / "chan_dist.npy")

    assert dem.dtype == np.float32 and dem.shape == (40, 60)
    assert channel.dtype == np.bool_ and channel.shape == (40, 60)
    assert chan_dist.dtype == np.float32 and chan_dist.shape == (40, 60)
    np.testing.assert_allclose(dem, _spec_dem(), atol=1e-4)

    expected_channel = np.zeros((40, 60), dtype=bool)
    expected_channel[:, 27:33] = True
    assert np.array_equal(channel, expected_channel)

    r = np.arange(40, dtype=np.float32)[:, None]
    expected_dist = np.repeat(8.0 * r - 160.0, 60, axis=1)
    assert np.all(np.isfinite(chan_dist[channel]))
    assert np.all(np.isnan(chan_dist[~channel]))
    np.testing.assert_allclose(chan_dist[channel], expected_dist[channel], atol=1e-3)


def test_buildings_areas_and_cells(built: Path) -> None:
    dem = np.load(built / "dem.npy")
    channel = np.load(built / "channel.npy")
    buildings = _read_json(built / "buildings.geojson")
    areas = _read_json(built / "areas.geojson")
    npz = np.load(built / "building_cells.npz")

    assert buildings["type"] == "FeatureCollection"
    feats = buildings["features"]
    assert len(feats) == 12
    assert [f["properties"]["id"] for f in feats] == list(range(12))

    expected = EAST_CELLS + WEST_CELLS
    for i, (f, (r, c)) in enumerate(zip(feats, expected)):
        props = f["properties"]
        cx = (c + 0.5) * 8.0
        cy = 320.0 - (r + 0.5) * 8.0
        assert props["units"] == 1
        assert props["area_id"] == ("east" if i < 6 else "west")
        assert props["ground_m_aod"] == pytest.approx(float(dem[r, c]), abs=1e-3)
        assert props["floor_m_aod"] == pytest.approx(
            props["ground_m_aod"] + 0.20, abs=1e-9
        )
        assert props["footprint_m2"] == pytest.approx(100.0)
        poly = shape(f["geometry"])
        assert poly.area == pytest.approx(100.0)
        assert poly.centroid.x == pytest.approx(cx)
        assert poly.centroid.y == pytest.approx(cy)

    assert len(areas["features"]) == 2
    assert {f["properties"]["id"] for f in areas["features"]} == {"east", "west"}

    assert npz["building"].dtype == np.int32
    assert npz["cell"].dtype == np.int32
    assert len(npz["building"]) == len(npz["cell"]) == 12 * 9
    flat_channel = channel.ravel()
    for i in range(12):
        cells = npz["cell"][npz["building"] == i]
        assert len(cells) == 9
        assert len(set(cells.tolist())) == 9
        assert not flat_channel[cells].any()


def test_banks_run_downstream_and_profiles_follow_spec(built: Path) -> None:
    alignments = _read_json(built / "alignments.geojson")
    profiles = BankProfiles.model_validate(_read_json(built / "bank_profiles.json"))
    manifest = SiteManifest.model_validate(_read_json(built / "manifest.json"))

    lines = {f["properties"]["bank"]: f for f in alignments["features"]}
    assert set(lines) == {"left", "right"}
    left = shape(lines["left"]["geometry"])
    right = shape(lines["right"]["geometry"])
    assert isinstance(left, LineString) and isinstance(right, LineString)
    # NS flow: left bank is east (larger x); both run north -> south (downstream).
    assert left.coords[0][0] == pytest.approx(264.0)
    assert right.coords[0][0] == pytest.approx(216.0)
    for line in (left, right):
        assert line.coords[0][1] > line.coords[-1][1]
        assert line.coords[0][1] == pytest.approx(320.0)
        assert line.coords[-1][1] == pytest.approx(0.0)
    for bank in ("left", "right"):
        assert lines[bank]["properties"]["length_m"] == pytest.approx(320.0)

    assert {b.bank: b.length_m for b in manifest.banks} == {
        "left": 320.0,
        "right": 320.0,
    }
    assert profiles.step_m == 25.0
    assert set(profiles.profiles) == {"left", "right"}
    for bank in ("left", "right"):
        assert set(profiles.profiles[bank]) == {"0", "16", "32"}
        for values in profiles.profiles[bank].values():
            assert len(values) == 13  # chainage 0, 25, ..., 300
    # Spec-derived values from the bilinear DEM at the bank faces.
    assert profiles.profiles["left"]["0"][0] == pytest.approx(16.524, abs=1e-3)
    assert profiles.profiles["right"]["0"][0] == pytest.approx(16.524, abs=1e-3)
    assert profiles.profiles["left"]["16"][0] == pytest.approx(18.192, abs=1e-3)
    assert profiles.profiles["right"]["16"][0] == pytest.approx(18.192, abs=1e-3)

    # Chainage round trip on the bank alignment.
    seg = substring(left, 50.0, 150.0)
    assert seg.length == pytest.approx(100.0, abs=1.0)


def test_profiles_return_null_for_channel_and_outside_points(built: Path) -> None:
    dem = np.load(built / "dem.npy")
    channel = np.load(built / "channel.npy")
    manifest = SiteManifest.model_validate(_read_json(built / "manifest.json"))

    assert sample_ground(dem, channel, manifest.grid, 236.0, 156.0) is None
    assert sample_ground(dem, channel, manifest.grid, 236.0, 196.0) is None
    assert sample_ground(dem, channel, manifest.grid, -10.0, 100.0) is None
    assert sample_ground(dem, channel, manifest.grid, 100.0, 400.0) is None
    # A floodplain point returns the bilinear DEM value.
    value = sample_ground(dem, channel, manifest.grid, 268.0, 156.0)
    assert value is not None
    assert value == pytest.approx(float(dem[20, 33]), abs=1e-4)


def test_event_follows_spec(built: Path) -> None:
    event = Event.model_validate(_read_json(built / "events/synth.json"))

    assert event.event_id == "synth"
    assert event.has_outline is False
    t = np.array(event.series.t_s)
    assert len(t) == 49
    assert t[0] == 0.0 and t[-1] == 43200.0
    assert np.allclose(np.diff(t), 900.0)

    q = np.array(event.series.inflow_m3s)
    assert q[0] == pytest.approx(50.0)
    assert q[-1] == pytest.approx(50.0)
    assert q[24] == pytest.approx(400.0)
    assert event.peak_inflow_m3s == pytest.approx(400.0)
    for ti, qi in zip(t, q):
        expected_q = 50.0 + 350.0 * (1.0 - abs(ti - 21600.0) / 21600.0)
        assert qi == pytest.approx(expected_q, abs=1e-3)

    stage = np.array(event.series.stage_ref_m)
    for qi, si in zip(q, stage):
        assert si == pytest.approx(14.5 + 0.25 * math.sqrt(qi), abs=1e-3)

    assert event.series.stage_down_m is not None
    down = np.array(event.series.stage_down_m)
    for qi, di in zip(q, down):
        assert di == pytest.approx(14.5 + 0.25 * math.sqrt(qi) - 4e-4 * 152.0, abs=1e-3)

    assert event.screen_window.start_s == 3600.0
    assert event.screen_window.end_s == 25200.0
    assert event.full_window.start_s == 0.0
    assert event.full_window.end_s == 43200.0


def test_manifest_values_follow_spec(built: Path) -> None:
    manifest = SiteManifest.model_validate(_read_json(built / "manifest.json"))

    assert manifest.site_id == "tiny"
    assert manifest.grid.rows == 40 and manifest.grid.cols == 60
    assert (
        manifest.grid.dx == 8.0
        and manifest.grid.x0 == 0.0
        and manifest.grid.y_top == 320.0
    )
    assert manifest.render_grid.rows == 160 and manifest.render_grid.cols == 240
    assert manifest.render_grid.dx == 2.0 and manifest.render_grid.x0 == 0.0
    assert manifest.render_grid.y_top == 320.0
    assert manifest.manning_n == 0.035
    assert manifest.bed_depth_m == 0.0
    assert manifest.initial_slope == pytest.approx(4e-4)
    assert manifest.active_max_z == 30.0
    assert manifest.max_depth_m == 10.0
    assert manifest.dt_s == 0.45
    assert manifest.setbacks_m == [0, 16, 32]
    assert manifest.rating is not None
    assert (manifest.rating.z0, manifest.rating.a, manifest.rating.b) == (
        14.5,
        0.25,
        0.5,
    )
    assert manifest.gauge.station_id == "synthetic"
    assert manifest.gauge.xy == (240.0, 156.0)
    assert manifest.gauge.level_datum_m_aod == 0.0
    assert len(manifest.climate_allowances) == 1
    assert manifest.climate_allowances[0].label == "synthetic +20%"
    assert manifest.climate_allowances[0].uplift_pct == 20.0
    assert manifest.events == ["synth"]
    assert manifest.validation_events == []
    assert manifest.default_event == "synth"
    assert manifest.building_count == 12
    assert manifest.property_count == 12
    assert manifest.built_utc.endswith("Z")

    boundaries = {(b.edge, b.kind): b for b in manifest.boundaries}
    assert set(boundaries) == {("N", "inflow"), ("S", "stage")}
    for b in boundaries.values():
        assert b.start == 27 and b.end == 32
    assert boundaries[("S", "stage")].free_slope is None

    areas = {a.id: a for a in manifest.areas}
    assert set(areas) == {"east", "west"}
    assert areas["east"].bank == "left"
    assert areas["west"].bank == "right"
    for area in areas.values():
        assert area.building_count == 6
        assert area.property_count == 6
    assert areas["east"].chainage_m == pytest.approx((90.0, 134.0))
    assert areas["west"].chainage_m == pytest.approx((186.0, 230.0))


def test_web_assets(built: Path) -> None:
    dem = np.load(built / "dem.npy")
    manifest = SiteManifest.model_validate(_read_json(built / "manifest.json"))
    web = built / "web"

    with Image.open(web / "basemap.png") as img:
        assert img.size == (240, 160)
        assert img.mode == "RGB"

    dem_bin = np.fromfile(web / "dem.bin", dtype="<f4")
    assert dem_bin.shape == (40 * 60,)
    np.testing.assert_array_equal(dem_bin.reshape(40, 60), dem)

    dem_2m = np.fromfile(web / "dem_2m.bin", dtype="<f4").reshape(160, 240)
    expected_2m = np.repeat(np.repeat(dem, 4, axis=0), 4, axis=1)
    np.testing.assert_array_equal(dem_2m, expected_2m)
    # Block mean of the 2 m render DEM recovers the 8 m DEM.
    np.testing.assert_allclose(
        dem_2m.reshape(40, 4, 60, 4).mean(axis=(1, 3)), dem, atol=1e-6
    )

    web_buildings = _read_json(web / "buildings.geojson")
    npz = np.load(built / "building_cells.npz")
    assert len(web_buildings["features"]) == 12
    for i, feat in enumerate(web_buildings["features"]):
        expected = sorted(npz["cell"][npz["building"] == i].tolist())
        assert feat["properties"]["cells"] == expected
        assert feat["properties"]["id"] == i

    assert _read_json(web / "alignments.geojson") == _read_json(
        built / "alignments.geojson"
    )
    assert _read_json(web / "areas.geojson") == _read_json(built / "areas.geojson")
    assert _read_json(web / "defences_ea.geojson") == _read_json(
        built / "defences_ea.geojson"
    )
    assert not (web / "outline_synth.geojson").exists()

    assert manifest.grid.rows == 40


def test_build_is_deterministic(tmp_path: Path) -> None:
    first = build_tiny(tmp_path / "one")
    second = build_tiny(tmp_path / "two")

    for rel in (
        "dem.npy",
        "channel.npy",
        "chan_dist.npy",
        "building_cells.npz",
        "web/dem.bin",
        "web/dem_2m.bin",
        "web/basemap.png",
        "buildings.geojson",
        "bank_profiles.json",
        "events/synth.json",
    ):
        assert (first / rel).read_bytes() == (second / rel).read_bytes(), rel


def test_loader_exposes_pack_fields(built: Path) -> None:
    pack = load_path(built)

    assert pack.manifest.site_id == "tiny"
    assert pack.dem.shape == (40, 60)
    assert pack.channel.shape == (40, 60)
    assert pack.chan_dist.shape == (40, 60)
    assert pack.building_cells.bld_ptr.tolist() == list(range(0, 12 * 9 + 1, 9))
    assert len(pack.building_cells.bld_cells) == 12 * 9
    assert len(pack.buildings) == 12
    assert pack.buildings[0]["id"] == 0
    assert len(pack.building_geometries) == 12
    assert all(isinstance(g, (Polygon, MultiPolygon)) for g in pack.building_geometries)
    assert pack.building_geometries[0].centroid.x == pytest.approx(324.0)
    assert len(pack.areas) == 2
    assert set(pack.area_geometries) == {"east", "west"}
    assert all(
        isinstance(g, (Polygon, MultiPolygon)) for g in pack.area_geometries.values()
    )
    assert pack.area_geometries["east"].centroid.x == pytest.approx(348.0)
    assert set(pack.banks) == {"left", "right"}
    assert all(isinstance(line, LineString) for line in pack.banks.values())
    assert pack.profiles.step_m == 25.0
    assert set(pack.events) == {"synth"}
    assert pack.outlines == {}
    assert pack.defences_ea == []


def test_check_reports_broken_packs(built: Path, tmp_path: Path) -> None:
    # Missing web asset.
    broken = tmp_path / "missing_web"
    shutil.copytree(built, broken)
    (broken / "web" / "dem.bin").unlink()
    with pytest.raises(SiteCheckError):
        check_path(broken)

    # Boundary off the channel.
    broken2 = tmp_path / "bad_boundary"
    shutil.copytree(built, broken2)
    manifest = _read_json(broken2 / "manifest.json")
    manifest["boundaries"][0]["start"] = 0
    manifest["boundaries"][0]["end"] = 5
    (broken2 / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(SiteCheckError):
        check_path(broken2)

    # Event window outside the series.
    broken3 = tmp_path / "bad_window"
    shutil.copytree(built, broken3)
    event = _read_json(broken3 / "events" / "synth.json")
    event["full_window"]["end_s"] = 50000.0
    (broken3 / "events" / "synth.json").write_text(json.dumps(event), encoding="utf-8")
    with pytest.raises(SiteCheckError):
        check_path(broken3)

    # Wrong dtype.
    broken4 = tmp_path / "bad_dtype"
    shutil.copytree(built, broken4)
    np.save(broken4 / "dem.npy", np.load(broken4 / "dem.npy").astype(np.float64))
    with pytest.raises(SiteCheckError):
        check_path(broken4)


def test_compute_boundaries_pads_and_splits() -> None:
    channel = np.zeros((4, 10), dtype=bool)
    channel[0, 1:3] = True
    channel[0, 6] = True
    channel[3, 1:3] = True
    channel[3, 6] = True

    boundaries = compute_boundaries(
        channel,
        flow_axis="NS",
        inflow_edge="N",
        outflow_edge="S",
        outflow_kind="stage",
        outflow_pad_cells=1,
    )

    inflow = [b for b in boundaries if b.kind == "inflow"]
    outflow = [b for b in boundaries if b.kind == "stage"]
    assert [(b.start, b.end) for b in inflow] == [(1, 2), (6, 6)]
    assert [(b.start, b.end) for b in outflow] == [(0, 3), (5, 7)]


def test_committed_tiny_pack_passes_cli_check() -> None:
    result = runner.invoke(app, ["site", "check", "tiny"])

    assert result.exit_code == 0, result.output
    assert "ok" in result.output
    assert "buildings=12" in result.output
    assert "properties=12" in result.output
    assert "areas=2" in result.output
    assert "events=1" in result.output


def test_cli_build_tiny_writes_pack(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import breakline.sites.build.tiny as tiny_mod

    monkeypatch.setattr(tiny_mod, "SITEPACKS_ROOT", tmp_path)
    result = runner.invoke(app, ["site", "build", "tiny"])

    assert result.exit_code == 0, result.output
    assert (tmp_path / "tiny" / "manifest.json").is_file()


def test_committed_pack_is_present() -> None:
    assert (SITEPACKS_ROOT / "tiny" / "manifest.json").is_file()
