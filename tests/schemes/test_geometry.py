"""Tests for the bank geometry helpers (ENGINE §6 steps 3–4)."""

from __future__ import annotations

from dataclasses import replace

import numpy as np
import pytest
from scipy.ndimage import distance_transform_edt
from shapely.geometry import LineString

from breakline.schemes.geometry import (
    TIE_IN_MAX_M,
    bank_segment,
    dem_value,
    offset_landward,
    tie_in,
)
from breakline.sites import sitepack


@pytest.fixture(scope="module")
def tiny():
    return sitepack.load("tiny")


def _channel_distance(site, point) -> float:
    grid = site.manifest.grid
    col = min(max(int((point.x - grid.x0) // grid.dx), 0), grid.cols - 1)
    row = min(max(int((grid.y_top - point.y) // grid.dx), 0), grid.rows - 1)
    return float(distance_transform_edt(~site.channel)[row, col] * grid.dx)


def _channel_cell(site, point) -> bool:
    grid = site.manifest.grid
    col = min(max(int((point.x - grid.x0) // grid.dx), 0), grid.cols - 1)
    row = min(max(int((grid.y_top - point.y) // grid.dx), 0), grid.rows - 1)
    return bool(site.channel[row, col])


@pytest.mark.parametrize("bank", ["left", "right"])
def test_setback_sign_moves_landward_away_from_channel(tiny, bank: str) -> None:
    seg = bank_segment(tiny, bank, 80, 200)
    offset = offset_landward(seg, bank, 16)
    assert offset.geom_type == "LineString"
    bank_mid = seg.interpolate(0.5, normalized=True)
    offset_mid = offset.interpolate(0.5, normalized=True)
    assert not _channel_cell(tiny, offset_mid)
    assert _channel_distance(tiny, offset_mid) > _channel_distance(tiny, bank_mid)
    # The left bank's land is east (+x) on this north-to-south reach; the right
    # bank's land is west (-x).
    assert (offset_mid.x - bank_mid.x) * (1 if bank == "left" else -1) > 0


@pytest.mark.parametrize("bank", ["left", "right"])
def test_setback_zero_returns_segment(tiny, bank: str) -> None:
    seg = bank_segment(tiny, bank, 80, 200)
    assert offset_landward(seg, bank, 0) is seg


def test_offset_rejects_negative_setback() -> None:
    line = LineString([(0, 0), (10, 0)])
    with pytest.raises(ValueError):
        offset_landward(line, "left", -1)


def test_offset_rejects_empty_offset() -> None:
    # A 16 m setback on a 16 m corner collapses to an empty line.
    line = LineString([(100, 100), (116, 100), (116, 116)])
    assert line.offset_curve(16).is_empty
    with pytest.raises(ValueError):
        offset_landward(line, "left", 16)


def test_offset_on_tight_bend_keeps_longest_part() -> None:
    # A hairpin bend whose inward offset splits into two disjoint parts.
    line = LineString([(0, 0), (10, 0), (10, 10), (20, 10), (20, 0), (30, 0)])
    assert line.offset_curve(-10).geom_type == "MultiLineString"
    result = offset_landward(line, "right", 10)
    assert result.geom_type == "LineString"
    parts = list(line.offset_curve(-10).geoms)
    assert result.length == pytest.approx(max(p.length for p in parts))


@pytest.mark.parametrize("bank", ["left", "right"])
def test_chainage_at_bank_length(tiny, bank: str) -> None:
    length = tiny.banks[bank].length
    full = bank_segment(tiny, bank, 0, length)
    assert full.length == pytest.approx(length)
    tail = bank_segment(tiny, bank, 220, length)
    assert tail.length == pytest.approx(length - 220)
    assert tail.coords[-1] == pytest.approx(tiny.banks[bank].coords[-1])
    # A segment is straight along the bank: chainage b - a is its length.
    seg = bank_segment(tiny, bank, 100, 200)
    assert seg.length == pytest.approx(100)


def test_dem_value_bilinear_and_bounds(tiny) -> None:
    grid = tiny.manifest.grid
    # Cell centre of (row 5, col 10).
    x = grid.x0 + (10 + 0.5) * grid.dx
    y = grid.y_top - (5 + 0.5) * grid.dx
    assert dem_value(tiny.dem, grid, x, y) == pytest.approx(float(tiny.dem[5, 10]))
    # Halfway between two cell centres averages them.
    x_mid = x + 0.5 * grid.dx
    expected = 0.5 * (float(tiny.dem[5, 10]) + float(tiny.dem[5, 11]))
    assert dem_value(tiny.dem, grid, x_mid, y) == pytest.approx(expected)
    assert dem_value(tiny.dem, grid, grid.x0 - 1, y) is None
    assert dem_value(tiny.dem, grid, x, grid.y_top - grid.rows * grid.dx - 1) is None


@pytest.mark.parametrize("bank", ["left", "right"])
def test_tie_in_steps_landward_to_first_high_point(tiny, bank: str) -> None:
    seg = bank_segment(tiny, bank, 100, 200)
    # crest 18.0 m is met at the first dx step on both banks.
    start = tie_in(tiny, seg, bank, "start", 18.0)
    assert start is not None
    assert start.length == pytest.approx(tiny.manifest.grid.dx)
    assert start.coords[0] == pytest.approx(seg.coords[0])
    sign = 1 if bank == "left" else -1
    assert (start.coords[-1][0] - start.coords[0][0]) * sign > 0

    end = tie_in(tiny, seg, bank, "end", 18.0)
    assert end is not None
    assert end.coords[0] == pytest.approx(seg.coords[-1])
    assert (end.coords[-1][0] - end.coords[0][0]) * sign > 0


def test_tie_in_stops_when_dem_reaches_crest_later(tiny) -> None:
    seg = bank_segment(tiny, "left", 100, 200)
    grid = tiny.manifest.grid
    x, y = seg.coords[0]
    # Sample the DEM at the first and second dx steps; choose a crest between.
    z1 = dem_value(tiny.dem, grid, x + grid.dx, y)
    z2 = dem_value(tiny.dem, grid, x + 2 * grid.dx, y)
    assert z1 is not None and z2 is not None and z2 > z1
    result = tie_in(tiny, seg, "left", "start", (z1 + z2) / 2)
    assert result is not None
    assert result.length == pytest.approx(2 * grid.dx)


def test_tie_in_none_when_crest_not_reached(tiny) -> None:
    seg = bank_segment(tiny, "left", 100, 200)
    assert tie_in(tiny, seg, "left", "start", 100.0) is None


def test_tie_in_none_when_domain_edge_reached(tiny) -> None:
    grid = tiny.manifest.grid
    # Start end at (264, 40): landward east, the domain ends at x = 480 m,
    # less than the 300 m search.
    seg = bank_segment(tiny, "left", 280, 320)
    assert seg.coords[0][0] + TIE_IN_MAX_M > grid.x0 + grid.cols * grid.dx
    assert tie_in(tiny, seg, "left", "start", 100.0) is None
    # Even when the ground at the boundary would qualify, the boundary itself
    # is the domain edge, not a tie-in point.
    assert tie_in(tiny, seg, "left", "start", 20.4) is None


def _site_with_dem(dem: np.ndarray) -> object:
    tiny = sitepack.load("tiny")
    rows, cols = dem.shape
    grid = tiny.manifest.grid.model_copy(
        update={"rows": rows, "cols": cols, "dx": 10.0, "x0": 0.0, "y_top": rows * 10.0}
    )
    manifest = tiny.manifest.model_copy(update={"grid": grid})
    return replace(tiny, manifest=manifest, dem=dem.astype(np.float32))


def test_tie_in_stops_at_exactly_300_m() -> None:
    dem = np.zeros((10, 50), dtype=np.float32)
    dem[:, 31:33] = 10.0  # high ground centred on x = 320 m, 300 m from x = 20
    site = _site_with_dem(dem)
    line = LineString([(20, 90), (20, 10)])
    tie = tie_in(site, line, "left", "start", 9.9)
    assert tie is not None
    assert tie.length == pytest.approx(300.0)
    assert tie.coords[-1] == pytest.approx((320.0, 90.0))
    assert tie_in(site, line, "left", "start", 9.9, max_length_m=290.0) is None


def test_tie_in_ignores_ground_beyond_300_m() -> None:
    dem = np.zeros((10, 50), dtype=np.float32)
    dem[:, 32:] = 10.0  # bilinear sample first reaches crest at x = 330 m, 310 m away
    site = _site_with_dem(dem)
    line = LineString([(20, 90), (20, 10)])
    assert tie_in(site, line, "left", "start", 9.9) is None
    # With a longer search the same site does produce a tie-in at 310 m, so
    # the None above comes from the 300 m limit and a 310 m limit would fail.
    tie = tie_in(site, line, "left", "start", 9.9, max_length_m=400.0)
    assert tie is not None
    assert tie.length == pytest.approx(310.0)


def test_tie_in_handles_duplicate_end_vertices(tiny) -> None:
    # A line whose end repeats the previous vertex still has a direction.
    seg = bank_segment(tiny, "left", 100, 200)
    coords = list(seg.coords)
    doubled = LineString(coords + [coords[-1]])
    result = tie_in(tiny, doubled, "left", "end", 18.0)
    assert result is not None
    assert result.length == pytest.approx(tiny.manifest.grid.dx)
