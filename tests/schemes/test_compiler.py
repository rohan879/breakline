"""Tests for the scheme compiler (ENGINE §6, §8)."""

from __future__ import annotations

from dataclasses import replace

import numpy as np
import pytest
from scipy.ndimage import label
from shapely.geometry import LineString

from breakline.contracts import (
    BankElement,
    BankInfo,
    PolylineElement,
    Scheme,
    SchemeOrigin,
)
from breakline.schemes.compiler import CompiledScheme, compile_scheme
from breakline.sites import sitepack
from breakline.sites.sitepack import BuildingCells


@pytest.fixture(scope="module")
def tiny():
    return sitepack.load("tiny")


def _scheme(*elements, scheme_id: str = "test") -> Scheme:
    banks = [e for e in elements if isinstance(e, BankElement)]
    polys = [e for e in elements if isinstance(e, PolylineElement)]
    return Scheme(
        scheme_id=scheme_id,
        label=scheme_id,
        bank_elements=banks,
        polyline_elements=polys,
        origin=SchemeOrigin(kind="ai"),
    )


def _bank(
    bank: str = "left",
    setback: int = 16,
    from_ch: float = 40,
    to_ch: float = 160,
    crest: float = 18.6,
    kind: str = "wall",
) -> BankElement:
    return BankElement(
        kind=kind,
        bank=bank,
        setback_m=setback,
        from_ch_m=from_ch,
        to_ch_m=to_ch,
        crest_m_aod=crest,
    )


def _poly(
    coords: list[tuple[float, float]],
    crest: float = 19.0,
    kind: str = "wall",
    source: str = "user",
) -> PolylineElement:
    return PolylineElement(kind=kind, coords=coords, crest_m_aod=crest, source=source)


def _codes(compiled: CompiledScheme) -> list[str]:
    return [d.code for d in compiled.diagnostics]


def _diag(compiled: CompiledScheme, code: str):
    matches = [d for d in compiled.diagnostics if d.code == code]
    assert matches, f"expected {code}, got {_codes(compiled)}"
    return matches[0]


# ---------- valid compilation and geometry ----------


def test_valid_bank_element_compiles(tiny) -> None:
    compiled = compile_scheme(tiny, _scheme(_bank()))
    assert compiled.feasible
    assert compiled.diagnostics == []
    assert len(compiled.stats) == 1
    assert len(compiled.element_cells) == 1
    assert len(compiled.element_lines) == 1
    stat = compiled.stats[0]
    assert stat.index == 0
    assert stat.kind == "wall"
    # Main line 120 m plus two tie-ins, each a whole number of dx steps.
    dx = tiny.manifest.grid.dx
    assert stat.length_m > 120.0
    assert (stat.length_m - 120.0) % dx == pytest.approx(0.0, abs=1e-6)
    assert stat.footprint_cells == len(compiled.element_cells[0])
    coords = [(float(x), float(y)) for x, y in compiled.element_lines[0].coords]
    assert (280.0, 280.0) in coords  # main line start
    assert (280.0, 160.0) in coords  # main line end
    assert stat.line == coords
    # The footprint is the union of element cells and the DEM was raised.
    rows, cols = tiny.dem.shape
    mask = np.zeros(rows * cols, dtype=bool)
    mask[compiled.element_cells[0]] = True
    assert np.array_equal(compiled.footprint.ravel(), mask)
    assert compiled.dem.dtype == np.float32
    # The original DEM is untouched.
    assert not np.array_equal(compiled.dem, tiny.dem)
    assert np.array_equal(tiny.dem, sitepack.load("tiny").dem)


