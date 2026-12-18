"""Tests for impacts diagnostics (IMPACTS §3.2, §7) on the tiny site."""

from __future__ import annotations

import dataclasses
import math
import re
from dataclasses import dataclass

import numpy as np
import pytest
from shapely.geometry import LineString
from shapely.ops import substring

from scipy.ndimage import distance_transform_edt

from breakline.contracts import (
    BankElement,
    Brief,
    Diagnostic,
    ElementStats,
    Scheme,
    SchemeOrigin,
)
from breakline.engine.solver import simulate
from breakline.impacts import baseline_state, evaluate
from breakline.impacts.diagnostics import _compass_end, _protected_zone
from breakline.schemes.compiler import CompiledScheme, compile_scheme
from breakline.sites.sitepack import SitePack, load

# Bank alignments on the tiny site (run north -> south, downstream).
LEFT_WALL = LineString([(264.0, 320.0), (264.0, 0.0)])  # east bank
RIGHT_WALL = LineString([(216.0, 320.0), (216.0, 0.0)])  # west bank


@dataclass
class FakeRunOutput:
    """Stand-in for breakline.engine.solver.RunOutput (ENGINE §3) built by hand."""

    max_depth: np.ndarray
    frames: np.ndarray
    frame_times_s: list[float]
    outflow_m3s: np.ndarray
    down_stage_max_m: float
    mass_error_pct: float
    unstable: bool
    wall_s: float


def _out(site: SitePack, h: np.ndarray, q_peak: float = 0.0, down: float = 0.0):
    rows, cols = site.dem.shape
    return FakeRunOutput(
        max_depth=h.astype(np.float32),
        frames=np.zeros((0, rows, cols), dtype=np.float32),
        frame_times_s=[],
        outflow_m3s=np.array([q_peak], dtype=np.float32),
        down_stage_max_m=down,
        mass_error_pct=0.01,
        unstable=False,
        wall_s=0.1,
    )


def _compiled(
    site: SitePack,
    elements: list[tuple[str, LineString, np.ndarray, float]] | None = None,
    footprint: np.ndarray | None = None,
    diagnostics: list[Diagnostic] | None = None,
) -> CompiledScheme:
    """Build a CompiledScheme by hand.

    elements = [(kind, line, cells, mean_height_m)].
    """
    rows, cols = site.dem.shape
    elements = elements or []
    stats = [
        ElementStats(
            index=i,
            kind=kind,
            length_m=float(line.length),
            mean_height_m=mean_h,
            max_height_m=mean_h,
            footprint_cells=int(len(cells)),
            line=[(float(x), float(y)) for x, y in line.coords],
        )
        for i, (kind, line, cells, mean_h) in enumerate(elements)
    ]
    return CompiledScheme(
        scheme_id="s-test",
        dem=site.dem.copy(),
        footprint=np.zeros((rows, cols), dtype=bool)
        if footprint is None
        else footprint,
        element_cells=[
            np.asarray(cells, dtype=np.int64) for _, _, cells, _ in elements
        ],
        element_lines=[line for _, line, _, _ in elements],
        stats=stats,
        diagnostics=diagnostics or [],
    )


def _brief(**kw) -> Brief:
    base = dict(
        site_id="tiny",
        event_id="synth",
        budget_gbp=15_000_000.0,
        priority_areas=[],
        max_new_flooded_properties=0,
        max_downstream_rise_m=0.05,
    )
    base.update(kw)
    return Brief(**base)


def _building_cells(site: SitePack, b: int) -> np.ndarray:
    ptr = site.building_cells.bld_ptr
    return site.building_cells.bld_cells[ptr[b] : ptr[b + 1]]


def _wet_buildings(
    site: SitePack, indices: list[int], depth: float = 1.0
) -> np.ndarray:
    h = np.zeros(site.dem.shape, dtype=np.float32)
    for b in indices:
        h.ravel()[_building_cells(site, b)] = depth
    return h


def _col_cells(site: SitePack, col: int, rows=None) -> np.ndarray:
    grid = site.manifest.grid
    if rows is None:
        rows = range(grid.rows)
    return np.array([r * grid.cols + col for r in rows], dtype=np.int64)


def _by_code(diags: list[Diagnostic], code: str) -> list[Diagnostic]:
    return [d for d in diags if d.code == code]


# ---------- overtopped (§3.2) ----------


