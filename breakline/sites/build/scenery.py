"""Scenery assets for the 3D stage (trees, real heights, roads, bridge, context hills).

All of it is for orientation only: the flood simulation stays on the 8 m grid.
Sources: EA LiDAR Composite 1 m DSM (first and last return) and DTM via the
same ArcGIS ImageServer export used by ``sources/lidar.py``, and OpenStreetMap
via the OSM API. Raw downloads are cached under ``var/cache/scenery/<site>/``.
"""

from __future__ import annotations

import json
import math
import time
from pathlib import Path
from typing import Any

import httpx
import numpy as np
import rasterio
from pyproj import Transformer
from rasterio.features import rasterize
from rasterio.transform import from_origin
from scipy import ndimage
from shapely.geometry import LineString, box, shape

from breakline.sites.config_model import load_config
from breakline.sites.sources import bbox_wgs84, download, is_cached, write_meta
from breakline.sites.sources.lidar import (
    MAX_REQUEST_PX,
    TILE_SIZE_M,
    fetch as fetch_dtm,
)

SITEPACKS_ROOT = Path(__file__).resolve().parents[3] / "sitepacks"
CACHE_ROOT = Path("var/cache/scenery")
OSM_ATTRIBUTION = "© OpenStreetMap contributors"
EA_ATTRIBUTION = (
    "Contains Environment Agency information © Environment Agency and/or database right"
)

DSM_SERVICES = {
    "lz": (
        "https://utility.arcgis.com/usrsvcs/servers/"
        "5a412eedf4604138aeb82a0fced552ce/rest/services/LIDAR/"
        "LIDAR_Composite_1m_LZ_DSM/ImageServer/exportImage"
    ),
    "fz": (
        "https://utility.arcgis.com/usrsvcs/servers/"
        "5b0eefaf165d46699a2e844c4d074971/rest/services/LIDAR/"
        "LIDAR_Composite_1m_FZ_DSM/ImageServer/exportImage"
    ),
}
DTM_EXPORT_URL = (
    "https://utility.arcgis.com/usrsvcs/servers/"
    "f9c4694d7d5140638536c4afe4119e6d/rest/services/LIDAR/"
    "LIDAR_Composite_1m_DTM/ImageServer/exportImage"
)
OVERPASS_URLS = (
    "https://overpass-api.de/api/interpreter",
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
)
OVERPASS_QUERY = (
    "[out:json][timeout:60];("
    'way["highway"]({s},{w},{n},{e});'
    'way["railway"]({s},{w},{n},{e});'
    'way["bridge"]({s},{w},{n},{e});'
    ");out body;>;out skel qt;"
)
CONTEXT_MARGIN_M = 3000.0
CONTEXT_DX_M = 25.0

HEIGHT_PERCENTILE = 90.0
HEIGHT_MIN_M = 2.5
HEIGHT_MAX_M = 30.0
HEIGHT_DEFAULT_M = 6.0
TREE_MIN_M = 3.0
TREE_GARDEN_MIN_M = 6.0
TREE_GARDEN_DENSITY = 0.35
TREE_DENSITY_WINDOW_M = 15
TREE_MAX_COUNT = 2500
TREE_MIN_CELL_M = 4
TREE_GARDEN_CELL_M = 8

ROAD_WIDTHS = {
    "motorway": 8.0,
    "trunk": 8.0,
    "primary": 7.0,
    "secondary": 6.5,
    "tertiary": 5.5,
    "unclassified": 4.5,
    "residential": 4.5,
    "living_street": 4.0,
    "service": 3.0,
}
RAIL_WIDTH_M = 3.5
BRIDGE_WIDTHS = {"road": 8.0, "rail": 4.0, "foot": 2.5}


# ---------------------------------------------------------------- fetching


def _export_url(
    url: str, bbox: tuple[float, float, float, float], width: int, height: int
) -> str:
    params = {
        "bbox": ",".join(f"{v:g}" for v in bbox),
        "bboxSR": "27700",
        "imageSR": "27700",
        "size": f"{width},{height}",
        "format": "tiff",
        "pixelType": "F32",
        "renderingRule": json.dumps({"rasterFunction": "None"}),
        "f": "image",
    }
    return str(httpx.URL(url, params=params))


