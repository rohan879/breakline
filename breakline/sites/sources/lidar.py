"""EA LIDAR Composite DTM 1 m fetcher (SITES §2)."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any

import httpx
import rasterio
from rasterio.merge import merge

from breakline.sites.sources import cfg_get, download, is_cached, write_meta

EXPORT_URL = (
    "https://utility.arcgis.com/usrsvcs/servers/"
    "f9c4694d7d5140638536c4afe4119e6d/rest/services/LIDAR/"
    "LIDAR_Composite_1m_DTM/ImageServer/exportImage"
)
MAX_REQUEST_PX = 4000
TILE_SIZE_M = 2000.0


def _tiles(
    bbox: list[float] | tuple[float, ...], tile_m: float = TILE_SIZE_M
) -> list[tuple[float, float, float, float]]:
    """Split a bbox into tiles of at most tile_m metres per side."""
    x0, y0, x1, y1 = (float(v) for v in bbox)
    tiles: list[tuple[float, float, float, float]] = []
    y = y0
    while y < y1:
        x = x0
        while x < x1:
            tiles.append((x, y, min(x + tile_m, x1), min(y + tile_m, y1)))
            x += tile_m
        y += tile_m
    return tiles


def _request_url(
    bbox: tuple[float, float, float, float],
) -> str:
    x0, y0, x1, y1 = bbox
    width = max(1, int(round(x1 - x0)))
    height = max(1, int(round(y1 - y0)))
    params = {
        "bbox": f"{x0:g},{y0:g},{x1:g},{y1:g}",
        "bboxSR": "27700",
        "imageSR": "27700",
        "size": f"{width},{height}",
        "format": "tiff",
        "pixelType": "F32",
        "renderingRule": json.dumps({"rasterFunction": "None"}),
        "f": "image",
    }
    return str(httpx.URL(EXPORT_URL, params=params))


def fetch(cfg: Any, dest: Path, *, refresh: bool = False) -> Path:
    """Fetch the 1 m DTM for cfg.bbox into dest/lidar.tif."""
    dest = Path(dest)
    path = dest / "lidar.tif"
    if is_cached(path, refresh=refresh):
        return path
    bbox = tuple(float(v) for v in cfg_get(cfg, "bbox"))
    width = bbox[2] - bbox[0]
    height = bbox[3] - bbox[1]
    if width <= MAX_REQUEST_PX and height <= MAX_REQUEST_PX:
        url = _request_url(bbox)
        download(url, path)
        write_meta(path, url)
        return path

    with tempfile.TemporaryDirectory(dir=dest, prefix="lidar_tiles_") as tmp:
        tile_paths: list[Path] = []
        for index, tile in enumerate(_tiles(bbox)):
            tile_path = Path(tmp) / f"tile_{index}.tif"
            download(_request_url(tile), tile_path)
            tile_paths.append(tile_path)
        sources = [rasterio.open(p) for p in tile_paths]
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
            with rasterio.open(path, "w", **profile) as dst:
                dst.write(mosaic[:1])
        finally:
            for src in sources:
                src.close()
    write_meta(path, EXPORT_URL)
    return path