def test_overtopped_thresholds_location_value_and_message() -> None:
    site = load("tiny")
    cells = _col_cells(site, 33)
    compiled = _compiled(site, [("wall", LEFT_WALL, cells, 1.5)])
    base = baseline_state(site, _out(site, np.zeros(site.dem.shape)))

    def run(depth: float, row: int):
        h = np.zeros(site.dem.shape, dtype=np.float32)
        h[row, 33] = depth
        return evaluate(site, _brief(), compiled, _out(site, h), base)

    _, diags = run(0.049, 10)
    assert _by_code(diags, "overtopped") == []

    _, diags = run(0.05, 10)
    d = _by_code(diags, "overtopped")[0]
    assert d.severity == "warning"
    assert d.source == "impacts"
    assert d.element_index == 0
    assert d.location == pytest.approx((268.0, 236.0))
    assert d.value == pytest.approx(0.05, abs=1e-6)
    assert d.message.startswith("Overtopped by 0.05 m")
    assert "ch " in d.message  # no buildings behind: chainage place
    assert len(d.message) <= 140

    _, diags = run(0.30, 20)
    d = _by_code(diags, "overtopped")[0]
    assert d.severity == "critical"
    assert d.location == pytest.approx((268.0, 156.0))
    assert d.value == pytest.approx(0.30, abs=1e-6)
    assert d.message.startswith("Overtopped by 0.30 m")
    assert len(d.message) <= 140


def test_element_with_no_cells_is_never_overtopped() -> None:
    site = load("tiny")
    h = _wet_buildings(site, [0, 1, 2], depth=1.0)
    base = baseline_state(site, _out(site, h))
    compiled = _compiled(site, [("wall", LEFT_WALL, np.array([], dtype=np.int64), 1.5)])
    _, diags = evaluate(
        site, _brief(max_new_flooded_properties=5), compiled, _out(site, h), base
    )
    assert _by_code(diags, "overtopped") == []
    # Not overtopped, and properties behind still flood -> outflanked.
    d = _by_code(diags, "outflanked")[0]
    assert d.value == 3.0


# ---------- outflanked (§3.2) ----------


def test_outflanked_east_bank_names_north_end() -> None:
    site = load("tiny")
    h = _wet_buildings(site, [0, 1, 2, 3, 4, 5], depth=1.0)
    base = baseline_state(site, _out(site, h))
    compiled = _compiled(site, [("wall", LEFT_WALL, _col_cells(site, 33), 1.5)])
    _, diags = evaluate(
        site, _brief(max_new_flooded_properties=5), compiled, _out(site, h), base
    )
    d = _by_code(diags, "outflanked")[0]
    assert d.severity == "critical"
    assert d.source == "impacts"
    assert d.element_index == 0
    assert d.value == 6.0
    assert d.location == pytest.approx((264.0, 320.0))
    assert "north end" in d.message
    assert "6 properties" in d.message
    assert len(d.message) <= 140


def test_outflanked_right_bank_uses_west_zone_and_names_south_end() -> None:
    site = load("tiny")
    h = _wet_buildings(site, [6, 7, 8, 9, 10, 11], depth=1.0)
    base = baseline_state(site, _out(site, h))
    compiled = _compiled(site, [("wall", RIGHT_WALL, _col_cells(site, 26), 1.5)])
    _, diags = evaluate(
        site, _brief(max_new_flooded_properties=5), compiled, _out(site, h), base
    )
    d = _by_code(diags, "outflanked")[0]
    assert d.value == 6.0
    assert d.location == pytest.approx((216.0, 0.0))
    assert "south end" in d.message
    assert len(d.message) <= 140

    # East-bank buildings are outside the right-bank zone.
    h_east = _wet_buildings(site, [0, 1, 2], depth=1.0)
    base_east = baseline_state(site, _out(site, h_east))
    _, diags = evaluate(
        site,
        _brief(max_new_flooded_properties=5),
        compiled,
        _out(site, h_east),
        base_east,
    )
    assert _by_code(diags, "outflanked") == []