def fetch_raster(
    url: str,
    bbox: tuple[float, float, float, float],
    dest: Path,
    *,
    dx: float = 1.0,
    refresh: bool = False,
) -> Path:
    """Fetch an EA LiDAR exportImage raster for bbox at dx metres, cached."""
    dest = Path(dest)
    if is_cached(dest, refresh=refresh):
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    width_m = bbox[2] - bbox[0]
    height_m = bbox[3] - bbox[1]
    if width_m / dx <= MAX_REQUEST_PX and height_m / dx <= MAX_REQUEST_PX:
        width = max(1, int(round(width_m / dx)))
        height = max(1, int(round(height_m / dx)))
        link = _export_url(url, bbox, width, height)
        download(link, dest)
        write_meta(dest, link)
        return dest

    from rasterio.merge import merge

    step = max(TILE_SIZE_M, dx * 1000)
    tiles: list[Path] = []
    nx = max(1, math.ceil(width_m / step))
    ny = max(1, math.ceil(height_m / step))
    for iy in range(ny):
        for ix in range(nx):
            tile = (
                bbox[0] + ix * step,
                bbox[1] + iy * step,
                min(bbox[0] + (ix + 1) * step, bbox[2]),
                min(bbox[1] + (iy + 1) * step, bbox[3]),
            )
            tile_dest = dest.with_name(f"{dest.stem}_{ix}_{iy}{dest.suffix}")
            if refresh or not tile_dest.exists():
                tw = max(1, int(round((tile[2] - tile[0]) / dx)))
                th = max(1, int(round((tile[3] - tile[1]) / dx)))
                download(_export_url(url, tile, tw, th), tile_dest)
            tiles.append(tile_dest)
    sources = [rasterio.open(p) for p in tiles]
    try:
        mosaic, transform = merge(sources)
        profile = sources[0].profile.copy()
        profile.update(
            driver="GTiff",
            width=mosaic.shape[2],
            height=mosaic.shape[1],
            transform=transform,
            count=1,
        )
        with rasterio.open(dest, "w", **profile) as dst:
            dst.write(mosaic[:1])
    finally:
        for src in sources:
            src.close()
    write_meta(dest, url)
    return dest


def fetch_osm(
    bbox: tuple[float, float, float, float], dest: Path, *, refresh: bool = False
) -> Path:
    """Fetch OSM ways in an EPSG:27700 bbox from the Overpass API, cached."""
    dest = Path(dest)
    if is_cached(dest, refresh=refresh):
        return dest
    lon0, lat0, lon1, lat1 = bbox_wgs84(bbox)
    query = OVERPASS_QUERY.format(
        s=f"{lat0:.6f}", w=f"{lon0:.6f}", n=f"{lat1:.6f}", e=f"{lon1:.6f}"
    )
    dest.parent.mkdir(parents=True, exist_ok=True)
    last_error: Exception | None = None
    for url in OVERPASS_URLS:
        for attempt in range(3):
            try:
                response = httpx.post(
                    url,
                    data={"data": query},
                    headers={"User-Agent": "breakline-scenery/1.0"},
                    timeout=180.0,
                )
                response.raise_for_status()
                payload = response.json()
                if "elements" not in payload:
                    raise ValueError("unexpected Overpass response")
                dest.write_bytes(response.content)
                write_meta(dest, url)
                return dest
            except (httpx.HTTPError, ValueError) as exc:
                last_error = exc
                time.sleep(2.0 * (attempt + 1))
    raise RuntimeError(f"Overpass fetch failed: {last_error}")


# ---------------------------------------------------------------- extraction


