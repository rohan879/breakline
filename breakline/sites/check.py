"""Site pack checker (SITES §4, CONTRACTS §2)."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image

from breakline.contracts import BankProfiles
from breakline.sites.sitepack import SITEPACKS_ROOT, SitePack, load, load_path

MAX_PACK_BYTES = 25 * 1024 * 1024
ROOT_FILES = (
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
)
WEB_FILES = (
    "basemap.png",
    "dem_2m.bin",
    "buildings.geojson",
    "dem.bin",
    "alignments.geojson",
    "areas.geojson",
    "defences_ea.geojson",
)
BUILDING_KEYS = {
    "id",
    "units",
    "area_id",
    "ground_m_aod",
    "floor_m_aod",
    "footprint_m2",
}
DEFENCE_KEYS = {"asset_id", "kind", "crest_m_aod", "crest_source", "built"}
DEFENCE_KINDS = {"wall", "demountable", "embankment"}
CREST_SOURCES = {"effective", "actual", "fallback", "override"}


class SiteCheckError(ValueError):
    """Raised when a site pack violates the contract."""


@dataclass(frozen=True)
class CheckResult:
    site_id: str
    cells: int
    channel_pct: float
    buildings: int
    properties: int
    areas: int
    events: int
    outline_cells: int
    area_counts: tuple[tuple[str, int, int], ...] = ()

    def summary(self) -> str:
        line = (
            f"ok {self.site_id}: cells={self.cells} "
            f"channel={self.channel_pct:.1f}% buildings={self.buildings} "
            f"properties={self.properties} areas={self.areas} "
            f"events={self.events} outline_cells={self.outline_cells}"
        )
        area_lines = [
            f"  {area_id}: buildings={building_count} properties={property_count}"
            for area_id, building_count, property_count in self.area_counts
        ]
        return "\n".join([line, *area_lines])


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise SiteCheckError(message)


def _read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _feature_collection(path: Path) -> list[dict]:
    doc = _read_json(path)
    _require(
        doc.get("type") == "FeatureCollection", f"{path.name}: not a FeatureCollection"
    )
    features = doc.get("features")
    _require(isinstance(features, list), f"{path.name}: missing features")
    return features


def _edge_vector(channel: np.ndarray, edge: str) -> np.ndarray:
    if edge == "N":
        return channel[0, :]
    if edge == "S":
        return channel[-1, :]
    if edge == "W":
        return channel[:, 0]
    if edge == "E":
        return channel[:, -1]
    raise SiteCheckError(f"unknown edge {edge!r}")


def _check_arrays(pack: SitePack) -> None:
    manifest = pack.manifest
    rows, cols = manifest.grid.rows, manifest.grid.cols
    dem, channel, chan_dist = pack.dem, pack.channel, pack.chan_dist

    _require(
        dem.dtype == np.float32 and dem.shape == (rows, cols),
        f"dem.npy: expected float32 {(rows, cols)}, got {dem.dtype} {dem.shape}",
    )
    _require(
        channel.dtype == np.bool_ and channel.shape == (rows, cols),
        f"channel.npy: expected bool {(rows, cols)}, got {channel.dtype} {channel.shape}",
    )
    _require(
        chan_dist.dtype == np.float32 and chan_dist.shape == (rows, cols),
        f"chan_dist.npy: expected float32 {(rows, cols)}, "
        f"got {chan_dist.dtype} {chan_dist.shape}",
    )
    _require(bool(np.isfinite(dem).all()), "dem.npy: contains NaN or inf")
    _require(
        bool(np.isfinite(chan_dist[channel]).all()), "chan_dist.npy: NaN on channel"
    )
    _require(
        bool(np.isnan(chan_dist[~channel]).all()), "chan_dist.npy: finite off channel"
    )

    render = manifest.render_grid
    _require(
        render.dx > 0 and render.dx <= manifest.grid.dx,
        "manifest: render_grid.dx must be in (0, dx]",
    )
    _require(
        render.x0 == manifest.grid.x0 and render.y_top == manifest.grid.y_top,
        "manifest: render_grid bbox differs from grid bbox",
    )
    _require(
        math.isclose(render.rows * render.dx, rows * manifest.grid.dx)
        and math.isclose(render.cols * render.dx, cols * manifest.grid.dx),
        "manifest: render_grid does not cover the grid bbox",
    )


def _check_building_cells(pack_dir: Path, pack: SitePack) -> None:
    with np.load(pack_dir / "building_cells.npz") as data:
        _require(
            set(data.files) == {"building", "cell"},
            f"building_cells.npz: expected building and cell, got {sorted(data.files)}",
        )
        _require(
            data["building"].dtype == np.int32 and data["cell"].dtype == np.int32,
            "building_cells.npz: arrays must be int32",
        )
        _require(
            len(data["building"]) == len(data["cell"]),
            "building_cells.npz: building/cell length mismatch",
        )
    cells = pack.building_cells
    _require(
        len(cells.bld_ptr) == len(pack.buildings) + 1,
        "building_cells.npz: CSR pointer length mismatch",
    )
    _require(
        int(cells.bld_ptr[-1]) == len(cells.bld_cells),
        "building_cells.npz: CSR cell count mismatch",
    )
    total = pack.manifest.grid.rows * pack.manifest.grid.cols
    _require(
        bool(((cells.bld_cells >= 0) & (cells.bld_cells < total)).all()),
        "building_cells.npz: cell index out of range",
    )
    _require(
        not bool(pack.channel.ravel()[cells.bld_cells].any()),
        "building_cells.npz: building cell is a channel cell",
    )


def _check_geojson(pack_dir: Path, pack: SitePack) -> None:
    manifest = pack.manifest

    building_feats = _feature_collection(pack_dir / "buildings.geojson")
    _require(
        len(building_feats) == manifest.building_count,
        f"buildings.geojson: {len(building_feats)} features, "
        f"manifest says {manifest.building_count}",
    )
    for index, feat in enumerate(building_feats):
        props = feat.get("properties", {})
        _require(
            BUILDING_KEYS <= set(props),
            f"buildings.geojson[{index}]: missing properties",
        )
        _require(
            props["id"] == index, f"buildings.geojson[{index}]: id must be {index}"
        )
    total_props = sum(int(f["properties"]["units"]) for f in building_feats)
    _require(
        total_props == manifest.property_count,
        f"buildings.geojson: {total_props} properties, manifest says {manifest.property_count}",
    )

    area_feats = _feature_collection(pack_dir / "areas.geojson")
    area_ids = [f["properties"].get("id") for f in area_feats]
    _require(
        all("name" in f["properties"] for f in area_feats),
        "areas.geojson: missing name",
    )
    _require(
        area_ids == [a.id for a in manifest.areas],
        "areas.geojson: ids do not match manifest.areas",
    )

    alignment_feats = _feature_collection(pack_dir / "alignments.geojson")
    banks = {}
    for feat in alignment_feats:
        props = feat.get("properties", {})
        _require(
            "bank" in props and "length_m" in props,
            "alignments.geojson: missing properties",
        )
        _require(props["bank"] in ("left", "right"), "alignments.geojson: bad bank")
        banks[props["bank"]] = props["length_m"]
    _require(
        banks == {b.bank: b.length_m for b in manifest.banks},
        "alignments.geojson: banks do not match manifest.banks",
    )

    defence_feats = _feature_collection(pack_dir / "defences_ea.geojson")
    for index, feat in enumerate(defence_feats):
        props = feat.get("properties", {})
        _require(
            DEFENCE_KEYS <= set(props),
            f"defences_ea.geojson[{index}]: missing properties",
        )
        _require(
            props["kind"] in DEFENCE_KINDS,
            f"defences_ea.geojson[{index}]: bad kind {props['kind']!r}",
        )
        _require(
            props["crest_m_aod"] is not None,
            f"defences_ea.geojson[{index}]: crest_m_aod is null",
        )
        _require(
            props["crest_source"] in CREST_SOURCES,
            f"defences_ea.geojson[{index}]: bad crest_source",
        )
        if "line_id" in props:
            line_id = props["line_id"]
            _require(
                isinstance(line_id, str)
                and bool(line_id)
                and line_id == line_id.strip(),
                f"defences_ea.geojson[{index}]: invalid line_id {line_id!r}",
            )


def _check_profiles(pack_dir: Path, pack: SitePack) -> None:
    profiles = BankProfiles.model_validate(_read_json(pack_dir / "bank_profiles.json"))
    manifest = pack.manifest
    _require(profiles.step_m > 0, "bank_profiles.json: step_m must be positive")
    bank_names = {b.bank for b in manifest.banks}
    _require(
        set(profiles.profiles) == bank_names,
        "bank_profiles.json: banks do not match manifest.banks",
    )
    setbacks = {str(s) for s in manifest.setbacks_m}
    for bank in manifest.banks:
        per_setback = profiles.profiles[bank.bank]
        _require(
            set(per_setback) == setbacks,
            f"bank_profiles.json: {bank.bank} setbacks do not match manifest.setbacks_m",
        )
        expected_len = len(np.arange(0.0, bank.length_m, profiles.step_m))
        for setback, values in per_setback.items():
            _require(
                len(values) == expected_len,
                f"bank_profiles.json: {bank.bank}/{setback} has {len(values)} "
                f"values, expected {expected_len}",
            )
            for value in values:
                _require(
                    value is None or math.isfinite(value),
                    f"bank_profiles.json: {bank.bank}/{setback} has a non-finite value",
                )


def _check_boundaries(pack: SitePack) -> None:
    channel = pack.channel
    rows, cols = pack.manifest.grid.rows, pack.manifest.grid.cols
    _require(len(pack.manifest.boundaries) > 0, "manifest: no boundaries")
    for boundary in pack.manifest.boundaries:
        edge = boundary.edge
        length = cols if edge in ("N", "S") else rows
        _require(
            0 <= boundary.start <= boundary.end < length,
            f"manifest: boundary {edge} [{boundary.start}, {boundary.end}] out of range",
        )
        span = _edge_vector(channel, edge)[boundary.start : boundary.end + 1]
        _require(
            bool(span.any()),
            f"manifest: boundary {edge} [{boundary.start}, {boundary.end}] "
            "does not lie on channel cells",
        )
        if boundary.kind == "inflow":
            _require(
                bool(span.all()),
                f"manifest: inflow boundary {edge} [{boundary.start}, {boundary.end}] "
                "includes non-channel cells",
            )
        if boundary.kind == "free":
            # SITES §6: free_slope = initial_slope (no downstream gauge).
            _require(
                boundary.free_slope is not None
                and math.isfinite(boundary.free_slope)
                and boundary.free_slope > 0
                and math.isclose(
                    boundary.free_slope, pack.manifest.initial_slope, rel_tol=1e-9
                ),
                f"manifest: free boundary {edge} [{boundary.start}, {boundary.end}] "
                f"free_slope {boundary.free_slope} must be positive and equal "
                f"initial_slope {pack.manifest.initial_slope}",
            )
        else:
            _require(
                boundary.free_slope is None,
                f"manifest: {boundary.kind} boundary {edge} "
                f"[{boundary.start}, {boundary.end}] must not set free_slope",
            )


def _check_events(pack_dir: Path, pack: SitePack) -> None:
    manifest = pack.manifest
    rows, cols = manifest.grid.rows, manifest.grid.cols
    events_dir = pack_dir / "events"
    _require(events_dir.is_dir(), "events/: missing directory")
    on_disk = sorted(path.stem for path in events_dir.glob("*.json"))
    _require(
        on_disk == sorted(manifest.events),
        f"events/: files {on_disk} do not match manifest.events {manifest.events}",
    )
    _require(
        set(manifest.validation_events) <= set(manifest.events),
        "manifest: validation_events not a subset of events",
    )
    _require(
        manifest.default_event in manifest.events,
        "manifest: default_event not in events",
    )

    for event_id in manifest.events:
        event = pack.events[event_id]
        _require(
            event.event_id == event_id, f"events/{event_id}.json: event_id mismatch"
        )
        series = event.series
        n = len(series.t_s)
        _require(n >= 2, f"events/{event_id}.json: series too short")
        _require(
            len(series.inflow_m3s) == n and len(series.stage_ref_m) == n,
            f"events/{event_id}.json: series arrays differ in length",
        )
        if series.stage_down_m is not None:
            _require(
                len(series.stage_down_m) == n,
                f"events/{event_id}.json: stage_down_m length mismatch",
            )
        t = np.asarray(series.t_s, dtype=np.float64)
        _require(
            bool(np.all(np.diff(t) > 0)), f"events/{event_id}.json: t_s not increasing"
        )
        for name, window in (
            ("screen_window", event.screen_window),
            ("full_window", event.full_window),
        ):
            _require(
                window.start_s < window.end_s,
                f"events/{event_id}.json: {name} start >= end",
            )
            _require(
                t[0] <= window.start_s and window.end_s <= t[-1],
                f"events/{event_id}.json: {name} lies outside the series",
            )

    outlines_dir = pack_dir / "outlines"
    outline_files = sorted(outlines_dir.glob("*.npy")) if outlines_dir.is_dir() else []
    for path in outline_files:
        _require(
            path.stem in manifest.events,
            f"outlines/{path.name}: unknown event",
        )
        _require(
            pack.events[path.stem].has_outline,
            f"outlines/{path.name}: event has has_outline=false",
        )
    for event_id in manifest.events:
        event = pack.events[event_id]
        if event.has_outline:
            path = outlines_dir / f"{event_id}.npy"
            _require(path.is_file(), f"outlines/{event_id}.npy: missing")
            array = pack.outlines[event_id]
            _require(
                array.dtype == np.bool_ and array.shape == (rows, cols),
                f"outlines/{event_id}.npy: expected bool {(rows, cols)}, "
                f"got {array.dtype} {array.shape}",
            )
    for event_id in manifest.validation_events:
        _require(
            pack.events[event_id].has_outline,
            f"manifest: validation event {event_id} has no outline",
        )


def _check_web(pack_dir: Path, pack: SitePack) -> None:
    web = pack_dir / "web"
    _require(web.is_dir(), "web/: missing directory")
    for name in WEB_FILES:
        _require((web / name).is_file(), f"web/{name}: missing")

    manifest = pack.manifest
    render = manifest.render_grid
    with Image.open(web / "basemap.png") as image:
        _require(
            image.size == (render.cols, render.rows),
            f"web/basemap.png: size {image.size}, expected {(render.cols, render.rows)}",
        )

    rows, cols = manifest.grid.rows, manifest.grid.cols
    dem_bytes = (web / "dem.bin").read_bytes()
    _require(
        len(dem_bytes) == rows * cols * 4,
        f"web/dem.bin: {len(dem_bytes)} bytes, expected {rows * cols * 4}",
    )
    dem_web = np.frombuffer(dem_bytes, dtype="<f4").reshape(rows, cols)
    _require(
        bool(np.array_equal(dem_web, pack.dem)),
        "web/dem.bin: does not match dem.npy",
    )
    dem2_bytes = (web / "dem_2m.bin").read_bytes()
    _require(
        len(dem2_bytes) == render.rows * render.cols * 4,
        f"web/dem_2m.bin: {len(dem2_bytes)} bytes, "
        f"expected {render.rows * render.cols * 4}",
    )

    web_buildings = _feature_collection(web / "buildings.geojson")
    _require(
        len(web_buildings) == len(pack.buildings),
        "web/buildings.geojson: building count mismatch",
    )
    cells = pack.building_cells
    for index, feat in enumerate(web_buildings):
        props = feat.get("properties", {})
        _require("cells" in props, f"web/buildings.geojson[{index}]: missing cells")
        expected = sorted(
            cells.bld_cells[cells.bld_ptr[index] : cells.bld_ptr[index + 1]].tolist()
        )
        _require(
            sorted(props["cells"]) == expected,
            f"web/buildings.geojson[{index}]: cells do not match building_cells.npz",
        )

    for name in ("alignments.geojson", "areas.geojson", "defences_ea.geojson"):
        _require(
            _read_json(web / name) == _read_json(pack_dir / name),
            f"web/{name}: differs from {name}",
        )

    for event_id, event in pack.events.items():
        path = web / f"outline_{event_id}.geojson"
        if event.has_outline:
            _require(path.is_file(), f"web/outline_{event_id}.geojson: missing")
            _feature_collection(path)
        else:
            _require(
                not path.exists(),
                f"web/outline_{event_id}.geojson: present for an event without an outline",
            )


def _dir_size(path: Path) -> int:
    return sum(p.stat().st_size for p in path.rglob("*") if p.is_file())


def _check(pack_dir: Path, pack: SitePack) -> CheckResult:
    _require(pack_dir.is_dir(), f"site pack not found: {pack_dir}")
    for name in ROOT_FILES:
        _require((pack_dir / name).is_file(), f"{name}: missing")

    _check_arrays(pack)
    _check_building_cells(pack_dir, pack)
    _check_geojson(pack_dir, pack)
    _check_profiles(pack_dir, pack)
    _check_boundaries(pack)
    _check_events(pack_dir, pack)
    _check_web(pack_dir, pack)

    size = _dir_size(pack_dir)
    _require(
        size <= MAX_PACK_BYTES,
        f"site pack is {size} bytes (limit {MAX_PACK_BYTES})",
    )

    manifest = pack.manifest
    return CheckResult(
        site_id=manifest.site_id,
        cells=manifest.grid.rows * manifest.grid.cols,
        channel_pct=float(100.0 * pack.channel.mean()),
        buildings=len(pack.buildings),
        properties=sum(int(b["units"]) for b in pack.buildings),
        areas=len(pack.areas),
        events=len(pack.events),
        outline_cells=sum(int(outline.sum()) for outline in pack.outlines.values()),
        area_counts=tuple(
            (area.id, area.building_count, area.property_count)
            for area in manifest.areas
        ),
    )


def check_path(pack_dir: Path) -> CheckResult:
    """Validate the pack in an explicit directory."""
    pack_dir = Path(pack_dir)
    _require(pack_dir.is_dir(), f"site pack not found: {pack_dir}")
    return _check(pack_dir, load_path(pack_dir))


def check(site_id: str) -> CheckResult:
    """Validate ``sitepacks/<site_id>/`` through the cached loader."""
    pack_dir = SITEPACKS_ROOT / site_id
    _require(pack_dir.is_dir(), f"site pack not found: {pack_dir}")
    return _check(pack_dir, load(site_id))
