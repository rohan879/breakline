"""OS OpenMap Local building footprints fetcher (SITES §2)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from breakline.sites.sources import cfg_get, download, is_cached, write_meta

DOWNLOAD_URL = (
    "https://api.os.uk/downloads/v1/products/OpenMapLocal/downloads"
    "?area={tile}&format=ESRI%C2%AE+Shapefile&redirect"
)


def fetch(cfg: Any, dest: Path, *, refresh: bool = False) -> Path:
    """Fetch the OpenMap Local shapefile zip for cfg.os_tile."""
    tile = cfg_get(cfg, "os_tile")
    path = Path(dest) / f"openmap_local_{tile}.zip"
    if is_cached(path, refresh=refresh):
        return path
    url = DOWNLOAD_URL.format(tile=tile)
    download(url, path)
    write_meta(path, url)
    return path
