"""Generic web-asset step (SITES §4.12)."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import numpy as np
from PIL import Image
from rasterio.features import rasterize
from rasterio.transform import from_origin
from shapely.geometry import mapping, shape

from breakline.contracts import GridSpec

CHANNEL_RGB = (0x4A, 0x7F, 0xB5)
CHANNEL_OPACITY = 0.70
BUILDING_OUTLINE_RGB = (64, 64, 64)
TERRAIN_LOW = np.array([0.78, 0.82, 0.66])
TERRAIN_HIGH = np.array([0.93, 0.90, 0.80])
SIMPLIFY_TOLERANCE_M = 0.5


def hillshade(
    dem: np.ndarray,
    dx: float,
    azimuth_deg: float = 315.0,
    altitude_deg: float = 45.0,
) -> np.ndarray:
    """Hillshade in [0, 1] from ``np.gradient`` (SITES §4.12)."""
    values = dem.astype(np.float64)
    grad_row, grad_col = np.gradient(values, dx)
    dzdx = grad_col
    dzdy = -grad_row
    norm = np.sqrt(dzdx * dzdx + dzdy * dzdy + 1.0)
    az = np.deg2rad(azimuth_deg)
    alt = np.deg2rad(altitude_deg)
    lx = np.sin(az) * np.cos(alt)
    ly = np.cos(az) * np.cos(alt)
    lz = np.sin(alt)
    shade = (-dzdx * lx - dzdy * ly + lz) / norm
    return np.clip(shade, 0.0, 1.0)


def _render_basemap(
    dem: np.ndarray,
    render_dem: np.ndarray,
    channel: np.ndarray,
    buildings: list[dict],
    grid: GridSpec,
    render_grid: GridSpec,
) -> Image.Image:
    factor_x = render_grid.cols // grid.cols
    factor_y = render_grid.rows // grid.rows
    if factor_x * grid.cols != render_grid.cols or factor_y * grid.rows != render_grid.rows:
        raise ValueError("render_grid is not an integer refinement of grid")

    shade = hillshade(render_dem, render_grid.dx)
    low = float(render_dem.min())
    high = float(render_dem.max())
    if high > low:
        t = (render_dem.astype(np.float64) - low) / (high - low)
    else:
        t = np.zeros_like(render_dem, dtype=np.float64)
    tint = TERRAIN_LOW[None, None, :] + t[:, :, None] * (TERRAIN_HIGH - TERRAIN_LOW)[None, None, :]
    lighting = 0.45 + 0.55 * shade
    rgb = np.clip(tint * lighting[:, :, None], 0.0, 1.0)

    channel_render = np.repeat(np.repeat(channel, factor_y, axis=0), factor_x, axis=1)
    blue = np.array(CHANNEL_RGB, dtype=np.float64) / 255.0
    rgb[channel_render] = (
        CHANNEL_OPACITY * blue + (1.0 - CHANNEL_OPACITY) * rgb[channel_render]
    )

    if buildings:
        shapes = [(shape(feat["geometry"]), 1) for feat in buildings]
        transform = from_origin(
            render_grid.x0, render_grid.y_top, render_grid.dx, render_grid.dx
        )
        mask = rasterize(
            shapes,
            out_shape=(render_grid.rows, render_grid.cols),
            transform=transform,
            fill=0,
            all_touched=False,
            dtype="uint8",
        ).astype(bool)
        padded = np.pad(mask, 1, constant_values=False)
        interior = (
            mask
            & padded[:-2, 1:-1]
            & padded[2:, 1:-1]
            & padded[1:-1, :-2]
            & padded[1:-1, 2:]
        )
        outline = mask & ~interior
        rgb[outline] = np.array(BUILDING_OUTLINE_RGB, dtype=np.float64) / 255.0

    pixels = np.round(rgb * 255.0).astype(np.uint8)
    return Image.fromarray(pixels, mode="RGB")


def _write_json(path: Path, obj: object) -> None:
    path.write_text(json.dumps(obj, indent=2) + "\n", encoding="utf-8")


def write_web(
    out_dir: Path,
    *,
    grid: GridSpec,
    render_grid: GridSpec,
    dem: np.ndarray,
    render_dem: np.ndarray,
    channel: np.ndarray,
    buildings: list[dict],
    building_cells: tuple[np.ndarray, np.ndarray],
    alignments: dict,
    areas: dict,
    defences_ea: dict,
    outlines: dict[str, dict] | None = None,
) -> Path:
    """Write the browser assets under ``out_dir`` (SITES §4.12).

    ``buildings`` are GeoJSON features (with ``geometry`` and ``properties``);
    ``building_cells`` is a COO pair ``(building_index, flat_cell_index)``;
    ``alignments``/``areas``/``defences_ea`` and each value of ``outlines``
    are GeoJSON FeatureCollections.
    """
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    _render_basemap(dem, render_dem, channel, buildings, grid, render_grid).save(
        out_dir / "basemap.png", format="PNG"
    )
    (out_dir / "dem_2m.bin").write_bytes(np.ascontiguousarray(render_dem, dtype="<f4").tobytes())
    (out_dir / "dem.bin").write_bytes(np.ascontiguousarray(dem, dtype="<f4").tobytes())

    building_idx, cell_idx = building_cells
    cells_by_building: dict[int, list[int]] = {}
    for b, c in zip(building_idx.tolist(), cell_idx.tolist()):
        cells_by_building.setdefault(int(b), []).append(int(c))

    web_buildings = {"type": "FeatureCollection", "features": []}
    for index, feat in enumerate(buildings):
        props = copy.deepcopy(feat["properties"])
        props["cells"] = sorted(cells_by_building.get(index, []))
        geometry = mapping(shape(feat["geometry"]).simplify(SIMPLIFY_TOLERANCE_M))
        web_buildings["features"].append(
            {"type": "Feature", "properties": props, "geometry": geometry}
        )
    _write_json(out_dir / "buildings.geojson", web_buildings)

    _write_json(out_dir / "alignments.geojson", alignments)
    _write_json(out_dir / "areas.geojson", areas)
    _write_json(out_dir / "defences_ea.geojson", defences_ea)
    for event_id, collection in (outlines or {}).items():
        _write_json(out_dir / f"outline_{event_id}.geojson", collection)
    return out_dir