def test_outflanked_counts_units_of_properties_flooded_in_both_runs_in_zone() -> None:
    site = load("tiny")
    blds = [dict(b) for b in site.buildings]
    blds[0]["units"] = 3
    site_mod = dataclasses.replace(site, buildings=blds)
    base_h = _wet_buildings(site_mod, [0, 1, 2, 6], depth=1.0)
    cur_h = _wet_buildings(site_mod, [0, 1, 4, 6], depth=1.0)
    base = baseline_state(site_mod, _out(site_mod, base_h))
    compiled = _compiled(site_mod, [("wall", LEFT_WALL, _col_cells(site_mod, 33), 1.5)])
    _, diags = evaluate(
        site_mod,
        _brief(max_new_flooded_properties=5),
        compiled,
        _out(site_mod, cur_h),
        base,
    )
    # Flooded in both runs and in the east zone: building 0 (3 units) + 1 (1 unit).
    # Building 2 is protected, 4 is newly flooded, 6 is in the west outside the zone.
    d = _by_code(diags, "outflanked")[0]
    assert d.value == 4.0
    assert d.severity == "critical"


def test_outflanked_severity_thresholds() -> None:
    site = load("tiny")
    for indices, expected in [
        ([0], "warning"),
        ([0, 1], "warning"),
        ([0, 1, 2], "critical"),
    ]:
        h = _wet_buildings(site, indices, depth=1.0)
        base = baseline_state(site, _out(site, h))
        compiled = _compiled(site, [("wall", LEFT_WALL, _col_cells(site, 33), 1.5)])
        _, diags = evaluate(
            site, _brief(max_new_flooded_properties=5), compiled, _out(site, h), base
        )
        d = _by_code(diags, "outflanked")[0]
        assert d.severity == expected
        assert d.value == float(len(indices))


def test_outflanked_end_uses_building_footprint_centroid_bewdley() -> None:
    # Review case: wall from (378704, 275586.3) to (378704, 275546.3). Building
    # 187's footprint centroid is (378721.56, 275566.68), 26.33 m from the start
    # (north) end and 26.90 m from the end (south); its building-cell centre mean
    # is nearer the south end. IMPACTS §3.2 names the end nearest the buildings'
    # centroid, so this must report the north (start) end.
    site = load("bewdley")
    h = _wet_buildings(site, [187], depth=1.0)
    base = baseline_state(site, _out(site, h))
    line = LineString([(378704.0, 275586.3), (378704.0, 275546.3)])
    compiled = _compiled(site, [("wall", line, np.array([], dtype=np.int64), 1.5)])
    _, diags = evaluate(
        site,
        _brief(
            site_id="bewdley",
            event_id="nov2000",
            max_new_flooded_properties=5,
        ),
        compiled,
        _out(site, h),
        base,
    )
    d = _by_code(diags, "outflanked")[0]
    assert d.value == 1.0
    assert d.severity == "warning"
    assert d.location == pytest.approx((378704.0, 275586.3))
    assert "north end" in d.message
    assert len(d.message) <= 140


def test_outflanked_absent_when_element_overtopped() -> None:
    site = load("tiny")
    h = _wet_buildings(site, [0, 1, 2], depth=1.0)
    h[10, 33] = 0.05  # water over the crest
    base = baseline_state(site, _out(site, h))
    compiled = _compiled(site, [("wall", LEFT_WALL, _col_cells(site, 33), 1.5)])
    _, diags = evaluate(
        site, _brief(max_new_flooded_properties=5), compiled, _out(site, h), base
    )
    assert _by_code(diags, "overtopped")
    assert _by_code(diags, "outflanked") == []


def _compile_wall(
    site: SitePack, bank: str, setback: int, frm: float, to: float, crest: float
) -> CompiledScheme:
    scheme = Scheme(
        scheme_id="s-tie",
        label="tie-in test",
        bank_elements=[
            BankElement(
                kind="wall",
                bank=bank,
                setback_m=setback,
                from_ch_m=frm,
                to_ch_m=to,
                crest_m_aod=crest,
            )
        ],
        origin=SchemeOrigin(kind="user"),
    )
    return compile_scheme(site, scheme)


def test_end_names_ignore_a_long_tie_in_at_the_other_end_tiny() -> None:
    # Left bank, ch 0-24: the start sits on the north grid edge (no tie-in), the
    # end ties in 88 m east. The whole-line centroid lies south-east of the
    # start, which named it "west"; the end segment runs north.
    site = load("tiny")
    compiled = _compile_wall(site, "left", 0, 0.0, 24.0, 19.0)
    assert compiled.feasible
    assert [d.code for d in compiled.diagnostics] == ["open_end"]
    line = compiled.element_lines[0]
    np.testing.assert_allclose(
        np.asarray(line.coords), [[264.0, 320.0], [264.0, 296.0], [352.0, 296.0]]
    )
    assert _compass_end(line, "start", 8.0) == "north"
    assert _compass_end(line, "end", 8.0) == "east"  # the tied end, along its tie-in


