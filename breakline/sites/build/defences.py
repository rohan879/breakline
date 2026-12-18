"""Existing EA defences step (SITES §4.11)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
from pyproj import Transformer
from shapely import transform as shapely_transform
from shapely.geometry import mapping, shape

KIND_BY_SUBTYPE = {
    "Wall": "wall",
    "Flood Gate": "wall",
    "Demountable Defence": "demountable",
    "Embankment": "embankment",
}
ATTRIBUTION = (
    "Contains Environment Agency information © Environment Agency and/or database right"
)


def _project_geometry(geometry, transformer: Transformer):
    def project(xy: np.ndarray) -> np.ndarray:
        x, y = transformer.transform(xy[:, 0], xy[:, 1])
        return np.column_stack([x, y])

    return shapely_transform(geometry, project)


def _built_year(text: str | None) -> str | None:
    if not text:
        return None
    parts = str(text).strip().split("/")
    if len(parts) == 3 and len(parts[2]) == 4 and parts[2].isdigit():
        return parts[2]
    return None


def build_defences(
    features: list[dict[str, Any]],
    *,
    fallback_m: float,
    overrides: dict[str, float] | None = None,
    line_ids: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Filter, classify and reproject EA defence features to EPSG:27700."""
    overrides = overrides or {}
    line_ids = line_ids or {}
    for asset_id, line_id in line_ids.items():
        if not line_id or line_id != line_id.strip():
            raise ValueError(
                f"line_id for asset {asset_id!r} must be nonblank without surrounding whitespace"
            )
    transformer = Transformer.from_crs(4326, 27700, always_xy=True)
    out: list[dict[str, Any]] = []
    for feature in features:
        props = feature.get("properties", {})
        kind = KIND_BY_SUBTYPE.get(props.get("asset_sub_type"))
        if kind is None:
            continue
        asset_id = str(props["asset_id"])
        if asset_id in overrides:
            crest = float(overrides[asset_id])
            crest_source = "override"
        elif props.get("effective_cl") is not None:
            crest = float(props["effective_cl"])
            crest_source = "effective"
        elif props.get("actual_dcl") is not None:
            crest = float(props["actual_dcl"])
            crest_source = "actual"
        else:
            crest = float(fallback_m)
            crest_source = "fallback"
        geometry = _project_geometry(shape(feature["geometry"]), transformer)
        properties: dict[str, Any] = {
            "asset_id": asset_id,
            "kind": kind,
            "crest_m_aod": round(crest, 3),
            "crest_source": crest_source,
            "built": _built_year(props.get("asset_start_date")),
        }
        if asset_id in line_ids:
            properties["line_id"] = line_ids[asset_id]
        out.append(
            {
                "type": "Feature",
                "properties": properties,
                "geometry": mapping(geometry),
            }
        )
    return {"type": "FeatureCollection", "features": out}


def build_defences_file(
    path: Path,
    *,
    fallback_m: float,
    overrides: dict[str, float] | None = None,
    line_ids: dict[str, str] | None = None,
) -> dict[str, Any]:
    document = json.loads(path.read_text(encoding="utf-8"))
    return build_defences(
        document.get("features", []),
        fallback_m=fallback_m,
        overrides=overrides,
        line_ids=line_ids,
    )