def building_heights(
    dsm: np.ndarray,
    dtm: np.ndarray,
    transform: Any,
    features: list[dict[str, Any]],
    *,
    percentile: float = HEIGHT_PERCENTILE,
    min_m: float = HEIGHT_MIN_M,
    max_m: float = HEIGHT_MAX_M,
    default_m: float = HEIGHT_DEFAULT_M,
) -> dict[int, float]:
    """Height above ground per building id: percentile of (DSM - DTM) inside the footprint."""
    shapes = [
        (shape(feat["geometry"]), int(feat["properties"]["id"])) for feat in features
    ]
    ids = [int(feat["properties"]["id"]) for feat in features]
    if not shapes:
        return {}
    index = rasterize(
        shapes,
        out_shape=dsm.shape,
        transform=transform,
        fill=0,
        all_touched=False,
        dtype="int32",
    )
    diff = dsm.astype(np.float64) - dtm.astype(np.float64)
    valid = np.isfinite(dsm) & np.isfinite(dtm)
    heights: dict[int, float] = {}
    order = np.argsort(index.ravel(), kind="stable")
    flat_idx = index.ravel()[order]
    flat_diff = diff.ravel()[order]
    flat_valid = valid.ravel()[order]
    starts = np.searchsorted(flat_idx, ids, side="left")
    ends = np.searchsorted(flat_idx, ids, side="right")
    for bid, start, end in zip(ids, starts, ends):
        values = flat_diff[start:end][flat_valid[start:end]]
        if values.size == 0:
            heights[bid] = default_m
            continue
        h = float(np.percentile(values, percentile))
        heights[bid] = round(min(max_m, max(min_m, h)), 1)
    return heights


