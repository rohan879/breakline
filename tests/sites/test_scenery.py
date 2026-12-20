"""Unit tests for scenery extraction on synthetic rasters (P-scenery)."""

from __future__ import annotations

import numpy as np
from rasterio.transform import from_origin

from breakline.sites.build.scenery import building_heights, extract_trees


def _feature(bid: int, x0: float, y0: float, x1: float, y1: float) -> dict:
    return {
        "type": "Feature",
        "properties": {"id": bid},
        "geometry": {
            "type": "Polygon",
            "coordinates": [[[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]],
        },
    }


def test_building_heights_percentile_clamp_and_default() -> None:
    size = 40
    transform = from_origin(1000.0, 2000.0, 1.0, 1.0)
    dtm = np.full((size, size), 10.0, dtype=np.float32)
    dsm = dtm + 1.0
    # rows 5..14, cols 5..14 -> footprint A (10x10) roof at +7 m with one outlier
    dsm[5:15, 5:15] = dtm[5:15, 5:15] + 7.0
    dsm[5, 5] = 100.0
    # footprint B: tall block clamped to 30 m
    dsm[20:30, 20:30] = dtm[20:30, 20:30] + 50.0
    # footprint C: almost flat, clamped to 2.5 m
    dsm[30:38, 5:15] = dtm[30:38, 5:15] + 0.5
    features = [
        _feature(1, 1005.0, 1985.0, 1015.0, 1995.0),  # covers rows 5..14, cols 5..14
        _feature(2, 1020.0, 1970.0, 1030.0, 1980.0),
        _feature(3, 1005.0, 1962.0, 1015.0, 1970.0),
        _feature(4, 2000.0, 1960.0, 2010.0, 1970.0),  # no raster overlap -> default
    ]
    heights = building_heights(dsm, dtm, transform, features)
    assert heights[1] == 7.0  # 90th percentile ignores the single 100 m outlier
    assert heights[2] == 30.0
    assert heights[3] == 2.5
    assert heights[4] == 6.0


def test_extract_trees_filters_buildings_water_and_thins() -> None:
    size = 60
    transform = from_origin(0.0, 60.0, 1.0, 1.0)
    dtm = np.full((size, size), 20.0, dtype=np.float32)
    fz = dtm + 0.5
    # 20x20 woodland block at rows 10..29, cols 10..29, canopy +6 m, one +12 m tree
    fz[10:30, 10:30] = dtm[10:30, 10:30] + 6.0
    fz[25, 12] = dtm[25, 12] + 12.0
    building = np.zeros((size, size), dtype=bool)
    building[10:20, 10:20] = True
    fz[building] = dtm[building] + 9.0  # roof, must be excluded
    water = np.zeros((size, size), dtype=bool)
    water[20:30, 20:30] = True
    fz[water] = dtm[water] + 8.0  # trees over water, must be excluded

    trees = extract_trees(fz, dtm, transform, building_mask=building, water_mask=water)
    assert len(trees) > 0
    assert len(trees) <= 2500
    for x, y, h, r in trees:
        # local CRS pixel centre: col c -> x = c + 0.5, row r -> y = 60 - (r + 0.5)
        r_idx = int(np.floor(60.0 - y))
        c_idx = int(np.floor(x))
        assert 10 <= r_idx < 30 and 10 <= c_idx < 30
        assert not building[r_idx, c_idx]
        assert not water[r_idx, c_idx]
        assert h >= 3.0
        assert 1.5 <= r <= 5.0
    assert max(t[2] for t in trees) == 12.0  # the tallest pixel is kept in its cell
    assert all(round(r, 1) == r for _, _, _, r in trees)

    # Isolated garden trees: short ones are dropped, tall ones kept.
    fz[45, 45] = dtm[45, 45] + 4.0
    fz[50, 5] = dtm[50, 5] + 8.0
    garden = extract_trees(fz, dtm, transform, building_mask=building, water_mask=water)
    pts = {(round(x, 1), round(y, 1)) for x, y, _h, _r in garden}
    assert (45.5, 60.0 - 45.5) not in pts
    assert (5.5, 60.0 - 50.5) in pts

    # Small cap forces wider cells and fewer points, still deterministic.
    capped = extract_trees(
        fz, dtm, transform, building_mask=building, water_mask=water, max_trees=10
    )
    assert 0 < len(capped) <= 10
    assert capped == extract_trees(
        fz, dtm, transform, building_mask=building, water_mask=water, max_trees=10
    )
