"""Deterministic tiny synthetic site (SITES §7)."""

from __future__ import annotations

import io
import json
import shutil
import zipfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
from rasterio.features import rasterize
from rasterio.transform import from_origin
from scipy.ndimage import distance_transform_edt
from shapely.geometry import LineString, Point, mapping, shape

from breakline.contracts import (
    AreaInfo,
    BankInfo,
    BankProfiles,
    ClimateAllowance,
    Event,
    EventSeries,
    GaugeInfo,
    GridSpec,
    RatingCurve,
    Window,
)
from breakline.sites.build.manifest import build_manifest, compute_boundaries, write_manifest
from breakline.sites.build.profiles import sample_ground
from breakline.sites.build.web import write_web

SITEPACKS_ROOT = Path(__file__).resolve().parents[3] / "sitepacks"

ROWS = 40
COLS = 60
DX = 8.0
X0 = 0.0
Y_TOP = 320.0
RENDER_DX = 2.0

CHANNEL_CENTRE_COL = 29.5
CHANNEL_HALF_WIDTH_CELLS = 3
BED_DEPTH_M = 0.0
INITIAL_SLOPE = 4e-4
SETBACKS_M = [0, 16, 32]
PROFILE_STEP_M = 25.0

GAUGE_XY = (240.0, 156.0)
RATING_Z0 = 14.5
RATING_A = 0.25
RATING_B = 0.5

EVENT_ID = "synth"
EVENT_BASE_UTC = datetime(2000, 1, 1, tzinfo=UTC)
EVENT_PEAK_S = 21600.0
EVENT_END_S = 43200.0
EVENT_STEP_S = 900.0
EVENT_PEAK_INFLOW = 400.0
EVENT_MIN_INFLOW = 50.0

EAST_CELLS = [(12, 40), (12, 43), (12, 46), (15, 40), (15, 43), (15, 46)]
WEST_CELLS = [(24, 14), (24, 17), (24, 20), (27, 14), (27, 17), (27, 20)]

EAST_AREA_COORDS = [
    (310.0, 186.0),
    (386.0, 186.0),
    (386.0, 230.0),
    (310.0, 230.0),
    (310.0, 186.0),
]
WEST_AREA_COORDS = [
    (100.0, 90.0),
    (180.0, 90.0),
    (180.0, 134.0),
    (100.0, 134.0),
    (100.0, 90.0),
]

BUILDING_SIZE_M = 10.0
FLOOR_ABOVE_GROUND_M = 0.20


def _grid() -> GridSpec:
    return GridSpec(rows=ROWS, cols=COLS, dx=DX, x0=X0, y_top=Y_TOP)


def _render_grid() -> GridSpec:
    return GridSpec(
        rows=int(ROWS * DX / RENDER_DX),
        cols=int(COLS * DX / RENDER_DX),
        dx=RENDER_DX,
        x0=X0,
        y_top=Y_TOP,
    )


def _cell_centre(r: int, c: int) -> tuple[float, float]:
    return (X0 + (c + 0.5) * DX, Y_TOP - (r + 0.5) * DX)


def _terrain(grid: GridSpec) -> tuple[np.ndarray, np.ndarray]:
    r = np.arange(grid.rows, dtype=np.float64)[:, None]
    c = np.arange(grid.cols, dtype=np.float64)[None, :]
    d = np.abs(c - CHANNEL_CENTRE_COL) * grid.dx
    channel = np.broadcast_to(
        np.abs(np.arange(grid.cols) - CHANNEL_CENTRE_COL) <= CHANNEL_HALF_WIDTH_CELLS,
        (grid.rows, grid.cols),
    ).copy()
    z_channel = 15.0 - 0.0032 * r
    z_floodplain = 18.0 - 0.0032 * r + 0.012 * np.maximum(0.0, d - 24.0)
    dem = np.where(channel, z_channel, z_floodplain)
    return dem.astype(np.float32), channel.astype(bool)


def _chan_dist(grid: GridSpec, channel: np.ndarray, gauge_xy: tuple[float, float]) -> np.ndarray:
    rows_y = Y_TOP - (np.arange(grid.rows) + 0.5) * DX
    values = (gauge_xy[1] - rows_y).astype(np.float32)[:, None]
    dist = np.full((grid.rows, grid.cols), np.nan, dtype=np.float32)
    dist[channel] = np.broadcast_to(values, (grid.rows, grid.cols))[channel]
    return dist