def test_setback_sign_places_footprint_landward(tiny) -> None:
    # ENGINE §8: for both banks the offset midpoint is not channel and lies
    # farther from the channel than the bank line.
    from scipy.ndimage import distance_transform_edt

    grid = tiny.manifest.grid
    dist = distance_transform_edt(~tiny.channel) * grid.dx
    for bank in ("left", "right"):
        compiled = compile_scheme(tiny, _scheme(_bank(bank=bank)))
        assert compiled.feasible
        line = compiled.element_lines[0]
        mid = line.interpolate(0.5, normalized=True)
        col = int((mid.x - grid.x0) // grid.dx)
        row = int((grid.y_top - mid.y) // grid.dx)
        assert not tiny.channel[row, col]
        bank_x = tiny.banks[bank].coords[0][0]
        bank_col = int((bank_x - grid.x0) // grid.dx)
        assert dist[row, col] > dist[row, bank_col]
        if bank == "left":
            assert mid.x > bank_x
        else:
            assert mid.x < bank_x


def test_dem_raised_only_on_element_cells(tiny) -> None:
    compiled = compile_scheme(tiny, _scheme(_bank(crest=18.6)))
    cells = compiled.element_cells[0]
    cell_mask = np.zeros(tiny.dem.size, dtype=bool)
    cell_mask[cells] = True
    footprint = compiled.footprint.ravel()
    below = tiny.dem.ravel() < 18.6
    assert np.allclose(compiled.dem.ravel()[cell_mask & below], 18.6, atol=1e-5)
    # A cell already at or above crest keeps its original value.
    assert np.array_equal(
        compiled.dem.ravel()[cell_mask & ~below], tiny.dem.ravel()[cell_mask & ~below]
    )
    assert np.array_equal(
        compiled.dem.ravel()[~footprint], tiny.dem.ravel()[~footprint]
    )


def test_stats_heights_use_original_dem_over_element_cells(tiny) -> None:
    compiled = compile_scheme(tiny, _scheme(_bank(crest=18.6)))
    stat = compiled.stats[0]
    g = tiny.dem.ravel()[compiled.element_cells[0]].astype(np.float64)
    expected = np.maximum(0.0, 18.6 - g)
    assert stat.mean_height_m == pytest.approx(float(expected.mean()))
    assert stat.max_height_m == pytest.approx(float(expected.max()))


def test_element_order_is_banks_then_polylines(tiny) -> None:
    scheme = _scheme(
        _poly([(313, 231), (315, 230)], crest=19.0),
        _bank(),
        _bank(from_ch=140, to_ch=200),
        _poly([(100, 100), (140, 100)], crest=19.5),
    )
    compiled = compile_scheme(tiny, scheme)
    assert [s.index for s in compiled.stats] == [0, 1, 2, 3]
    assert [s.kind for s in compiled.stats] == ["wall"] * 4
    assert (280.0, 280.0) in list(compiled.element_lines[0].coords)
    assert compiled.element_lines[2].coords[0] == pytest.approx((313.0, 231.0))
    assert compiled.element_lines[3].coords[0] == pytest.approx((100.0, 100.0))


def test_chainage_exactly_at_bank_length_is_valid(tiny) -> None:
    length = tiny.banks["left"].length
    compiled = compile_scheme(tiny, _scheme(_bank(from_ch=200, to_ch=length)))
    assert compiled.feasible
    assert "bad_chainage" not in _codes(compiled)
    coords = list(compiled.element_lines[0].coords)
    # The downstream end of the main line reaches the bank end point.
    assert (280.0, 120.0) in coords
    assert (280.0, 0.0) in coords
    # The tie-in at the downstream end hits the domain edge.
    open_ends = [d for d in compiled.diagnostics if d.code == "open_end"]
    assert len(open_ends) == 1
    assert open_ends[0].location == pytest.approx((280.0, 0.0))


def test_polyline_skips_tie_ins_and_open_end(tiny) -> None:
    # A short polyline far from any edge with unreachable crest would give
    # open_end warnings if tie-ins were applied.
    compiled = compile_scheme(
        tiny, _scheme(_poly([(100, 100), (140, 100)], crest=100.0))
    )
    assert "open_end" not in _codes(compiled)
    line = compiled.element_lines[0]
    assert list(line.coords) == [(100.0, 100.0), (140.0, 100.0)]
    assert compiled.stats[0].length_m == pytest.approx(40.0)


def test_embankment_is_buffered_three_cells_wide(tiny) -> None:
    # A polyline through the centre of land column 35: dx buffer covers 3 columns.
    compiled = compile_scheme(
        tiny,
        _scheme(_poly([(284.0, 200.0), (284.0, 120.0)], crest=19.0, kind="embankment")),
    )
    assert compiled.feasible
    rows = np.where(compiled.footprint.any(axis=1))[0]
    cols = np.where(compiled.footprint.any(axis=0))[0]
    assert cols.tolist() == [34, 35, 36]
    assert len(rows) >= 10
    # Away from the round end caps the footprint is three cells wide.
    mid_row = int((320.0 - 160.0) // tiny.manifest.grid.dx)
    assert compiled.footprint[mid_row].sum() == 3


# ---------- critical diagnostics, one fixture per code ----------


def test_bad_setback(tiny) -> None:
    compiled = compile_scheme(tiny, _scheme(_bank(setback=24)))
    diag = _diag(compiled, "bad_setback")
    assert diag.severity == "critical"
    assert diag.source == "compiler"
    assert diag.element_index == 0
    assert not compiled.feasible
    assert compiled.stats == []
    assert not compiled.footprint.any()
    assert np.array_equal(compiled.dem, tiny.dem)


@pytest.mark.parametrize(
    "from_ch,to_ch",
    [(-8, 120), (200, 328), (120, 120), (160, 120)],
)
def test_bad_chainage(tiny, from_ch: float, to_ch: float) -> None:
    compiled = compile_scheme(tiny, _scheme(_bank(from_ch=from_ch, to_ch=to_ch)))
    diag = _diag(compiled, "bad_chainage")
    assert diag.severity == "critical"
    assert diag.element_index == 0
    assert not compiled.feasible
    assert compiled.stats == []


def test_too_short(tiny) -> None:
    dx = tiny.manifest.grid.dx
    # 3*dx - 1 m is too short; exactly 3*dx is allowed.
    short = compile_scheme(tiny, _scheme(_bank(from_ch=40, to_ch=40 + 3 * dx - 1)))
    diag = _diag(short, "too_short")
    assert diag.severity == "critical"
    assert diag.element_index == 0
    assert not short.feasible
    ok = compile_scheme(tiny, _scheme(_bank(from_ch=40, to_ch=40 + 3 * dx)))
    assert ok.feasible


def test_too_short_tolerates_float_chainage_boundary(tiny) -> None:
    # 64.1 - 40.1 is 23.999999999999993 in binary floating point.
    ok = compile_scheme(tiny, _scheme(_bank(from_ch=40.1, to_ch=64.1)))
    assert "too_short" not in _codes(ok)
    assert ok.feasible
    short = compile_scheme(tiny, _scheme(_bank(from_ch=40.1, to_ch=64.0)))
    assert _diag(short, "too_short").severity == "critical"


def test_crosses_channel_and_removes_cells(tiny) -> None:
    # Right bank at setback 0 rasterises onto channel column 27.
    compiled = compile_scheme(tiny, _scheme(_bank(bank="right", setback=0, crest=19.5)))
    diag = _diag(compiled, "crosses_channel")
    assert diag.severity == "critical"
    assert diag.element_index == 0
    assert not compiled.feasible
    assert not (compiled.footprint & tiny.channel).any()


def test_channel_cells_below_threshold_are_removed(tiny) -> None:
    # A long polyline across the channel: about 6 of 38 cells are channel.
    compiled = compile_scheme(
        tiny, _scheme(_poly([(100, 156), (400, 156)], crest=19.5))
    )
    assert "crosses_channel" not in _codes(compiled)
    assert compiled.feasible
    assert not (compiled.footprint & tiny.channel).any()
    assert compiled.stats[0].footprint_cells == int(compiled.footprint.sum())
    assert compiled.stats[0].footprint_cells < 38


def test_setback_zero_on_channel_bank_removes_all_main_cells(tiny) -> None:
    # Left bank setback 0 lands on column 33 (land), not channel.
    compiled = compile_scheme(tiny, _scheme(_bank(bank="left", setback=0, crest=18.4)))
    assert compiled.feasible
    assert not (compiled.footprint & tiny.channel).any()
    assert compiled.stats[0].footprint_cells > 0


def test_crest_too_low(tiny) -> None:
    # Ground at setback 16 is about 18.2 m; crest 18.3 leaves < 0.3 m.
    compiled = compile_scheme(tiny, _scheme(_bank(crest=18.3)))
    diag = _diag(compiled, "crest_too_low")
    assert diag.severity == "critical"
    assert diag.element_index == 0
    assert not compiled.feasible


@pytest.mark.parametrize(
    "kind,crest", [("wall", 22.0), ("embankment", 22.0), ("demountable", 20.8)]
)
def test_crest_too_high(tiny, kind: str, crest: float) -> None:
    compiled = compile_scheme(tiny, _scheme(_bank(crest=crest, kind=kind)))
    diag = _diag(compiled, "crest_too_high")
    assert diag.severity == "critical"
    assert diag.element_index == 0
    assert not compiled.feasible


def test_demountable_allows_crest_up_to_2_25_m(tiny) -> None:
    # Ground ~18.2 m: crest 20.4 is 2.2 m above ground, within the 2.25 m limit.
    compiled = compile_scheme(tiny, _scheme(_bank(crest=20.4, kind="demountable")))
    assert "crest_too_high" not in _codes(compiled)


def test_crosses_building_one_cell_is_warning(tiny) -> None:
    # Inside building 0's cell (row 11, col 39).
    compiled = compile_scheme(
        tiny, _scheme(_poly([(313, 231), (315, 230)], crest=19.0))
    )
    diag = _diag(compiled, "crosses_building")
    assert diag.severity == "warning"
    assert diag.element_index == 0
    assert "1 building" in diag.message
    assert compiled.feasible


def test_crosses_building_two_cells_is_critical(tiny) -> None:
    # Vertical line through column 40 across rows 11 and 12 of building 0.
    compiled = compile_scheme(
        tiny, _scheme(_poly([(324, 230), (324, 222)], crest=19.5))
    )
    diag = _diag(compiled, "crosses_building")
    assert diag.severity == "critical"
    assert "1 building" in diag.message
    assert "(main line)" in diag.message
    assert not compiled.feasible


def test_crosses_building_names_tie_in_source(tiny) -> None:
    # Main line at left bank setback 0, ch 48-88, is clear of buildings; the
    # end tie-in alone crosses 3 buildings.
    compiled = compile_scheme(
        tiny,
        _scheme(_bank(bank="left", setback=0, from_ch=48, to_ch=88, crest=19.5)),
    )
    diag = _diag(compiled, "crosses_building")
    assert diag.severity == "critical"
    assert "3 buildings" in diag.message
    assert "(end tie-in)" in diag.message
    assert "main line" not in diag.message


def test_crosses_building_counts_distinct_buildings(tiny) -> None:
    # Across buildings 0 and 1 (row 12, columns 39 to 44).
    compiled = compile_scheme(
        tiny, _scheme(_poly([(316, 220), (352, 220)], crest=19.5))
    )
    diag = _diag(compiled, "crosses_building")
    assert diag.severity == "critical"
    assert "2 buildings" in diag.message


def test_outside_domain(tiny) -> None:
    compiled = compile_scheme(
        tiny,
        _scheme(
            _bank(),
            _poly([(400, 100), (500, 100)], crest=19.0),
        ),
    )
    diag = _diag(compiled, "outside_domain")
    assert diag.severity == "critical"
    assert diag.element_index == 1
    assert not compiled.feasible
    # The valid bank element still compiled; the polyline was skipped.
    assert [s.index for s in compiled.stats] == [0]


def test_too_many_elements(tiny) -> None:
    elements = [_bank(from_ch=40 + 8 * i, to_ch=40 + 8 * i + 32) for i in range(7)]
    compiled = compile_scheme(tiny, _scheme(*elements))
    diag = _diag(compiled, "too_many_elements")
    assert diag.severity == "critical"
    assert diag.element_index is None
    assert not compiled.feasible
    assert compiled.stats == []
    assert compiled.element_cells == []
    assert compiled.element_lines == []
    assert not compiled.footprint.any()
    assert np.array_equal(compiled.dem, tiny.dem)


def _ea_assets(n: int) -> list[PolylineElement]:
    # Short walls on the west floodplain, clear of the channel (cols 27-32).
    return [
        _poly([(20.0, 20.0 + 16 * i), (60.0, 20.0 + 16 * i)], source="ea_asset")
        for i in range(n)
    ]


def test_ea_assets_do_not_count_toward_element_limit(tiny) -> None:
    # ENGINE §6 steps 1 and 11: the EA baseline (17 assets at Bewdley) must stay feasible.
    compiled = compile_scheme(tiny, _scheme(*_ea_assets(17)))
    assert "too_many_elements" not in _codes(compiled)
    assert compiled.feasible
    assert len(compiled.stats) == 17


def test_ea_assets_with_six_counted_elements_compile(tiny) -> None:
    banks = [_bank(from_ch=40 + 8 * i, to_ch=40 + 8 * i + 32) for i in range(6)]
    compiled = compile_scheme(tiny, _scheme(*banks, *_ea_assets(3)))
    assert "too_many_elements" not in _codes(compiled)
    assert len(compiled.stats) == 9


def test_user_polylines_still_count_toward_element_limit(tiny) -> None:
    banks = [_bank(from_ch=40 + 8 * i, to_ch=40 + 8 * i + 32) for i in range(6)]
    user = _poly([(20.0, 20.0), (60.0, 20.0)], source="user")
    compiled = compile_scheme(tiny, _scheme(*banks, user, *_ea_assets(3)))
    diag = _diag(compiled, "too_many_elements")
    assert diag.severity == "critical"
    assert diag.value == 7
    assert not compiled.feasible


def test_ea_asset_outside_domain_is_warning_and_keeps_in_grid_cells(tiny) -> None:
    # ENGINE §6 step 11: as-built EA assets keep the EA baseline feasible. The
    # grid ends at x = 480 m; the off-grid part is dropped by rasterising.
    line = [(400.0, 100.0), (560.0, 100.0)]
    compiled = compile_scheme(tiny, _scheme(_poly(line, source="ea_asset")))
    diag = _diag(compiled, "outside_domain")
    assert diag.severity == "warning"
    assert compiled.feasible
    [stats] = compiled.stats
    assert stats.length_m == pytest.approx(160.0)
    assert stats.footprint_cells > 0
    cols = compiled.element_cells[0] % tiny.manifest.grid.cols
    assert cols.min() >= 400 // 8


def test_ea_asset_wholly_off_grid_is_warning_with_no_cells(tiny) -> None:
    line = [(600.0, 100.0), (700.0, 100.0)]
    compiled = compile_scheme(tiny, _scheme(_poly(line, source="ea_asset")))
    assert _diag(compiled, "outside_domain").severity == "warning"
    assert compiled.feasible
    [stats] = compiled.stats
    assert stats.footprint_cells == 0
    assert stats.length_m == pytest.approx(100.0)


def test_ea_asset_crossing_channel_is_warning_and_channel_cells_removed(tiny) -> None:
    # Cols 22-31 at y = 160 m; channel cols 27-31 are half of them.
    line = [(180.0, 160.0), (250.0, 160.0)]
    compiled = compile_scheme(tiny, _scheme(_poly(line, crest=19.5, source="ea_asset")))
    diag = _diag(compiled, "crosses_channel")
    assert diag.severity == "warning"
    assert diag.value > 0.2
    assert compiled.feasible
    assert compiled.footprint.any()
    assert not (compiled.footprint & tiny.channel).any()


def test_user_polyline_crossing_channel_stays_critical(tiny) -> None:
    line = [(180.0, 160.0), (250.0, 160.0)]
    compiled = compile_scheme(tiny, _scheme(_poly(line, crest=19.5, source="user")))
    assert _diag(compiled, "crosses_channel").severity == "critical"
    assert not compiled.feasible


# ---------- warnings ----------


def test_open_end_warning_when_no_tie_in(tiny) -> None:
    # Crest above any ground reached before the domain edge: no tie-in,
    # warning at each main-line end.
    compiled = compile_scheme(tiny, _scheme(_bank(crest=20.6)))
    open_ends = [d for d in compiled.diagnostics if d.code == "open_end"]
    assert len(open_ends) == 2
    assert all(d.severity == "warning" for d in open_ends)
    assert all(d.source == "compiler" and d.element_index == 0 for d in open_ends)
    ends = {tuple(round(v, 3) for v in d.location) for d in open_ends}
    assert ends == {(280.0, 280.0), (280.0, 160.0)}
    # The element still compiles and remains feasible (warning only).
    assert compiled.feasible
    assert compiled.stats[0].length_m == pytest.approx(120.0)


def test_tie_in_hitting_domain_edge_is_open_end(tiny) -> None:
    # ch 280-320: 200 m to the east domain edge, less than the 300 m search,
    # and a crest above any ground on the way there.
    compiled = compile_scheme(tiny, _scheme(_bank(from_ch=280, to_ch=320, crest=20.6)))
    open_ends = [d for d in compiled.diagnostics if d.code == "open_end"]
    assert len(open_ends) == 2
    assert all(d.severity == "warning" for d in open_ends)
    assert compiled.feasible


def test_ea_asset_downgrades_building_and_height_diagnostics(tiny) -> None:
    # Two building cells and a crest above the wall limit.
    compiled = compile_scheme(
        tiny,
        _scheme(
            _poly(
                [(324, 230), (324, 222)],
                crest=22.5,
                kind="wall",
                source="ea_asset",
            )
        ),
    )
    building = _diag(compiled, "crosses_building")
    height = _diag(compiled, "crest_too_high")
    assert building.severity == "warning"
    assert height.severity == "warning"
    assert compiled.feasible


def test_messages_are_one_sentence_and_at_most_140_chars(tiny) -> None:
    schemes = [
        _scheme(_bank(setback=24)),
        _scheme(_bank(from_ch=-8, to_ch=120)),
        _scheme(_bank(from_ch=40, to_ch=50)),
        _scheme(_bank(crest=18.3)),
        _scheme(_bank(crest=22.0)),
        _scheme(_bank(bank="right", setback=0, crest=19.5)),
        _scheme(_poly([(324, 230), (324, 222)], crest=19.5)),
        _scheme(_poly([(400, 100), (500, 100)], crest=19.0)),
        _scheme(*[_bank() for _ in range(7)]),
        _scheme(_bank(crest=100.0)),
    ]
    for scheme in schemes:
        compiled = compile_scheme(tiny, scheme)
        for diag in compiled.diagnostics:
            assert len(diag.message) <= 140, diag.message
            assert "\n" not in diag.message
            assert diag.message[0].isupper()


# ---------- 8-connected footprint blocks 4-connected flow ----------


def _empty_site(tiny, banks: dict[str, LineString] | None = None):
    rows, cols = tiny.dem.shape
    manifest = tiny.manifest
    if banks is not None:
        manifest = manifest.model_copy(
            update={
                "banks": [
                    BankInfo(bank=bank, length_m=line.length)
                    for bank, line in banks.items()
                ]
            }
        )
    return replace(
        tiny,
        manifest=manifest,
        dem=np.full((rows, cols), 10.0, dtype=np.float32),
        channel=np.zeros((rows, cols), dtype=bool),
        banks=banks if banks is not None else tiny.banks,
        building_cells=BuildingCells(
            bld_ptr=np.zeros(1, dtype=np.int64),
            bld_cells=np.array([], dtype=np.int32),
        ),
    )


def test_diagonal_wall_is_8_connected_and_blocks_4_connected_flow(tiny) -> None:
    # Diagonal across the whole grid, corner to corner, on a synthetic flat
    # site with no channel so the wall is unbroken.
    site = _empty_site(tiny)
    compiled = compile_scheme(
        site,
        _scheme(_poly([(0.0, 320.0), (480.0, 0.0)], crest=10.5)),
    )
    assert compiled.feasible
    wall = compiled.footprint
    structure8 = np.ones((3, 3), dtype=int)
    _, n_wall = label(wall, structure=structure8)
    assert n_wall == 1, "wall must be one 8-connected component"
    structure4 = np.array([[0, 1, 0], [1, 1, 1], [0, 1, 0]])
    _, n_open = label(~wall, structure=structure4)
    assert n_open == 2, "the wall must split the 4-connected floodplain"


# ---------- edge cases from the task ----------


def test_offset_tight_bend_keeps_longest_part_in_compiler(tiny) -> None:
    # A zigzag whose left-side (+16 m) offset splits into two parts.
    hairpin = LineString(
        [(200, 240), (232, 272), (264, 240), (296, 272), (264, 256), (296, 224)]
    )
    offset = hairpin.offset_curve(16)
    assert offset.geom_type == "MultiLineString"
    longest = max(part.length for part in offset.geoms)
    site = _empty_site(tiny, banks={"left": hairpin, "right": hairpin})
    compiled = compile_scheme(
        site,
        _scheme(
            _bank(
                setback=16,
                from_ch=0,
                to_ch=hairpin.length,
                crest=10.5,
            )
        ),
    )
    assert compiled.feasible
    # Flat ground below crest means no tie-ins: the main line is the longest part.
    assert compiled.stats[0].length_m == pytest.approx(longest)
    assert compiled.stats[0].footprint_cells > 0


# ---------- review regressions ----------


def test_empty_offset_is_critical_not_a_crash(tiny) -> None:
    # A 16 m left offset on this U-shaped bank collapses to an empty line.
    bank_line = LineString([(200, 200), (215, 200), (215, 215), (200, 215)])
    assert bank_line.offset_curve(16).is_empty
    site = _empty_site(tiny, banks={"left": bank_line, "right": bank_line})
    compiled = compile_scheme(
        site,
        _scheme(
            _bank(
                bank="left",
                setback=16,
                from_ch=0,
                to_ch=bank_line.length,
                crest=10.5,
            )
        ),
    )
    diag = _diag(compiled, "bad_setback")
    assert diag.severity == "critical"
    assert diag.element_index == 0
    assert not compiled.feasible
    assert compiled.stats == []
    assert not compiled.footprint.any()
    assert np.array_equal(compiled.dem, site.dem)


@pytest.mark.parametrize("kind", ["bank", "polyline"])
def test_non_finite_crest_is_critical_and_not_applied(tiny, kind: str) -> None:
    element = (
        _bank(crest=float("nan"))
        if kind == "bank"
        else _poly([(100, 100), (140, 100)], crest=float("nan"))
    )
    compiled = compile_scheme(tiny, _scheme(element))
    diag = _diag(compiled, "crest_too_low")
    assert diag.severity == "critical"
    assert diag.element_index == 0
    assert not compiled.feasible
    assert compiled.stats == []
    assert np.isfinite(compiled.dem).all()
    assert np.array_equal(compiled.dem, tiny.dem)


@pytest.mark.parametrize(
    "coords",
    [[(480, 40), (480, 200)], [(40, 0), (200, 0)]],
)
def test_boundary_wall_covers_no_cells_is_critical(tiny, coords) -> None:
    compiled = compile_scheme(tiny, _scheme(_poly(coords, crest=19.0)))
    diag = _diag(compiled, "outside_domain")
    assert diag.severity == "critical"
    assert diag.element_index == 0
    assert not compiled.feasible
    assert compiled.stats == []
    assert not compiled.footprint.any()
    assert np.array_equal(compiled.dem, tiny.dem)


def test_embankment_uses_geometric_dx_buffer(tiny) -> None:
    compiled = compile_scheme(
        tiny,
        _scheme(_poly([(284, 210), (364, 290)], crest=19.5, kind="embankment")),
    )
    # Rasterising the dx buffer covers 59 cells; square dilation covered 69
    # and wrongly made the one building cell overlap critical.
    assert int(compiled.footprint.sum()) == 59
    diag = _diag(compiled, "crosses_building")
    assert diag.severity == "warning"
    assert compiled.feasible


def test_boundary_embankment_buffer_covers_cells(tiny) -> None:
    site = _empty_site(tiny)
    compiled = compile_scheme(
        site,
        _scheme(_poly([(40, 0), (200, 0)], crest=10.5, kind="embankment")),
    )
    assert "outside_domain" not in _codes(compiled)
    assert int(compiled.footprint.sum()) == 23
    assert compiled.feasible


@pytest.mark.parametrize("bank,cols", [("left", [34, 35]), ("right", [24, 25])])
def test_grid_aligned_embankment_matches_geometric_buffer(tiny, bank, cols) -> None:
    # Default setback-16 alignments sit on grid boundaries (x = 280 and 200);
    # the dx buffer spans exactly two raster cells there.
    compiled = compile_scheme(tiny, _scheme(_bank(bank=bank, kind="embankment")))
    assert compiled.feasible
    mid_row = int((320.0 - 220.0) // tiny.manifest.grid.dx)
    assert np.where(compiled.footprint[mid_row])[0].tolist() == cols


def test_float32_overflow_crest_is_critical_and_not_applied(tiny) -> None:
    # 1e40 is finite in float64 but overflows the float32 DEM.
    compiled = compile_scheme(
        tiny,
        _scheme(
            _poly(
                [(100, 100), (140, 100)],
                crest=1e40,
                kind="wall",
                source="ea_asset",
            )
        ),
    )
    diag = _diag(compiled, "crest_too_high")
    assert diag.severity == "critical"
    assert diag.element_index == 0
    assert not compiled.feasible
    assert compiled.stats == []
    assert np.isfinite(compiled.dem).all()
    assert np.array_equal(compiled.dem, tiny.dem)
    assert len(diag.message) <= 140


def test_bad_setback_names_bank_chainage_and_location(tiny) -> None:
    compiled = compile_scheme(tiny, _scheme(_bank(setback=24)))
    diag = _diag(compiled, "bad_setback")
    assert diag.severity == "critical"
    assert "left bank" in diag.message
    assert "ch 100 m" in diag.message
    assert diag.location == pytest.approx((264.0, 220.0))
    assert len(diag.message) <= 140


@pytest.mark.parametrize("crest", [float(np.finfo(np.float32).max), -1e30])
def test_extreme_crest_messages_stay_within_140_chars(tiny, crest: float) -> None:
    # A crest inside the float32 range is not rejected up front; its
    # diagnostics must still respect the 140-character message limit.
    compiled = compile_scheme(tiny, _scheme(_bank(crest=crest)))
    assert not compiled.feasible
    for diag in compiled.diagnostics:
        assert len(diag.message) <= 140, diag.message


def test_crest_too_high_message_reports_height_above_ground(tiny) -> None:
    compiled = compile_scheme(tiny, _scheme(_bank(crest=22.0)))
    diag = _diag(compiled, "crest_too_high")
    # Ground under the wall is about 18.2 m, so the wall is about 3.8 m high.
    assert diag.value == pytest.approx(3.8, abs=0.05)
    assert f"{diag.value:.1f} m above ground" in diag.message
    assert "max 3.00 m for walls" in diag.message


def test_exact_crest_limits_are_allowed(tiny) -> None:
    site = replace(
        _empty_site(tiny),
        dem=np.full(tiny.dem.shape, 32.0, dtype=np.float32),
    )
    # 32.3 - 32.0 is 0.299999... in binary floating point.
    at_min = compile_scheme(site, _scheme(_poly([(100, 100), (140, 100)], crest=32.3)))
    assert "crest_too_low" not in _codes(at_min)
    assert at_min.feasible
    at_max = compile_scheme(site, _scheme(_poly([(100, 100), (140, 100)], crest=35.0)))
    assert "crest_too_high" not in _codes(at_max)
    assert at_max.feasible


# ---------- performance ----------


def test_compile_six_elements_on_tiny(tiny) -> None:
    elements = [
        _bank(from_ch=40, to_ch=120),
        _bank(bank="right", from_ch=40, to_ch=120),
        _bank(from_ch=140, to_ch=200),
        _bank(bank="right", from_ch=140, to_ch=200),
        _poly([(100, 200), (100, 160)], crest=19.0),
        _poly([(300, 200), (300, 160)], crest=19.0),
    ]
    compiled = compile_scheme(tiny, _scheme(*elements))
    assert len(compiled.stats) == 6


def test_compile_six_elements_on_bewdley_under_30ms() -> None:
    pack_dir = sitepack.SITEPACKS_ROOT / "bewdley"
    if not (pack_dir / "manifest.json").exists():
        pytest.skip("Bewdley site pack not built yet (P1-B1)")
    import time

    site = sitepack.load("bewdley")
    manifest = site.manifest
    banks = {info.bank: info for info in manifest.banks}
    elements = []
    for bank, info in banks.items():
        length = info.length_m
        for k in range(3):
            start = 50.0 + k * (length - 150.0) / 3
            elements.append(
                _bank(
                    bank=bank,
                    setback=manifest.setbacks_m[-1],
                    from_ch=start,
                    to_ch=start + 80.0,
                    crest=100.0,
                )
            )
    scheme = _scheme(*elements)
    # Warm up once, then time.
    compile_scheme(site, scheme)
    times = []
    for _ in range(5):
        t0 = time.perf_counter()
        compile_scheme(site, scheme)
        times.append(time.perf_counter() - t0)
    assert float(np.median(times)) < 0.030
