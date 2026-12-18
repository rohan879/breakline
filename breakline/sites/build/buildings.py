"""Buildings step: OS OpenMap Local footprints and OS Open UPRN counts (SITES §4.6)."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pyogrio
from rasterio.features import rasterize
from rasterio.transform import from_origin
from rasterio.windows import Window, transform as window_transform
from scipy.ndimage import distance_transform_edt
from shapely import STRtree
from shapely.geometry import Point, box, mapping, shape

from breakline.contracts import GridSpec

MIN_FOOTPRINT_M2 = 10.0
FLOOR_ABOVE_GROUND_M = 0.20


@dataclass(frozen=True)
class BuildingResult:
    features: list[dict]  # GeoJSON features with properties (no `cells`)
    building_ids: np.ndarray  # int32 COO building index
    cell_ids: np.ndarray  # int32 COO flat cell index


def _building_layer_path(oml_zip: Path, tile: str) -> str:
    return (
        f"/vsizip/{Path(oml_zip).resolve()}/"
        f"OS OpenMap Local (ESRI Shape File) {tile}/data/{tile}_Building.shp"
    )


def read_footprints(
    oml_zip: Path, tile: str, bbox: tuple[float, float, float, float]
) -> list:
    """Read, clip to bbox and filter OpenMap Local building polygons."""
    path = _building_layer_path(oml_zip, tile)
    frame = pyogrio.read_dataframe(path, bbox=bbox)
    clip = box(*bbox)
    polygons = []
    for geometry in frame.geometry:
        if geometry is None or geometry.is_empty:
            continue
        clipped = geometry.intersection(clip)
        if clipped.is_empty or clipped.area < MIN_FOOTPRINT_M2:
            continue
        polygons.append(clipped)
    return polygons


def read_uprns(uprn_csv: Path) -> np.ndarray:
    """Read UPRN points (X_COORDINATE, Y_COORDINATE) from the cached CSV."""
    xs: list[float] = []
    ys: list[float] = []
    with Path(uprn_csv).open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            xs.append(float(row["X_COORDINATE"]))
            ys.append(float(row["Y_COORDINATE"]))
    return np.column_stack([np.asarray(xs), np.asarray(ys)]) if xs else np.empty((0, 2))


def _median_dtm_in_polygon(
    dtm: np.ndarray, transform, polygon
) -> float:
    """Median of the 1 m DTM pixels whose centre lies inside ``polygon``."""
    minx, miny, maxx, maxy = polygon.bounds
    window = Window.from_slices(
        (max(0, int(np.floor((transform.f - maxy)))), min(dtm.shape[0], int(np.ceil(transform.f - miny)))),
        (max(0, int(np.floor(minx - transform.c))), min(dtm.shape[1], int(np.ceil(maxx - transform.c)))),
    )
    if window.height < 1 or window.width < 1:
        return float("nan")
    sub_transform = window_transform(window, transform)
    mask = rasterize(
        [(polygon, 1)],
        out_shape=(int(window.height), int(window.width)),
        transform=sub_transform,
        fill=0,
        all_touched=False,
        dtype="uint8",
    ).astype(bool)
    rows = slice(int(window.row_off), int(window.row_off + window.height))
    cols = slice(int(window.col_off), int(window.col_off + window.width))
    values = dtm[rows, cols][mask]
    if values.size:
        return float(np.median(values))
    # Degenerate: polygon too small to contain a pixel centre; use the nearest one.
    row = int(np.clip(np.floor(transform.f - polygon.centroid.y), 0, dtm.shape[0] - 1))
    col = int(np.clip(np.floor(polygon.centroid.x - transform.c), 0, dtm.shape[1] - 1))
    return float(dtm[row, col])


def _rasterise_cells(
    polygons: list, channel: np.ndarray, grid: GridSpec
) -> tuple[np.ndarray, np.ndarray]:
    """Rasterise each footprint on the 8 m grid, dropping channel cells.

    Footprints are rasterised one at a time, so a cell touched by two
    buildings is linked to both.
    """
    transform = from_origin(grid.x0, grid.y_top, grid.dx, grid.dx)
    flat_channel = channel.ravel()
    _, nearest = distance_transform_edt(channel, return_indices=True)
    nearest_flat = nearest[0].ravel() * grid.cols + nearest[1].ravel()

    building_ids: list[int] = []
    cell_ids: list[int] = []
    for index, polygon in enumerate(polygons):
        raster = rasterize(
            [(polygon, 1)],
            out_shape=(grid.rows, grid.cols),
            transform=transform,
            fill=0,
            all_touched=True,
            dtype="uint8",
        )
        cells = np.flatnonzero(raster.ravel())
        cells = cells[~flat_channel[cells]]
        if len(cells) == 0:
            centroid = polygon.centroid
            c = int(np.clip((centroid.x - grid.x0) // grid.dx, 0, grid.cols - 1))
            r = int(np.clip((grid.y_top - centroid.y) // grid.dx, 0, grid.rows - 1))
            cells = np.array([int(nearest_flat[r * grid.cols + c])], dtype=np.int64)
        for cell in sorted(int(v) for v in cells):
            building_ids.append(index)
            cell_ids.append(cell)
    return (
        np.array(building_ids, dtype=np.int32),
        np.array(cell_ids, dtype=np.int32),
    )


def build_buildings(
    *,
    oml_zip: Path,
    tile: str,
    bbox: tuple[float, float, float, float],
    uprn_csv: Path,
    dtm: np.ndarray,
    dtm_transform,
    grid: GridSpec,
    channel: np.ndarray,
    areas: list[tuple[str, object]] | None = None,
) -> BuildingResult:
    """Build building features, UPRN counts, ground levels and cell mapping."""
    polygons = read_footprints(oml_zip, tile, bbox)
    uprn_xy = read_uprns(uprn_csv)
    points = [Point(x, y) for x, y in uprn_xy.tolist()]
    tree = STRtree(polygons) if polygons else None
    units_by_polygon = [0] * len(polygons)
    if tree is not None and points:
        point_idx, poly_idx = tree.query(points, predicate="within")
        for p in poly_idx.tolist():
            units_by_polygon[int(p)] += 1
        del point_idx

    area_polygons = [(area_id, polygon) for area_id, polygon in (areas or [])]
    area_tree = STRtree([polygon for _, polygon in area_polygons]) if area_polygons else None

    features: list[dict] = []
    for index, polygon in enumerate(polygons):
        ground = round(_median_dtm_in_polygon(dtm, dtm_transform, polygon), 3)
        centroid = polygon.centroid
        area_id = None
        if area_tree is not None:
            hits = area_tree.query(centroid, predicate="within")
            if len(hits):
                area_id = area_polygons[int(hits[0])][0]
        features.append(
            {
                "type": "Feature",
                "properties": {
                    "id": index,
                    "units": units_by_polygon[index],
                    "area_id": area_id,
                    "ground_m_aod": ground,
                    "floor_m_aod": round(ground + FLOOR_ABOVE_GROUND_M, 3),
                    "footprint_m2": round(float(polygon.area), 3),
                },
                "geometry": mapping(polygon),
            }
        )
    building_ids, cell_ids = _rasterise_cells(polygons, channel, grid)
    return BuildingResult(
        features=features, building_ids=building_ids, cell_ids=cell_ids
    )
