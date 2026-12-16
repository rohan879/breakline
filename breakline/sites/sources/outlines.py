"""EA Recorded Flood Outlines fetcher (SITES §2)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from breakline.sites.sources import cfg_get, fetch_ogc_items

ITEMS_URL = (
    "https://environment.data.gov.uk/spatialdata/recorded-flood-outlines/"
    "ogc/features/v1/collections/Recorded_Flood_Outlines/items"
)


def fetch(cfg: Any, dest: Path, *, refresh: bool = False) -> Path:
    """Fetch recorded flood outlines in cfg.bbox into dest/outlines.json."""
    path = Path(dest) / "outlines.json"
    bbox = cfg_get(cfg, "bbox")
    return fetch_ogc_items(ITEMS_URL, bbox, path, refresh=refresh)
