"""Protection areas step (SITES §4.7)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from shapely.geometry import LineString, Point, mapping, shape

from breakline.contracts import AreaInfo


def _vertices(geometry) -> list[tuple[float, float]]:
    if geometry.geom_type == "Polygon":
        rings = [geometry.exterior, *geometry.interiors]
        return [(float(x), float(y)) for ring in rings for x, y in ring.coords]
    if geometry.geom_type == "MultiPolygon":
        return [vertex for part in geometry.geoms for vertex in _vertices(part)]
    raise ValueError(f"area geometry must be a polygon, got {geometry.geom_type}")


def build_areas(
    areas_path: Path | None,
    *,
    buildings: list[dict[str, Any]],
    banks: dict[str, LineString],
) -> tuple[dict[str, Any], list[AreaInfo]]:
    """Read ``config/<site>_areas.geojson`` and compute counts and chainages.

    A missing file yields no areas (P1-B2 supplies the Bewdley areas file).
    """
    empty = {"type": "FeatureCollection", "features": []}
    if areas_path is None or not Path(areas_path).is_file():
        return empty, []
    document = json.loads(Path(areas_path).read_text(encoding="utf-8"))
    features: list[dict[str, Any]] = []
    infos: list[AreaInfo] = []
    for feature in document.get("features", []):
        props = feature.get("properties", {})
        area_id = props["id"]
        name = props.get("name", area_id)
        polygon = shape(feature["geometry"])
        centroid = polygon.centroid
        if not banks:
            raise ValueError("areas need bank lines to pick the nearer bank")
        bank = min(("left", "right"), key=lambda key: banks[key].distance(centroid))
        chainages = [banks[bank].project(Point(vertex)) for vertex in _vertices(polygon)]
        members = [b for b in buildings if b.get("area_id") == area_id]
        infos.append(
            AreaInfo(
                id=area_id,
                name=name,
                building_count=len(members),
                property_count=sum(int(b["units"]) for b in members),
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