def test_end_names_with_tie_in_bewdley_review_case() -> None:
    # Review case on PR 25: left bank, setback 16, ch 0-40, crest 24. The open
    # start is the north (upstream) end; the end ties in east.
    site = load("bewdley")
    compiled = _compile_wall(site, "left", 16, 0.0, 40.0, 24.0)
    assert compiled.feasible
    open_ends = [d for d in compiled.diagnostics if d.code == "open_end"]
    assert len(open_ends) == 1 and open_ends[0].message.startswith("Start end")
    line = compiled.element_lines[0]
    assert len(line.coords) == 3  # start, main-line end, tie-in end
    assert _compass_end(line, "start", 8.0) == "north"
    assert _compass_end(line, "end", 8.0) == "east"


def test_end_name_ignores_repeated_vertices_and_sub_metre_stubs() -> None:
    line = LineString([(0.0, 0.0), (0.0, 100.0), (0.0, 100.0)])
    assert _compass_end(line, "end", 8.0) == "north"
    assert _compass_end(line, "start", 8.0) == "south"
    # A 0.1 m stub pointing north at the start must not name it "south".
    stub = LineString([(0.0, 0.0), (0.0, 0.1), (50.0, -40.0)])
    assert _compass_end(stub, "start", 8.0) == "west"


def test_end_name_bewdley_offset_stub_case() -> None:
    # Left bank, setback 64, ch 1400-1440, crest 22.5: the offset line starts
    # with a 0.1 m stub (repeated bank vertex). The open start is the upstream
    # (north-west) end; the end ties in north-east.
    site = load("bewdley")
    compiled = _compile_wall(site, "left", 64, 1400.0, 1440.0, 22.5)
    assert compiled.feasible
    line = compiled.element_lines[0]
    first, second = line.coords[0], line.coords[1]
    assert math.hypot(second[0] - first[0], second[1] - first[1]) < 1.0
    assert _compass_end(line, "start", 8.0) == "west"


def test_protected_zone_tie_picks_land_side_for_right_bank_bewdley() -> None:
    # Review case on PR 25: right bank, setback 0, ch 0-40, crest 22. Both ends
    # tie in west; both buffer centroids sample the same channel distance. The
    # zone must be the land (west) side, not the buffer across the river.
    site = load("bewdley")
    edt = distance_transform_edt(~site.channel)
    compiled = _compile_wall(site, "right", 0, 0.0, 40.0, 22.0)
    assert compiled.feasible
    line = compiled.element_lines[0]
    zone = _protected_zone(site, line, edt)
    river_side = line.buffer(150.0, single_sided=True)
    land_side = line.buffer(-150.0, single_sided=True)
    assert zone.equals(land_side)
    assert not zone.equals(river_side)
    assert zone.centroid.x < site.banks["right"].coords[0][0]


def test_polyline_protected_zone_uses_side_farther_from_channel() -> None:
    site = load("tiny")
    southward = LineString([(300.0, 320.0), (300.0, 0.0)])
    northward = LineString([(300.0, 0.0), (300.0, 320.0)])
    cells = _col_cells(site, 37)
    h_east = _wet_buildings(site, [0, 1, 2], depth=1.0)
    base_east = baseline_state(site, _out(site, h_east))
    for line in (southward, northward):
        compiled = _compiled(site, [("wall", line, cells, 1.5)])
        _, diags = evaluate(
            site,
            _brief(max_new_flooded_properties=5),
            compiled,
            _out(site, h_east),
            base_east,
        )
        d = _by_code(diags, "outflanked")[0]
        assert d.value == 3.0
        assert "north end" in d.message
        assert d.location == pytest.approx((300.0, 320.0))

    # Buildings on the channel side (west of the channel) are not in the zone.
    h_west = _wet_buildings(site, [6, 7, 8], depth=1.0)
    base_west = baseline_state(site, _out(site, h_west))
    for line in (southward, northward):
        compiled = _compiled(site, [("wall", line, cells, 1.5)])
        _, diags = evaluate(
            site,
            _brief(max_new_flooded_properties=5),
            compiled,
            _out(site, h_west),
            base_west,
        )
        assert _by_code(diags, "outflanked") == []