def extract_trees(
    dsm_fz: np.ndarray,
    dtm: np.ndarray,
    transform: Any,
    *,
    building_mask: np.ndarray,
    water_mask: np.ndarray | None = None,
    min_height_m: float = TREE_MIN_M,
    garden_min_height_m: float = TREE_GARDEN_MIN_M,
    garden_density: float = TREE_GARDEN_DENSITY,
    density_window_m: int = TREE_DENSITY_WINDOW_M,
    max_trees: int = TREE_MAX_COUNT,
    min_cell_m: int = TREE_MIN_CELL_M,
    garden_cell_m: int = TREE_GARDEN_CELL_M,
) -> list[tuple[float, float, float, float]]:
    """Tree points (x_crs, y_crs, height_m, radius_m) from FZ DSM - DTM >= min_height_m.

    Pixels inside (or within one pixel of) a building or on water are excluded.
    Woodland (dense canopy cover) keeps all trees; isolated garden trees must be
    at least ``garden_min_height_m`` tall and are thinned on a wider grid. Points
    are thinned to at most ``max_trees`` by keeping the tallest pixel per square
    cell, widening the cell until the count fits.
    """
    if dsm_fz.shape != dtm.shape:
        raise ValueError("DSM and DTM rasters must share a shape")
    diff = dsm_fz.astype(np.float64) - dtm.astype(np.float64)
    canopy = np.isfinite(diff) & (diff >= min_height_m)
    canopy &= ~ndimage.binary_dilation(building_mask, iterations=1)
    if water_mask is not None:
        canopy &= ~water_mask
    if not canopy.any():
        return []
    density = ndimage.uniform_filter(
        canopy.astype(np.float64), size=density_window_m, mode="constant"
    )
    mask = canopy & ((density >= garden_density) | (diff >= garden_min_height_m))
    if not mask.any():
        return []
    rows, cols = np.nonzero(mask)
    heights = diff[rows, cols]
    woodland = density[rows, cols] >= garden_density
    col_span = int(cols.max()) + 2
    grow = 0
    while True:
        cell = np.where(woodland, min_cell_m + grow, garden_cell_m + grow)
        keys = (rows // cell) * (col_span // 2 + 1) + (cols // cell)
        order = np.lexsort((-heights, keys))
        sorted_keys = keys[order]
        first = np.empty(sorted_keys.size, dtype=bool)
        first[0] = True
        first[1:] = sorted_keys[1:] != sorted_keys[:-1]
        chosen = order[first]
        if chosen.size <= max_trees or min_cell_m + grow >= 64:
            break
        grow += 1
    chosen_rows = rows[chosen]
    chosen_cols = cols[chosen]
    xs = transform.c + (chosen_cols + 0.5) * transform.a
    ys = transform.f + (chosen_rows + 0.5) * transform.e
    hs = diff[chosen_rows, chosen_cols]
    out: list[tuple[float, float, float, float]] = []
    for x, y, h in zip(xs.tolist(), ys.tolist(), hs.tolist()):
        radius = min(5.0, max(1.5, 0.35 * h))
        out.append((float(x), float(y), round(h, 1), round(radius, 1)))
    out.sort(key=lambda t: (round(t[0], 2), round(t[1], 2)))
    return out


# ---------------------------------------------------------------- OSM


def _way_local_coords(
    way: dict[str, Any], nodes: dict[int, tuple[float, float]], to_crs: Transformer
) -> list[tuple[float, float]]:
    coords: list[tuple[float, float]] = []
    for ref in way.get("nodes", []):
        lonlat = nodes.get(ref)
        if lonlat is None:
            continue
        coords.append(to_crs.transform(lonlat[0], lonlat[1]))
    return coords


def _local_lines(
    coords: list[tuple[float, float]],
    x0: float,
    y_top: float,
    extent: tuple[float, float, float, float],
) -> list[list[list[float]]]:
    """Clip CRS coordinates to the model box and return local [x, z] polylines."""
    if len(coords) < 2:
        return []
    line = LineString(coords).intersection(extent)
    if line.is_empty:
        return []
    parts = (
        [line]
        if isinstance(line, LineString)
        else [g for g in getattr(line, "geoms", []) if isinstance(g, LineString)]
    )
    out: list[list[list[float]]] = []
    for part in parts:
        pts = [[round(x - x0, 1), round(y_top - y, 1)] for x, y in part.coords]
        if len(pts) >= 2:
            out.append(pts)
    return out


def parse_osm(
    osm_path: Path,
    grid_x0: float,
    grid_y_top: float,
    extent_xy: tuple[float, float, float, float],
    channel: np.ndarray,
    channel_transform: Any,
    dsm_lz: np.ndarray,
    dtm: np.ndarray,
    dsm_transform: Any,
) -> dict[str, Any]:
    """Roads, railways and bridges from cached Overpass JSON (local metres)."""
    payload = json.loads(Path(osm_path).read_text(encoding="utf-8"))
    elements = payload.get("elements", [])
    nodes = {
        int(n["id"]): (float(n["lon"]), float(n["lat"]))
        for n in elements
        if n.get("type") == "node" and "lon" in n and "lat" in n
    }
    ways = [el for el in elements if el.get("type") == "way"]
    to_crs = Transformer.from_crs(4326, 27700, always_xy=True)
    x0, y_top = grid_x0, grid_y_top
    # Extent in CRS: local [0, W] x [0, H] -> CRS [x0, x0+W] x [y_top-H, y_top]
    width = extent_xy[2] - extent_xy[0]
    height = extent_xy[3] - extent_xy[1]
    crs_box = box(x0, y_top - height, x0 + width, y_top)

    roads: list[dict[str, Any]] = []
    railways: list[dict[str, Any]] = []
    bridges: list[dict[str, Any]] = []
    for way in ways:
        tags = way.get("tags", {})
        if tags.get("area") == "yes":
            continue
        is_bridge = tags.get("bridge") not in (None, "", "no")
        highway = tags.get("highway")
        railway = tags.get("railway")
        if highway in ROAD_WIDTHS and not is_bridge:
            if tags.get("tunnel") in ("yes", "culvert"):
                continue
            coords = _way_local_coords(way, nodes, to_crs)
            for pts in _local_lines(coords, x0, y_top, crs_box):
                roads.append(
                    {"class": highway, "width_m": ROAD_WIDTHS[highway], "coords": pts}
                )
        elif railway == "rail" and not is_bridge:
            if (
                tags.get("tunnel") in ("yes", "culvert")
                or tags.get("service") == "siding"
            ):
                continue
            coords = _way_local_coords(way, nodes, to_crs)
            for pts in _local_lines(coords, x0, y_top, crs_box):
                railways.append(
                    {"class": "rail", "width_m": RAIL_WIDTH_M, "coords": pts}
                )
        elif is_bridge and (highway in ROAD_WIDTHS or railway == "rail"):
            coords = _way_local_coords(way, nodes, to_crs)
            if len(coords) < 2:
                continue
            if not _crosses_water(coords, channel, channel_transform):
                if "Bewdley Bridge" not in tags.get("name", ""):
                    continue
            kind = (
                "rail"
                if railway == "rail"
                else (
                    "foot"
                    if highway in ("footway", "path", "steps", "pedestrian", "cycleway")
                    else "road"
                )
            )
            lines = _local_lines(coords, x0, y_top, crs_box)
            if not lines:
                continue
            deck = _deck_height(coords, dsm_lz, dtm, dsm_transform)
            bridges.append(
                {
                    "id": str(way.get("id", "")),
                    "name": tags.get("name", ""),
                    "kind": kind,
                    "width_m": BRIDGE_WIDTHS[kind],
                    "deck_m_aod": deck,
                    "coords": lines[0],
                }
            )
    roads.sort(key=lambda r: (r["class"], r["coords"][0]))
    railways.sort(key=lambda r: r["coords"][0])
    bridges.sort(key=lambda b: b["id"])
    return {"roads": roads, "railways": railways, "bridges": bridges}


def _crosses_water(
    coords: list[tuple[float, float]], channel: np.ndarray, transform: Any
) -> bool:
    hit = rasterize(
        [(LineString(coords), 1)],
        out_shape=channel.shape,
        transform=transform,
        fill=0,
        all_touched=True,
        dtype="uint8",
    ).astype(bool)
    return bool((hit & channel).any())


def _deck_height(
    coords: list[tuple[float, float]],
    dsm_lz: np.ndarray,
    dtm: np.ndarray,
    transform: Any,
) -> float:
    line = LineString(coords)
    band = line.buffer(2.0)
    mask = rasterize(
        [(band, 1)],
        out_shape=dsm_lz.shape,
        transform=transform,
        fill=0,
        all_touched=True,
        dtype="uint8",
    ).astype(bool)
    if mask.any():
        values = dsm_lz[mask]
        values = values[np.isfinite(values)]
        if values.size:
            return round(float(np.percentile(values, 90.0)), 1)
    dtm_values = dtm[mask]
    dtm_values = dtm_values[np.isfinite(dtm_values)]
    base = float(np.median(dtm_values)) if dtm_values.size else 20.0
    return round(base + 4.0, 1)


# ---------------------------------------------------------------- build


def _channel_to_dsm_mask(
    channel: np.ndarray,
    channel_transform: Any,
    dsm_shape: tuple[int, int],
    dsm_transform: Any,
) -> np.ndarray:
    """Upsample the 8 m channel mask onto the DSM grid (nearest)."""
    rows, cols = dsm_shape
    ch_rows, ch_cols = channel.shape
    ys = dsm_transform.f + (np.arange(rows) + 0.5) * dsm_transform.e
    xs = dsm_transform.c + (np.arange(cols) + 0.5) * dsm_transform.a
    cr = np.floor((ys - channel_transform.f) / channel_transform.e).astype(int)
    cc = np.floor((xs - channel_transform.c) / channel_transform.a).astype(int)
    cr_ok = (cr >= 0) & (cr < ch_rows)
    cc_ok = (cc >= 0) & (cc < ch_cols)
    out = np.zeros(dsm_shape, dtype=bool)
    out[np.ix_(cr_ok, cc_ok)] = channel[np.ix_(cr[cr_ok], cc[cc_ok])]
    return out


def build_scenery(
    site_id: str,
    *,
    refresh: bool = False,
    out_dir: Path | None = None,
    cache_root: Path = CACHE_ROOT,
) -> Path:
    """Write sitepacks/<site_id>/web/scenery.json and scenery_context.bin."""
    cfg = load_config(site_id)
    pack = Path(out_dir) if out_dir is not None else SITEPACKS_ROOT / site_id
    manifest = json.loads((pack / "manifest.json").read_text(encoding="utf-8"))
    grid = manifest["grid"]
    x0, y_top = float(grid["x0"]), float(grid["y_top"])
    width = float(grid["cols"]) * float(grid["dx"])
    height = float(grid["rows"]) * float(grid["dx"])
    bbox = tuple(float(v) for v in cfg.bbox)
    cache = Path(cache_root) / site_id
    cache.mkdir(parents=True, exist_ok=True)

    dtm_path = fetch_dtm(cfg, Path("data/raw") / site_id, refresh=refresh)
    lz_path = fetch_raster(
        DSM_SERVICES["lz"], bbox, cache / "dsm_lz.tif", refresh=refresh
    )
    fz_path = fetch_raster(
        DSM_SERVICES["fz"], bbox, cache / "dsm_fz.tif", refresh=refresh
    )
    with rasterio.open(dtm_path) as ds:
        dtm = ds.read(1)
        dtm_transform = ds.transform
    with rasterio.open(lz_path) as ds:
        dsm_lz = ds.read(1)
        dsm_transform = ds.transform
    with rasterio.open(fz_path) as ds:
        dsm_fz = ds.read(1)
        fz_transform = ds.transform
    if dsm_fz.shape != dsm_lz.shape or fz_transform != dsm_transform:
        raise ValueError("first- and last-return DSM rasters do not align")
    if dtm.shape != dsm_lz.shape or dtm_transform != dsm_transform:
        raise ValueError("DTM and DSM rasters do not align")

    buildings = json.loads(
        (pack / "web" / "buildings.geojson").read_text(encoding="utf-8")
    )
    features = buildings["features"]
    heights = building_heights(dsm_lz, dtm, dsm_transform, features)

    footprint = rasterize(
        [(shape(feat["geometry"]), 1) for feat in features],
        out_shape=dsm_lz.shape,
        transform=dsm_transform,
        fill=0,
        all_touched=True,
        dtype="uint8",
    ).astype(bool)
    channel = np.load(pack / "channel.npy").astype(bool)
    channel_transform = from_origin(x0, y_top, float(grid["dx"]), float(grid["dx"]))
    water = _channel_to_dsm_mask(
        channel, channel_transform, dsm_lz.shape, dsm_transform
    )
    trees_crs = extract_trees(
        dsm_fz, dtm, dsm_transform, building_mask=footprint, water_mask=water
    )
    trees = [[round(x - x0, 1), round(y_top - y, 1), h, r] for x, y, h, r in trees_crs]

    osm_path = fetch_osm(
        (bbox[0] - 150, bbox[1] - 150, bbox[2] + 150, bbox[3] + 150),
        cache / "osm.json",
        refresh=refresh,
    )
    osm = parse_osm(
        osm_path,
        x0,
        y_top,
        (x0, y_top - height, x0 + width, y_top),
        channel,
        channel_transform,
        dsm_lz,
        dtm,
        dsm_transform,
    )

    ctx_bbox = (
        bbox[0] - CONTEXT_MARGIN_M,
        bbox[1] - CONTEXT_MARGIN_M,
        bbox[2] + CONTEXT_MARGIN_M,
        bbox[3] + CONTEXT_MARGIN_M,
    )
    ctx_path = fetch_raster(
        DTM_EXPORT_URL,
        ctx_bbox,
        cache / "dtm_context.tif",
        dx=CONTEXT_DX_M,
        refresh=refresh,
    )
    with rasterio.open(ctx_path) as ds:
        ctx = ds.read(1).astype(np.float64)
        ctx_transform = ds.transform
        ctx_left, ctx_top = ds.bounds.left, ds.bounds.top
    ctx = np.where(np.isfinite(ctx), ctx, 0.0)
    base_m = round(float(ctx.min()), 1)
    quant = np.round((ctx - base_m) * 10.0).astype("<i2")
    web = pack / "web"
    (web / "scenery_context.bin").write_bytes(quant.tobytes())

    payload = {
        "schema_version": 1,
        "site_id": site_id,
        "origin": [x0, y_top],
        "coords": "local metres: x east of origin[0], z south of origin[1]; heights are m AOD",
        "attribution": [EA_ATTRIBUTION, OSM_ATTRIBUTION],
        "heights": {str(k): v for k, v in sorted(heights.items())},
        "trees": trees,
        "roads": osm["roads"],
        "railways": osm["railways"],
        "bridges": osm["bridges"],
        "context": {
            "file": "scenery_context.bin",
            "x0": round(ctx_left - x0, 2),
            "y_top": round(y_top - ctx_top, 2),
            "dx": round(float(ctx_transform.a), 3),
            "rows": int(ctx.shape[0]),
            "cols": int(ctx.shape[1]),
            "base_m": base_m,
            "scale": 0.1,
            "dtype": "int16",
        },
    }
    out = web / "scenery.json"
    out.write_text(
        json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n",
        encoding="utf-8",
    )

    attribution = list(manifest.get("attribution", []))
    if OSM_ATTRIBUTION not in attribution:
        attribution.append(OSM_ATTRIBUTION)
        manifest["attribution"] = attribution
        (pack / "manifest.json").write_text(
            json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
        )
    return out
