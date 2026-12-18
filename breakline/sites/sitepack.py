"""Site pack loader (CONTRACTS §2, SITES §4)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import cache
from pathlib import Path

import numpy as np
from shapely.geometry import LineString, MultiPolygon, Polygon, shape

from breakline.contracts import Bank, BankProfiles, Event, SiteManifest

SITEPACKS_ROOT = Path(__file__).resolve().parents[2] / "sitepacks"


@dataclass(frozen=True)
class BuildingCells:
    """CSR view of the building <-> flat cell pairs."""

    bld_ptr: np.ndarray
    bld_cells: np.ndarray


@dataclass(frozen=True, eq=False)
class SitePack:
    manifest: SiteManifest
    dem: np.ndarray
    channel: np.ndarray
    chan_dist: np.ndarray
    building_cells: BuildingCells
    buildings: list[dict]
    building_geometries: list[Polygon | MultiPolygon]
    areas: list[dict]
    area_geometries: dict[str, Polygon | MultiPolygon]
    banks: dict[Bank, LineString]
    profiles: BankProfiles
    events: dict[str, Event]
    outlines: dict[str, np.ndarray]
    defences_ea: list[dict]


def _read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _load_building_cells(path: Path, n_buildings: int) -> BuildingCells:
    with np.load(path) as data:
        building = data["building"].astype(np.int64)
        cell = data["cell"].astype(np.int64)
    order = np.lexsort((cell, building))
    building = building[order]
    cell = cell[order]
    counts = np.bincount(building, minlength=n_buildings)
    ptr = np.zeros(n_buildings + 1, dtype=np.int64)
    np.cumsum(counts, out=ptr[1:])
    return BuildingCells(bld_ptr=ptr, bld_cells=cell.astype(np.int32))


def load_path(pack_dir: Path) -> SitePack:
    """Load a site pack from an explicit directory."""
    pack_dir = Path(pack_dir)
    manifest = SiteManifest.model_validate(_read_json(pack_dir / "manifest.json"))

    dem = np.load(pack_dir / "dem.npy")
    channel = np.load(pack_dir / "channel.npy")
    chan_dist = np.load(pack_dir / "chan_dist.npy")

    buildings_doc = _read_json(pack_dir / "buildings.geojson")
    buildings = [dict(feat["properties"]) for feat in buildings_doc["features"]]
    building_geometries = [
        shape(feat["geometry"]) for feat in buildings_doc["features"]
    ]
    building_cells = _load_building_cells(
        pack_dir / "building_cells.npz", len(buildings)
    )

    areas_doc = _read_json(pack_dir / "areas.geojson")
    areas = [dict(feat["properties"]) for feat in areas_doc["features"]]
    area_geometries = {
        feat["properties"]["id"]: shape(feat["geometry"])
        for feat in areas_doc["features"]
    }

    alignments_doc = _read_json(pack_dir / "alignments.geojson")
    banks: dict[Bank, LineString] = {}
    for feat in alignments_doc["features"]:
        bank = feat["properties"]["bank"]
        banks[bank] = shape(feat["geometry"])

    profiles = BankProfiles.model_validate(_read_json(pack_dir / "bank_profiles.json"))

    events: dict[str, Event] = {}
    for event_id in manifest.events:
        events[event_id] = Event.model_validate(
            _read_json(pack_dir / "events" / f"{event_id}.json")
        )

    outlines: dict[str, np.ndarray] = {}
    outlines_dir = pack_dir / "outlines"
    if outlines_dir.is_dir():
        for path in sorted(outlines_dir.glob("*.npy")):
            outlines[path.stem] = np.load(path)

    defences_doc = _read_json(pack_dir / "defences_ea.geojson")
    defences_ea = []
    for feat in defences_doc["features"]:
        entry = dict(feat["properties"])
        entry["geometry"] = shape(feat["geometry"])
        defences_ea.append(entry)

    return SitePack(
        manifest=manifest,
        dem=dem,
        channel=channel,
        chan_dist=chan_dist,
        building_cells=building_cells,
        buildings=buildings,
        building_geometries=building_geometries,
        areas=areas,
        area_geometries=area_geometries,
        banks=banks,
        profiles=profiles,
        events=events,
        outlines=outlines,
        defences_ea=defences_ea,
    )


@cache
def load(site_id: str) -> SitePack:
    """Load and cache ``sitepacks/<site_id>/``."""
    return load_path(SITEPACKS_ROOT / site_id)