def _bank_lines(
    grid: GridSpec, channel: np.ndarray
) -> tuple[LineString, LineString]:
    """Straight N-S bank lines at the outer faces of the channel cells."""
    channel_cols = np.flatnonzero(channel.any(axis=0))
    c_min = int(channel_cols[0])
    c_max = int(channel_cols[-1])
    y_bottom = grid.y_top - grid.rows * grid.dx
    left_x = grid.x0 + (c_max + 1) * grid.dx
    right_x = grid.x0 + c_min * grid.dx
    left = LineString([(left_x, grid.y_top), (left_x, y_bottom)])
    right = LineString([(right_x, grid.y_top), (right_x, y_bottom)])
    return left, right


def _bank_profiles(
    dem: np.ndarray,
    channel: np.ndarray,
    grid: GridSpec,
    banks: dict[str, LineString],
    setbacks_m: list[int],
) -> BankProfiles:
    profiles: dict[str, dict[str, list[float | None]]] = {}
    for bank in ("left", "right"):
        line = banks[bank]
        x_bank = line.coords[0][0]
        sign = 1.0 if bank == "left" else -1.0
        chainages = np.arange(0.0, line.length, PROFILE_STEP_M)
        per_setback: dict[str, list[float | None]] = {}
        for setback in setbacks_m:
            x = x_bank + sign * setback
            values: list[float | None] = []
            for chainage in chainages:
                y = grid.y_top - float(chainage)
                value = sample_ground(dem, channel, grid, x, y)
                values.append(None if value is None else round(value, 3))
            per_setback[str(setback)] = values
        profiles[bank] = per_setback
    return BankProfiles(step_m=PROFILE_STEP_M, profiles=profiles)


def _buildings(grid: GridSpec, dem: np.ndarray) -> list[dict]:
    features: list[dict] = []
    for area_id, cells in (("east", EAST_CELLS), ("west", WEST_CELLS)):
        for r, c in cells:
            cx, cy = _cell_centre(r, c)
            half = BUILDING_SIZE_M / 2.0
            ground = round(float(dem[r, c]), 3)
            features.append(
                {
                    "type": "Feature",
                    "properties": {
                        "id": len(features),
                        "units": 1,
                        "area_id": area_id,
                        "ground_m_aod": ground,
                        "floor_m_aod": round(ground + FLOOR_ABOVE_GROUND_M, 3),
                        "footprint_m2": round(BUILDING_SIZE_M * BUILDING_SIZE_M, 3),
                    },
                    "geometry": {
                        "type": "Polygon",
                        "coordinates": [
                            [
                                [cx - half, cy - half],
                                [cx + half, cy - half],
                                [cx + half, cy + half],
                                [cx - half, cy + half],
                                [cx - half, cy - half],
                            ]
                        ],
                    },
                }
            )
    return features


