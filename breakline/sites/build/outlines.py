"""Recorded flood outlines step (SITES §4.10)."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import Any

import numpy as np
from pyproj import Transformer
from rasterio.features import rasterize
from rasterio.transform import from_origin
from shapely import transform as shapely_transform
from shapely.geometry import box, mapping, shape
from shapely.ops import unary_union

from breakline.contracts import GridSpec
from breakline.sites.config_model import EventConfig

MATCH_PAD_DAYS = 7


def _parse_iso_date(text: str) -> datetime:
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _event_window(search: tuple[str, str]) -> tuple[datetime, datetime]:
    """Search window ± 7 days as a closed interval."""
    start = datetime.combine(
        date.fromisoformat(search[0]) - timedelta(days=MATCH_PAD_DAYS),
        time(0, 0),
        tzinfo=UTC,
    )
    end = datetime.combine(
        date.fromisoformat(search[1]) + timedelta(days=MATCH_PAD_DAYS),
        time(23, 59, 59),
        tzinfo=UTC,
    )
    return start, end


def match_outlines(
    features: list[dict[str, Any]], events: dict[str, EventConfig]
) -> dict[str, list[dict[str, Any]]]:
    """Match outlines to events by [start_date, end_date] overlap (SITES §4.10).

    An outline matches an event when its start-to-end interval overlaps the
    event's search window widened by 7 days on each side.
    """
    matched: dict[str, list[dict[str, Any]]] = {event_id: [] for event_id in events}
    for feature in features:
        props = feature.get("properties", {})
        start_text = props.get("start_date")
        end_text = props.get("end_date") or start_text
        if not start_text:
            continue
        start = _parse_iso_date(start_text)
        end = _parse_iso_date(end_text)
        if end < start:
            start, end = end, start
        for event_id, spec in events.items():
            win_start, win_end = _event_window(spec.search)
            if start <= win_end and end >= win_start:
                matched[event_id].append(feature)
    return matched


def _to_27700(geometry):
    transformer = Transformer.from_crs(4326, 27700, always_xy=True)

    def project(xy: np.ndarray) -> np.ndarray:
        x, y = transformer.transform(xy[:, 0], xy[:, 1])
        return np.column_stack([x, y])

    return shapely_transform(geometry, project)


def rasterise_outline(geometries: list, grid: GridSpec) -> np.ndarray:
    """Clip polygons to the grid bbox, union them and rasterise (cell centre)."""
    if not geometries:
        return np.zeros((grid.rows, grid.cols), dtype=bool)
    bbox = box(
        grid.x0,
        grid.y_top - grid.rows * grid.dx,
        grid.x0 + grid.cols * grid.dx,
        grid.y_top,
    )
    union = unary_union([geometry.intersection(bbox) for geometry in geometries])
    transform = from_origin(grid.x0, grid.y_top, grid.dx, grid.dx)
    raster = rasterize(
        [(union, 1)],
        out_shape=(grid.rows, grid.cols),
        transform=transform,
        fill=0,
        all_touched=False,
        dtype="uint8",
    )
    return raster.astype(bool)


def build_outlines(
    outlines_path: Path, events: dict[str, EventConfig], grid: GridSpec
) -> tuple[dict[str, np.ndarray], dict[str, dict[str, Any]], set[str]]:
    """Return (raster per matched event, web GeoJSON per matched event, event ids).

    The event ids are those with a matched outline (``has_outline``).
    """
    document = json.loads(outlines_path.read_text(encoding="utf-8"))
    features = document.get("features", [])
    matched = match_outlines(features, events)
    rasters: dict[str, np.ndarray] = {}
    web: dict[str, dict[str, Any]] = {}
    has_outline: set[str] = set()
    for event_id, matched_features in matched.items():
        if not matched_features:
            continue
        projected = []
        web_features = []
        for feature in matched_features:
            geometry = _to_27700(shape(feature["geometry"]))
            projected.append(geometry)
            web_features.append(
                {
                    "type": "Feature",
                    "properties": dict(feature.get("properties", {})),
                    "geometry": mapping(geometry),
                }
            )
        rasters[event_id] = rasterise_outline(projected, grid)
        web[event_id] = {"type": "FeatureCollection", "features": web_features}
        has_outline.add(event_id)
    return rasters, web, has_outline


def validation_event_ids(
    events: dict[str, EventConfig], has_outline: set[str]
) -> list[str]:
    """Events that validate: ``validate: true`` (must match) or ``auto`` matched."""
    result: list[str] = []
    for event_id, spec in events.items():
        if spec.validate_mode is True:
            if event_id not in has_outline:
                raise ValueError(
                    f"event {event_id!r} is validate: true but no outline matched"
                )
            result.append(event_id)
        elif spec.validate_mode == "auto" and event_id in has_outline:
            result.append(event_id)
    return result
