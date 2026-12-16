"""EA Spatial Flood Defences fetcher (SITES §2)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from breakline.sites.sources import cfg_get, fetch_ogc_items

# Collection ID found on the EA OGC service for
# "Spatial Flood Defences (including standardised attributes)".
COLLECTION_ID = "Spatial_Flood_Defences_Including_Standardised_Attributes"
ITEMS_URL = (
    "https://environment.data.gov.uk/spatialdata/"
    "spatial-flood-defences-including-standardised-attributes/"
    f"ogc/features/v1/collections/{COLLECTION_ID}/items"
)


def fetch(cfg: Any, dest: Path, *, refresh: bool = False) -> Path:
    """Fetch existing defences in cfg.bbox into dest/defences.json."""
    path = Path(dest) / "defences.json"
    bbox = cfg_get(cfg, "bbox")
    return fetch_ogc_items(ITEMS_URL, bbox, path, refresh=refresh)