def _building_cells(
    buildings: list[dict], channel: np.ndarray, grid: GridSpec
) -> tuple[np.ndarray, np.ndarray]:
    transform = from_origin(grid.x0, grid.y_top, grid.dx, grid.dx)
    shapes = [(shape(feat["geometry"]), index + 1) for index, feat in enumerate(buildings)]
    raster = rasterize(
        shapes,
        out_shape=(grid.rows, grid.cols),
        transform=transform,
        fill=0,
        all_touched=True,
        dtype="int32",
    )
    flat_channel = channel.ravel()
    _, nearest_indices = distance_transform_edt(channel, return_indices=True)
    nearest_flat = (
        nearest_indices[0].ravel() * grid.cols + nearest_indices[1].ravel()
    )

    building_ids: list[int] = []
    cell_ids: list[int] = []
    for index, feat in enumerate(buildings):
        cells = np.flatnonzero(raster.ravel() == index + 1)
        cells = cells[~flat_channel[cells]]
        if len(cells) == 0:
            # No cell left: take the nearest non-channel cell to the centroid.
            centroid = shape(feat["geometry"]).centroid
            c = int((centroid.x - grid.x0) // grid.dx)
            r = int((grid.y_top - centroid.y) // grid.dx)
            c = min(max(c, 0), grid.cols - 1)
            r = min(max(r, 0), grid.rows - 1)
            cells = np.array([int(nearest_flat[r * grid.cols + c])], dtype=np.int64)
        for cell in sorted(int(v) for v in cells):
            building_ids.append(index)
            cell_ids.append(cell)
    return (
        np.array(building_ids, dtype=np.int32),
        np.array(cell_ids, dtype=np.int32),
    )


def _areas(
    buildings: list[dict], banks: dict[str, LineString]
) -> tuple[dict, list[AreaInfo]]:
    definitions = [
        ("east", "East", EAST_AREA_COORDS),
        ("west", "West", WEST_AREA_COORDS),
    ]
    features: list[dict] = []
    infos: list[AreaInfo] = []
    for area_id, name, coords in definitions:
        polygon = shape({"type": "Polygon", "coordinates": [coords]})
        centroid = polygon.centroid
        bank = min(
            ("left", "right"),
            key=lambda key: banks[key].distance(centroid),
        )
        chainages = [banks[bank].project(Point(vertex)) for vertex in coords]
        members = [b for b in buildings if b["properties"]["area_id"] == area_id]
        infos.append(
            AreaInfo(
                id=area_id,
                name=name,
                building_count=len(members),
                property_count=sum(int(b["properties"]["units"]) for b in members),
                bank=bank,
                chainage_m=(round(min(chainages), 3), round(max(chainages), 3)),
            )
        )
        features.append(
            {
                "type": "Feature",
                "properties": {"id": area_id, "name": name},
                "geometry": mapping(polygon),
            }
        )
    return {"type": "FeatureCollection", "features": features}, infos


def _rating_stage(q: float) -> float:
    return RATING_Z0 + RATING_A * q**RATING_B


def _inflow(t_s: float) -> float:
    return EVENT_MIN_INFLOW + (EVENT_PEAK_INFLOW - EVENT_MIN_INFLOW) * (
        1.0 - abs(t_s - EVENT_PEAK_S) / EVENT_PEAK_S
    )


def _event(chan_dist: np.ndarray, channel: np.ndarray) -> Event:
    times = [float(t) for t in np.arange(0.0, EVENT_END_S + EVENT_STEP_S, EVENT_STEP_S)]
    q = [_inflow(t) for t in times]
    stage_ref = [round(_rating_stage(value), 3) for value in q]
    outflow_dist = float(np.nanmean(chan_dist[-1, channel[-1]]))
    stage_down = [
        round(_rating_stage(value) - INITIAL_SLOPE * outflow_dist, 3) for value in q
    ]
    peak_utc = (EVENT_BASE_UTC + timedelta(seconds=EVENT_PEAK_S)).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )
    return Event(
        event_id=EVENT_ID,
        label="Synthetic",
        start_utc=EVENT_BASE_UTC.strftime("%Y-%m-%dT%H:%M:%SZ"),
        peak_utc=peak_utc,
        peak_inflow_m3s=EVENT_PEAK_INFLOW,
        series=EventSeries(
            t_s=times,
            inflow_m3s=[round(value, 3) for value in q],
            stage_ref_m=stage_ref,
            stage_down_m=stage_down,
        ),
        screen_window=Window(start_s=3600.0, end_s=25200.0),
        full_window=Window(start_s=0.0, end_s=EVENT_END_S),
        has_outline=False,
        source="synthetic",
    )


def _write_json(path: Path, obj: object) -> None:
    path.write_text(json.dumps(obj, indent=2) + "\n", encoding="utf-8")


def _write_npz(path: Path, **arrays: np.ndarray) -> None:
    """Write an uncompressed .npz with fixed timestamps (byte-identical rebuilds)."""
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_STORED) as archive:
        for name, array in arrays.items():
            info = zipfile.ZipInfo(f"{name}.npy", date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_STORED
            buffer = io.BytesIO()
            np.lib.format.write_array(
                buffer, np.ascontiguousarray(array), allow_pickle=False
            )
            archive.writestr(info, buffer.getvalue())


def build_tiny(out_dir: Path | None = None) -> Path:
    """Build the tiny site pack and return its directory."""
    if out_dir is None:
        out_dir = SITEPACKS_ROOT / "tiny"
    out_dir = Path(out_dir)
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True)

    grid = _grid()
    render_grid = _render_grid()

    dem, channel = _terrain(grid)
    chan_dist = _chan_dist(grid, channel, GAUGE_XY)
    left_bank, right_bank = _bank_lines(grid, channel)
    banks = {"left": left_bank, "right": right_bank}
    profiles = _bank_profiles(dem, channel, grid, banks, SETBACKS_M)
    buildings = _buildings(grid, dem)
    building_ids, cell_ids = _building_cells(buildings, channel, grid)
    areas_geojson, area_infos = _areas(buildings, banks)
    event = _event(chan_dist, channel)

    alignments = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {"bank": bank, "length_m": round(banks[bank].length, 3)},
                "geometry": mapping(banks[bank]),
            }
            for bank in ("left", "right")
        ],
    }
    buildings_geojson = {"type": "FeatureCollection", "features": buildings}
    defences_ea = {"type": "FeatureCollection", "features": []}

    boundaries = compute_boundaries(
        channel,
        flow_axis="NS",
        inflow_edge="N",
        outflow_edge="S",
        outflow_kind="stage",
        outflow_pad_cells=0,
    )
    manifest = build_manifest(
        site_id="tiny",
        name="Tiny",
        river="Synthetic",
        grid=grid,
        render_grid=render_grid,
        boundaries=boundaries,
        manning_n=0.035,
        bed_depth_m=BED_DEPTH_M,
        initial_slope=INITIAL_SLOPE,
        active_max_z=30.0,
        max_depth_m=10.0,
        dt_s=0.45,
        rating=RatingCurve(z0=RATING_Z0, a=RATING_A, b=RATING_B),
        gauge=GaugeInfo(
            station_id="synthetic",
            name="Synthetic",
            xy=GAUGE_XY,
            level_datum_m_aod=0.0,
        ),
        climate_allowances=[ClimateAllowance(label="synthetic +20%", uplift_pct=20.0)],
        banks=[BankInfo(bank=bank, length_m=round(banks[bank].length, 3)) for bank in ("left", "right")],
        setbacks_m=list(SETBACKS_M),
        areas=area_infos,
        events=[EVENT_ID],
        validation_events=[],
        default_event=EVENT_ID,
        building_count=len(buildings),
        property_count=sum(int(b["properties"]["units"]) for b in buildings),
        attribution=["Synthetic test site; no third-party data."],
        limitations=["Synthetic site for tests and development; not real terrain."],
    )

    write_manifest(out_dir, manifest)
    np.save(out_dir / "dem.npy", dem.astype(np.float32))
    np.save(out_dir / "channel.npy", channel.astype(bool))
    np.save(out_dir / "chan_dist.npy", chan_dist.astype(np.float32))
    _write_npz(
        out_dir / "building_cells.npz",
        building=building_ids.astype(np.int32),
        cell=cell_ids.astype(np.int32),
    )
    _write_json(out_dir / "buildings.geojson", buildings_geojson)
    _write_json(out_dir / "areas.geojson", areas_geojson)
    _write_json(out_dir / "alignments.geojson", alignments)
    _write_json(out_dir / "bank_profiles.json", profiles.model_dump(mode="json"))
    _write_json(out_dir / "defences_ea.geojson", defences_ea)

    events_dir = out_dir / "events"
    events_dir.mkdir()
    _write_json(events_dir / f"{EVENT_ID}.json", event.model_dump(mode="json"))

    render_dem = np.repeat(
        np.repeat(dem, int(grid.dx / render_grid.dx), axis=0),
        int(grid.dx / render_grid.dx),
        axis=1,
    ).astype(np.float32)
    write_web(
        out_dir / "web",
        grid=grid,
        render_grid=render_grid,
        dem=dem,
        render_dem=render_dem,
        channel=channel,
        buildings=buildings,
        building_cells=(building_ids, cell_ids),
        alignments=alignments,
        areas=areas_geojson,
        defences_ea=defences_ea,
        outlines={},
    )
    return out_dir