def test_full_length_high_wall_on_east_bank_protects_east_area() -> None:
    site = load("tiny")
    base_h = _wet_buildings(site, list(range(12)), depth=1.0)
    cur_h = _wet_buildings(site, [6, 7, 8, 9, 10, 11], depth=1.0)
    base = baseline_state(site, _out(site, base_h))
    compiled = _compiled(site, [("wall", LEFT_WALL, _col_cells(site, 33), 2.0)])
    metrics, diags = evaluate(
        site, _brief(max_new_flooded_properties=5), compiled, _out(site, cur_h), base
    )
    assert metrics.properties_protected >= 4
    codes = {d.code for d in diags}
    assert "outflanked" not in codes
    assert "overtopped" not in codes


def test_short_wall_with_open_end_real_run_reports_overtopped() -> None:
    # IMPACTS §7: the open-ended wall (left bank, ch 0-24, setback 0, crest 19 m)
    # on a real tiny simulation. It is overtopped, so no outflanked diagnostic is
    # produced and the message names the chainage (§3.2), not the end.
    site = load("tiny")
    compiled = _compile_wall(site, "left", 0, 0.0, 24.0, 19.0)
    assert compiled.feasible
    event = site.events["synth"]
    base = baseline_state(site, simulate(site, event, "screen"))
    out = simulate(site, event, "screen", dem=compiled.dem)
    _, diags = evaluate(site, _brief(max_new_flooded_properties=5), compiled, out, base)
    assert _by_code(diags, "outflanked") == []
    d = _by_code(diags, "overtopped")[0]
    assert d.severity == "critical"
    assert d.value >= 0.30  # critical threshold; the depth itself is a simulator output
    assert re.fullmatch(r"Overtopped by \d\.\d\d m at ch \d+ m", d.message)
    assert len(d.message) <= 140


def test_short_wall_with_open_end_names_south_end_when_not_overtopped() -> None:
    # Synthetic depths (not a real run): equal in both runs and below the crest,
    # so the wall is not overtopped and the flooded east properties behind it
    # trigger outflanked naming the nearest end (south).
    site = load("tiny")
    line = substring(site.banks["left"], 80.0, 140.0)
    assert line.coords[0] == pytest.approx((264.0, 240.0))
    assert line.coords[-1] == pytest.approx((264.0, 180.0))
    cells = _col_cells(site, 33, rows=range(8, 19))
    h = _wet_buildings(site, [0, 1, 2, 3, 4, 5], depth=1.0)
    base = baseline_state(site, _out(site, h))
    compiled = _compiled(site, [("wall", line, cells, 1.5)])
    _, diags = evaluate(
        site, _brief(max_new_flooded_properties=5), compiled, _out(site, h), base
    )
    d = _by_code(diags, "outflanked")[0]
    assert "south end" in d.message
    assert len(d.message) <= 140


# ---------- transfers_flooding, deeper_elsewhere, downstream_rise ----------


def test_transfers_flooding_message_severity_location_value() -> None:
    site = load("tiny")
    base = baseline_state(site, _out(site, np.zeros(site.dem.shape)))
    h = _wet_buildings(site, [0, 1], depth=1.0)
    compiled = _compiled(site)
    # Allowed 1 -> 2 newly flooded is critical.
    _, diags = evaluate(
        site, _brief(max_new_flooded_properties=1), compiled, _out(site, h), base
    )
    d = _by_code(diags, "transfers_flooding")[0]
    assert d.severity == "critical"
    assert d.source == "impacts"
    assert d.value == 2.0
    assert d.location == pytest.approx((336.0, 220.0))
    assert d.message == "+2 properties newly flooded in East"
    assert len(d.message) <= 140

    # Allowed 2 -> warning (strictly greater is critical).
    _, diags = evaluate(
        site, _brief(max_new_flooded_properties=2), compiled, _out(site, h), base
    )
    assert _by_code(diags, "transfers_flooding")[0].severity == "warning"

    # No single area holds most newly flooded buildings -> chainage place.
    h_mixed = _wet_buildings(site, [0, 6], depth=1.0)
    _, diags = evaluate(
        site,
        _brief(max_new_flooded_properties=5),
        compiled,
        _out(site, h_mixed),
        base,
    )
    d = _by_code(diags, "transfers_flooding")[0]
    assert "in East" not in d.message and "in West" not in d.message
    assert "ch " in d.message
    assert len(d.message) <= 140


