"""DEM step: 1 m DTM -> 8 m simulation DEM and 2 m render DEM (SITES §4.1)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import rasterio
from scipy.ndimage import distance_transform_edt

from breakline.sites.config_model import SiteConfig

MAX_NAN_FRACTION = 0.02


@dataclass(frozen=True)
class DemResult:
    dem: np.ndarray  # float32 [rows, cols], block mean, before bed lowering
    render_dem: np.ndarray  # float32 [render_rows, render_cols], block mean
    nan_count: int
    dtm: np.ndarray  # float64 1 m DTM with voids filled (for building ground)
    dtm_transform: object  # rasterio Affine of the 1 m DTM


def fill_nans(
    array: np.ndarray, *, max_fraction: float = MAX_NAN_FRACTION
) -> tuple[np.ndarray, int]:
    """Fill NaN cells with the nearest valid value (SITES §4.1).

    Returns the filled copy and the number of NaNs. Raises ValueError when more
    than ``max_fraction`` of the array is NaN.
    """
    mask = np.isnan(array)
    count = int(mask.sum())
    if count == 0:
        return array.copy(), 0
    if count > max_fraction * array.size:
        raise ValueError(
            f"DEM has {count} NaN cells ({100.0 * count / array.size:.2f}%), "
            f"more than {100.0 * max_fraction:.0f}%"
        )
    indices = distance_transform_edt(mask, return_distances=False, return_indices=True)
    return array[tuple(indices)], count


def block_mean(array: np.ndarray, factor: int) -> np.ndarray:
    """Block mean with an integer factor (SITES §4.1)."""
    if factor < 1:
        raise ValueError("factor must be >= 1")
    rows, cols = array.shape
    if rows % factor or cols % factor:
        raise ValueError(f"shape {(rows, cols)} is not divisible by {factor}")
    return array.reshape(rows // factor, factor, cols // factor, factor).mean(
        axis=(1, 3)
    )


def read_dtm(path: Path, cfg: SiteConfig) -> tuple[np.ndarray, object]:
    """Read the 1 m DTM and check it covers exactly the site grid bbox."""
    x0, y0, x1, y1 = cfg.bbox
    rows = round((y1 - y0) / cfg.dx)
    cols = round((x1 - x0) / cfg.dx)
    if not np.isclose(rows * cfg.dx, y1 - y0) or not np.isclose(
        cols * cfg.dx, x1 - x0
    ):
        raise ValueError("bbox is not a whole number of grid cells")
    with rasterio.open(path) as ds:
        # NoData pixels (LiDAR voids) become NaN so fill_nans replaces them.
        data = ds.read(1, masked=True).astype(np.float64).filled(np.nan)
        transform = ds.transform
    expected = (x0, y1, 1.0, -1.0)
    if (
        not np.allclose(transform.a, expected[2], atol=1e-6)
        or not np.allclose(transform.e, expected[3], atol=1e-6)
        or not np.allclose(transform.c, expected[0], atol=0.5)
        or not np.allclose(transform.f, expected[1], atol=0.5)
    ):
        raise ValueError(f"DTM transform {transform} does not match bbox origin {expected[:2]}")
    if data.shape != (rows * cfg.dx, cols * cfg.dx):
        raise ValueError(
            f"DTM shape {data.shape}, expected {(int(rows * cfg.dx), int(cols * cfg.dx))}"
        )
    return data, transform


def build_dem(lidar_path: Path, cfg: SiteConfig) -> DemResult:
    """SITES §4 step 1: fill voids, block-mean to dx and render_dx."""
    raw_dtm, dtm_transform = read_dtm(lidar_path, cfg)
    dtm, nan_count = fill_nans(raw_dtm)
    factor = int(round(cfg.dx))
    if not np.isclose(factor, cfg.dx):
        raise ValueError("dx must be a whole number of metres for a 1 m DTM")
    render_factor = int(round(cfg.render_dx))
    if not np.isclose(render_factor, cfg.render_dx):
        raise ValueError("render_dx must be a whole number of metres for a 1 m DTM")
    dem = block_mean(dtm, factor).astype(np.float32)
    render_dem = block_mean(dtm, render_factor).astype(np.float32)
    return DemResult(
        dem=dem,
        render_dem=render_dem,
        nan_count=nan_count,
        dtm=dtm,
        dtm_transform=dtm_transform,
    )