def test_deeper_elsewhere_threshold_location_and_value() -> None:
    site = load("tiny")
    grid = site.manifest.grid
    idx = np.flatnonzero((~site.channel).ravel())[:79]
    compiled = _compiled(site)

    def run(n: int):
        base_h = np.zeros(site.dem.shape, dtype=np.float32)
        cur_h = np.zeros(site.dem.shape, dtype=np.float32)
        base_h.ravel()[idx[:n]] = 0.2
        cur_h.ravel()[idx[:n]] = 0.3
        base = baseline_state(site, _out(site, base_h))
        return evaluate(site, _brief(), compiled, _out(site, cur_h), base)

    m78, diags78 = run(78)
    assert m78.deeper_area_m2 == 78 * 64.0
    assert _by_code(diags78, "deeper_elsewhere") == []

    m79, diags79 = run(79)
    assert m79.deeper_area_m2 == 79 * 64.0
    d = _by_code(diags79, "deeper_elsewhere")[0]
    assert d.severity == "warning"
    assert d.source == "impacts"
    assert d.value == 79 * 64.0
    rows, cols = np.divmod(idx, grid.cols)
    exp_x = float(np.mean(grid.x0 + (cols + 0.5) * grid.dx))
    exp_y = float(np.mean(grid.y_top - (rows + 0.5) * grid.dx))
    assert d.location == pytest.approx((exp_x, exp_y))
    assert len(d.message) <= 140


def test_downstream_rise_severity_location_and_value() -> None:
    site = load("tiny")
    rating = site.manifest.rating
    assert rating is not None
    base = baseline_state(site, _out(site, np.zeros(site.dem.shape), q_peak=4.0))
    compiled = _compiled(site)

    def q_for(rise: float) -> float:
        return ((rise / rating.a) + 4.0**0.5) ** 2

    for rise, expected in [
        (0.024, None),
        (0.026, "warning"),
        (0.049, "warning"),
        (0.051, "critical"),
    ]:
        metrics, diags = evaluate(
            site,
            _brief(),
            compiled,
            _out(site, np.zeros(site.dem.shape), q_peak=q_for(rise)),
            base,
        )
        found = _by_code(diags, "downstream_rise")
        if expected is None:
            assert found == []
            continue
        d = found[0]
        assert d.severity == expected
        assert d.source == "impacts"
        assert d.location == pytest.approx((240.0, 4.0))
        assert d.value == pytest.approx(metrics.downstream_stage_change_m)
        assert d.message == (
            f"Raises the downstream level by "
            f"{metrics.downstream_stage_change_m:.2f} m (limit 0.05 m)"
        )
        assert len(d.message) <= 140


# ---------- over_budget, no_benefit, priority_unprotected ----------


def test_over_budget_and_no_benefit() -> None:
    site = load("tiny")
    base = baseline_state(site, _out(site, np.zeros(site.dem.shape)))
    line = LineString([(324.0, 220.0), (424.0, 220.0)])
    compiled = _compiled(site, [("wall", line, np.array([], dtype=np.int64), 1.5)])
    h = np.zeros(site.dem.shape, dtype=np.float32)
    metrics, diags = evaluate(
        site, _brief(budget_gbp=100_000.0), compiled, _out(site, h), base
    )
    assert metrics.cost_gbp == 2_700_000.0
    ob = _by_code(diags, "over_budget")[0]
    assert ob.severity == "critical"
    assert ob.source == "impacts"
    assert ob.location is None
    assert ob.value == 2_700_000.0
    assert len(ob.message) <= 140

    nb = _by_code(diags, "no_benefit")[0]
    assert nb.severity == "warning"
    assert nb.source == "impacts"
    assert nb.location is None
    assert nb.value is None

    # With a protected property, no_benefit disappears; within budget is quiet.
    base_h = _wet_buildings(site, [0], depth=1.0)
    base2 = baseline_state(site, _out(site, base_h))
    m2, diags2 = evaluate(
        site, _brief(budget_gbp=15_000_000.0), compiled, _out(site, h), base2
    )
    assert m2.properties_protected == 1
    assert _by_code(diags2, "no_benefit") == []
    assert _by_code(diags2, "over_budget") == []


def test_priority_unprotected_one_per_area() -> None:
    site = load("tiny")
    base_h = _wet_buildings(site, [0, 1, 2, 6, 7, 8], depth=1.0)
    cur_h = _wet_buildings(site, [2, 6, 8], depth=1.0)
    base = baseline_state(site, _out(site, base_h))
    compiled = _compiled(site)
    brief = _brief(priority_areas=["east", "west"], max_new_flooded_properties=5)
    _, diags = evaluate(site, brief, compiled, _out(site, cur_h), base)
    pp = _by_code(diags, "priority_unprotected")
    assert len(pp) == 1
    d = pp[0]
    assert d.severity == "warning"
    assert d.source == "impacts"
    assert d.location == pytest.approx((140.0, 112.0))
    assert d.value == pytest.approx(1.0 / 3.0)
    assert "West" in d.message
    assert len(d.message) <= 140

    # Exactly 50% protected is not below the threshold.
    base_h2 = _wet_buildings(site, [0, 1], depth=1.0)
    cur_h2 = _wet_buildings(site, [1], depth=1.0)
    base2 = baseline_state(site, _out(site, base_h2))
    _, diags2 = evaluate(
        site,
        _brief(priority_areas=["east"]),
        compiled,
        _out(site, cur_h2),
        base2,
    )
    assert _by_code(diags2, "priority_unprotected") == []

    # An area with no baseline flooded properties is skipped.
    _, diags3 = evaluate(
        site,
        _brief(priority_areas=["west"]),
        compiled,
        _out(site, cur_h2),
        base2,
    )
    assert _by_code(diags3, "priority_unprotected") == []


def test_priority_unprotected_location_is_area_centroid_bewdley() -> None:
    # IMPACTS §3.2: the marker is the area centroid, not the mean building
    # position. Beales Corner's polygon centroid is (378834.33, 275426.58); the
    # mean building-cell centre of its counted buildings is (378847.93, 275432.68).
    site = load("bewdley")
    in_area = [
        i for i, b in enumerate(site.buildings) if b.get("area_id") == "beales_corner"
    ]
    h = _wet_buildings(site, in_area, depth=1.0)
    base = baseline_state(site, _out(site, h))
    compiled = _compiled(site)
    _, diags = evaluate(
        site,
        _brief(
            site_id="bewdley",
            event_id="nov2000",
            priority_areas=["beales_corner"],
            max_new_flooded_properties=5,
        ),
        compiled,
        _out(site, h),
        base,
    )
    d = _by_code(diags, "priority_unprotected")[0]
    assert d.location == pytest.approx((378834.33, 275426.58), abs=0.02)
    assert d.value == pytest.approx(0.0)
    assert "Beales Corner" in d.message


def test_all_diagnostics_are_impacts_messages_at_most_140_chars() -> None:
    site = load("tiny")
    base_h = _wet_buildings(site, [0, 1, 2, 6], depth=1.0)
    cur_h = _wet_buildings(site, [0, 1, 2, 7], depth=1.0)
    # Add deeper cells on land away from the wall so deeper_elsewhere fires too.
    grid = site.manifest.grid
    idx = np.array(
        [r * grid.cols + c for r in range(35, 38) for c in range(27)],
        dtype=np.int64,
    )
    assert not site.channel.ravel()[idx].any()
    base_h.ravel()[idx] = 0.2
    cur_h.ravel()[idx] = 0.3
    base = baseline_state(site, _out(site, base_h, q_peak=4.0))
    compiled = _compiled(site, [("wall", LEFT_WALL, _col_cells(site, 33), 1.5)])
    brief = _brief(
        budget_gbp=100_000.0,
        priority_areas=["east"],
        max_new_flooded_properties=0,
        max_downstream_rise_m=0.05,
    )
    rating = site.manifest.rating
    assert rating is not None
    q_peak = ((0.051 / rating.a) + 4.0**0.5) ** 2
    _, diags = evaluate(site, brief, compiled, _out(site, cur_h, q_peak=q_peak), base)
    codes = {d.code for d in diags}
    assert {
        "outflanked",
        "transfers_flooding",
        "deeper_elsewhere",
        "downstream_rise",
        "over_budget",
        "priority_unprotected",
    } <= codes
    assert "no_benefit" not in codes
    for d in diags:
        assert d.source == "impacts"
        assert len(d.message) <= 140
