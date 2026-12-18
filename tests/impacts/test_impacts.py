"""Tests for impacts: flooded properties, damage, cost, score and ranking (IMPACTS §1–5, §7)."""

from __future__ import annotations

import dataclasses
import math
from dataclasses import dataclass

import numpy as np
from shapely.geometry import LineString

from breakline.contracts import (
    Brief,
    Diagnostic,
    ElementKind,
    ElementStats,
    RunMetrics,
    RunRecord,
    Scheme,
    SchemeOrigin,
)
from breakline.impacts import (
    baseline_state,
    cost_scheme,
    evaluate,
    rank_key,
)
from breakline.impacts.economics import damage_fraction, embankment_rate
from breakline.impacts.score import score_value
from breakline.schemes.compiler import CompiledScheme, TemplatePart
from breakline.sites.sitepack import SitePack, load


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
    elements: list[tuple[str, float, float, LineString]] | None = None,
    footprint: np.ndarray | None = None,
    diagnostics: list[Diagnostic] | None = None,
) -> CompiledScheme:
    """Build a CompiledScheme by hand. elements = [(kind, length_m, mean_height_m, line)]."""
    rows, cols = site.dem.shape
    elements = elements or []
    stats = [
        ElementStats(
            index=i,
            kind=kind,
            length_m=length_m,
            mean_height_m=mean_h,
            max_height_m=mean_h,
            footprint_cells=0,
            line=[(float(x), float(y)) for x, y in line.coords],
        )
        for i, (kind, length_m, mean_h, line) in enumerate(elements)
    ]
    return CompiledScheme(
        scheme_id="s-test",
        dem=site.dem.copy(),
        footprint=np.zeros((rows, cols), dtype=bool)
        if footprint is None
        else footprint,
        element_cells=[],
        element_lines=[line for _, _, _, line in elements],
        stats=stats,
        diagnostics=diagnostics or [],
    )


def _brief(**kw) -> Brief:
    base = dict(
        site_id="tiny",
        event_id="tiny-event",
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


# ---------- damage curve (§3.1) ----------


def test_damage_curve_spec_points() -> None:
    assert damage_fraction(0.25) == 0.125
    assert damage_fraction(7.0) == 1.0


def test_damage_curve_table_and_edges() -> None:
    table = [
        (0.0, 0.0),
        (0.5, 0.25),
        (1.0, 0.40),
        (1.5, 0.50),
        (2.0, 0.60),
        (3.0, 0.75),
        (4.0, 0.85),
        (5.0, 0.95),
        (6.0, 1.00),
    ]
    for depth, frac in table:
        assert math.isclose(float(damage_fraction(depth)), frac, abs_tol=1e-12)
    assert float(damage_fraction(-0.5)) == 0.0
    assert math.isclose(float(damage_fraction(0.75)), 0.325, abs_tol=1e-12)


# ---------- cost model (§4) ----------


def test_cost_100m_wall_no_buildings_nearby() -> None:
    site = load("tiny")
    line = LineString([(20.0, 300.0), (120.0, 300.0)])
    compiled = _compiled(site, [("wall", 100.0, 1.5, line)])
    assert cost_scheme(site, compiled) == 450_000.0


def test_cost_100m_wall_with_buildings() -> None:
    site = load("tiny")
    # Passes through the east building cells (rows 12–15, cols 40–46 → x≈324–376, y≈196–220).
    line = LineString([(324.0, 220.0), (424.0, 220.0)])
    compiled = _compiled(site, [("wall", 100.0, 1.5, line)])
    assert cost_scheme(site, compiled) == 2_700_000.0


def test_cost_urban_factor_uses_building_footprints_not_cell_centres() -> None:
    site = load("tiny")
    # East building footprints reach y = 225; their cell centres reach y = 228.
    # The wall at y = 277 is 52 m from the nearest footprint (49 m from its cell
    # centre), so IMPACTS §4's "building within 50 m" does not apply.
    line = LineString([(324.0, 277.0), (424.0, 277.0)])
    compiled = _compiled(site, [("wall", 100.0, 1.5, line)])
    assert cost_scheme(site, compiled) == 450_000.0

    # 49.5 m from the nearest footprint: the factor applies.
    near = LineString([(324.0, 274.5), (424.0, 274.5)])
    compiled_near = _compiled(site, [("wall", 100.0, 1.5, near)])
    assert cost_scheme(site, compiled_near) == 2_700_000.0


def test_cost_wall_height_bands_and_rounding() -> None:
    site = load("tiny")
    far = LineString([(20.0, 300.0), (120.0, 300.0)])
    for h, rate in [
        (0.5, 2200.0),
        (1.19, 2200.0),
        (1.2, 4500.0),
        (2.09, 4500.0),
        (2.1, 5540.0),
    ]:
        compiled = _compiled(site, [("wall", 100.0, h, far)])
        expected = round(100.0 * rate / 10_000.0) * 10_000.0
        assert cost_scheme(site, compiled) == expected


def test_cost_demountable_rate() -> None:
    site = load("tiny")
    far = LineString([(20.0, 300.0), (120.0, 300.0)])
    compiled = _compiled(site, [("demountable", 100.0, 1.0, far)])
    assert cost_scheme(site, compiled) == 420_000.0


def test_embankment_volume_rate_bands() -> None:
    assert embankment_rate(499.0) == 291.0
    assert embankment_rate(500.0) == 146.0
    assert embankment_rate(5000.0) == 99.0
    assert embankment_rate(15000.0) == 99.0
    assert embankment_rate(15001.0) == 51.0


def test_cost_embankment_uses_scheme_total_volume() -> None:
    site = load("tiny")
    far = LineString([(20.0, 300.0), (120.0, 300.0)])
    # h = 1.0 → area 6 m²/m; 100 m → 600 m³ total → rate 146 £/m³.
    compiled = _compiled(site, [("embankment", 100.0, 1.0, far)])
    expected = round(100.0 * 6.0 * 146.0 / 10_000.0) * 10_000.0
    assert cost_scheme(site, compiled) == expected


def test_cost_embankment_volume_is_summed_across_elements() -> None:
    site = load("tiny")
    far = LineString([(20.0, 300.0), (120.0, 300.0)])
    # Two 60 m embankments at h = 1.0: 360 m³ each, 720 m³ together.
    # Each alone selects 291 £/m³ (104,760 → £100,000); together they select
    # 146 £/m³: 720 × 146 = £105,120 → £110,000. Per-element pricing would give
    # 2 × 104,760 = £209,520 → £210,000.
    one = _compiled(site, [("embankment", 60.0, 1.0, far)])
    assert cost_scheme(site, one) == 100_000.0
    two = _compiled(
        site,
        [
            ("embankment", 60.0, 1.0, far),
            ("embankment", 60.0, 1.0, LineString([(20.0, 260.0), (120.0, 260.0)])),
        ],
    )
    assert cost_scheme(site, two) == 110_000.0


def test_cost_empty_scheme_is_zero() -> None:
    site = load("tiny")
    assert cost_scheme(site, _compiled(site)) == 0.0


def _part(
    asset_id: str,
    kind: ElementKind,
    length_m: float,
    mean_height_m: float,
) -> TemplatePart:
    return TemplatePart(
        asset_id=asset_id,
        kind=kind,
        crest_m_aod=23.0,
        length_m=length_m,
        mean_height_m=mean_height_m,
        max_height_m=mean_height_m,
        footprint_cells=0,
    )


def _template_compiled(
    site: SitePack,
    representative_kind: ElementKind,
    parts: list[TemplatePart],
    line: LineString,
    *,
    other: list[tuple[ElementKind, float, float, LineString]] | None = None,
) -> CompiledScheme:
    """One template element (index 0) with constituents, plus optional non-template elements."""
    rows, cols = site.dem.shape
    stats = [
        ElementStats(
            index=0,
            kind=representative_kind,
            template_id="t1",
            length_m=sum(p.length_m for p in parts),
            mean_height_m=parts[0].mean_height_m,
            max_height_m=max(p.max_height_m for p in parts),
            footprint_cells=0,
            line=[(float(x), float(y)) for x, y in line.coords],
        )
    ]
    lines = [line]
    for kind, length_m, mean_h, element_line in other or []:
        index = len(stats)
        stats.append(
            ElementStats(
                index=index,
                kind=kind,
                length_m=length_m,
                mean_height_m=mean_h,
                max_height_m=mean_h,
                footprint_cells=0,
                line=[(float(x), float(y)) for x, y in element_line.coords],
            )
        )
        lines.append(element_line)
    return CompiledScheme(
        scheme_id="s-template",
        dem=site.dem.copy(),
        footprint=np.zeros((rows, cols), dtype=bool),
        element_cells=[],
        element_lines=lines,
        stats=stats,
        diagnostics=[],
        template_parts={0: list(parts)},
    )


def test_template_costed_from_constituents_not_representative_kind() -> None:
    site = load("tiny")
    far = LineString([(20.0, 300.0), (120.0, 300.0)])
    # 60 m wall at h 1.5 (4,500/m) + 180 m demountable (4,200/m) = £1,026,000.
    # The representative kind (demountable) would price all 240 m at 4,200/m.
    compiled = _template_compiled(
        site,
        "demountable",
        [_part("a1", "wall", 60.0, 1.5), _part("a2", "demountable", 180.0, 1.0)],
        far,
    )
    assert cost_scheme(site, compiled) == 1_030_000.0


def test_template_constituent_uses_own_kind_and_height_band() -> None:
    site = load("tiny")
    far = LineString([(20.0, 300.0), (120.0, 300.0)])
    # Wall bands by the constituent's own mean height: 1.19 -> 2,200/m; 1.2 -> 4,500/m.
    low = _template_compiled(site, "wall", [_part("a1", "wall", 100.0, 1.19)], far)
    mid = _template_compiled(site, "wall", [_part("a1", "wall", 100.0, 1.2)], far)
    assert cost_scheme(site, low) == 220_000.0
    assert cost_scheme(site, mid) == 450_000.0
    # Demountable rate does not depend on height.
    dem = _template_compiled(
        site, "demountable", [_part("a1", "demountable", 100.0, 2.0)], far
    )
    assert cost_scheme(site, dem) == 420_000.0


def test_template_urban_factor_applies_to_whole_template() -> None:
    site = load("tiny")
    # Passes through the east building cells (rows 12–15, cols 40–46 → x≈324–376, y≈196–220).
    near = LineString([(324.0, 220.0), (424.0, 220.0)])
    # Base: 60 m wall h 1.5 (270,000) + 40 m demountable (168,000) = 438,000; × 6.
    compiled = _template_compiled(
        site,
        "wall",
        [_part("a1", "wall", 60.0, 1.5), _part("a2", "demountable", 40.0, 1.0)],
        near,
    )
    assert cost_scheme(site, compiled) == 2_630_000.0


def test_template_embankment_volume_counts_toward_scheme_total() -> None:
    site = load("tiny")
    far = LineString([(20.0, 300.0), (120.0, 300.0)])
    # Bank embankment 10 m at h 1.0 = 60 m³; template constituent 80 m at h 1.0 = 480 m³.
    # Total 540 m³ selects the 146 £/m³ band: 540 × 146 = £78,840 → £80,000.
    compiled = _template_compiled(
        site,
        "embankment",
        [_part("a1", "embankment", 80.0, 1.0)],
        far,
        other=[("embankment", 10.0, 1.0, far)],
    )
    assert cost_scheme(site, compiled) == 80_000.0


# ---------- score and feasibility (§5) ----------


def test_score_worked_example() -> None:
    s = score_value(
        properties_protected=60,
        priority_protected=20,
        properties_newly_flooded=2,
        newly_wet_area_m2=3000.0,
        downstream_stage_change_m=0.01,
        cost_gbp=9_600_000.0,
        budget_gbp=15_000_000.0,
    )
    assert abs(s - 72.26) <= 0.01


def test_score_downstream_term_ignores_negative_change() -> None:
    s = score_value(
        properties_protected=10,
        priority_protected=0,
        properties_newly_flooded=0,
        newly_wet_area_m2=0.0,
        downstream_stage_change_m=-0.2,
        cost_gbp=0.0,
        budget_gbp=1_000_000.0,
    )
    assert s == 10.0


def test_feasibility_rules() -> None:
    site = load("tiny")
    h = _wet_buildings(site, [0])
    out = _out(site, h)
    base = baseline_state(site, _out(site, np.zeros(site.dem.shape)))

    # The worked example: 2 newly flooded is feasible only if the brief allows 2.
    h2 = _wet_buildings(site, [0, 1])
    out2 = _out(site, h2)
    compiled = _compiled(
        site, [("wall", 100.0, 1.0, LineString([(20.0, 300.0), (120.0, 300.0)]))]
    )

    brief_allow = _brief(budget_gbp=15_000_000.0, max_new_flooded_properties=2)
    m, diags = evaluate(site, brief_allow, compiled, out2, base)
    assert m.properties_newly_flooded == 2
    assert m.feasible
    # Diagnostics are now produced (P2-B1); these are only warnings.
    assert {d.code for d in diags} == {"no_benefit", "transfers_flooding"}
    assert all(d.severity == "warning" for d in diags)

    brief_strict = _brief(budget_gbp=15_000_000.0, max_new_flooded_properties=1)
    m_strict, _ = evaluate(site, brief_strict, compiled, out2, base)
    assert not m_strict.feasible

    # Over budget.
    brief_tight = _brief(budget_gbp=100_000.0, max_new_flooded_properties=2)
    m_tight, _ = evaluate(site, brief_tight, compiled, out2, base)
    assert not m_tight.within_budget
    assert not m_tight.feasible

    # Compiler critical diagnostic makes the run infeasible.
    crit = Diagnostic(
        code="crosses_channel", severity="critical", source="compiler", message="x"
    )
    compiled_crit = _compiled(
        site,
        [("wall", 100.0, 1.0, LineString([(20.0, 300.0), (120.0, 300.0)]))],
        diagnostics=[crit],
    )
    m_crit, _ = evaluate(site, brief_allow, compiled_crit, out2, base)
    assert not m_crit.feasible

    # Downstream rise over the limit makes the run infeasible.
    out_rise = _out(site, h, q_peak=1.0)  # rating rise 0.25 m > 0.05 m limit
    m_rise, _ = evaluate(site, brief_allow, compiled, out_rise, base)
    assert m_rise.downstream_stage_change_m > 0.05
    assert not m_rise.feasible

    # A feasible protected run, sanity check on the single wet building case.
    brief_ok = _brief(budget_gbp=15_000_000.0, max_new_flooded_properties=0)
    m1, _ = evaluate(site, brief_ok, _compiled(site), out, base)
    assert m1.properties_flooded == 1


# ---------- baseline against itself (§7) ----------


def test_baseline_against_itself_gives_zeros() -> None:
    site = load("tiny")
    h = _wet_buildings(site, [0, 1, 6, 7], depth=0.8)
    out = _out(site, h, q_peak=4.0)
    base = baseline_state(site, out)
    compiled = _compiled(site)  # b-nothing: empty scheme
    metrics, diags = evaluate(site, _brief(), compiled, out, base)

    assert metrics.properties_protected == 0
    assert metrics.priority_protected == 0
    assert metrics.properties_newly_flooded == 0
    assert metrics.damage_avoided_gbp == 0.0
    assert metrics.newly_wet_area_m2 == 0.0
    assert metrics.deeper_area_m2 == 0.0
    assert metrics.downstream_stage_change_m == 0.0
    assert metrics.cost_gbp == 0.0
    assert metrics.benefit_cost_ratio is None
    assert metrics.score == 0.0
    assert metrics.csi is None
    assert [d.code for d in diags] == ["no_benefit"]
    assert diags[0].severity == "warning"


# ---------- flooded properties (§2, §3) ----------


def test_affected_not_flooded_when_below_floor() -> None:
    site = load("tiny")
    h = np.zeros(site.dem.shape, dtype=np.float32)
    cells = _building_cells(site, 0)
    h.ravel()[cells] = 0.10  # water at the walls, wse below floor (ground + 0.20)
    base = baseline_state(site, _out(site, h))
    assert base.bld_flooded[0] == np.False_
    assert not base.bld_flooded.any()

    metrics, _ = evaluate(site, _brief(), _compiled(site), _out(site, h), base)
    assert metrics.properties_affected == site.buildings[0]["units"]
    assert metrics.properties_flooded == 0


def test_protected_priority_and_newly_flooded_counts() -> None:
    site = load("tiny")
    units = [b["units"] for b in site.buildings]
    assert all(u >= 1 for u in units)

    # Baseline: buildings 0 (east) and 6 (west) flooded.
    base_h = _wet_buildings(site, [0, 6], depth=1.0)
    base = baseline_state(site, _out(site, base_h))
    assert base.bld_flooded[0] and base.bld_flooded[6]
    assert int(base.bld_flooded.sum()) == 2

    # Current: building 0 still flooded, building 6 protected, building 1 newly flooded.
    cur_h = _wet_buildings(site, [0, 1], depth=1.0)
    out = _out(site, cur_h)
    brief = _brief(priority_areas=["east"], max_new_flooded_properties=5)
    metrics, _ = evaluate(site, brief, _compiled(site), out, base)

    assert metrics.properties_protected == units[6]
    assert metrics.priority_protected == 0  # building 6 is in "west"
    assert metrics.properties_newly_flooded == units[1]
    assert metrics.properties_flooded == units[0] + units[1]

    # If the protected building were in a priority area it counts twice.
    brief_west = _brief(priority_areas=["west"], max_new_flooded_properties=5)
    metrics_west, _ = evaluate(site, brief_west, _compiled(site), out, base)
    assert metrics_west.priority_protected == units[6]


def test_damage_and_damage_avoided() -> None:
    site = load("tiny")
    base = baseline_state(site, _out(site, _wet_buildings(site, [0, 1], depth=2.0)))
    out = _out(site, _wet_buildings(site, [0], depth=2.0))
    metrics, _ = evaluate(site, _brief(), _compiled(site), out, base)
    # Worked from IMPACTS §3.1 and the tiny pack. Building 0: cells with h = 2.0
    # have max DEM z = 18.7808 m, ground = 18.682 m, so depth = 2.0988 m. The
    # curve between 2 m (0.60) and 3 m (0.75) gives 0.61482; footprint 100 m² at
    # £1,000/m² gives £61,482.01. Building 1 has the same footprint and ground.
    # Baseline (0 and 1): £122,964.02; current (0): £61,482.01.
    assert math.isclose(base.damage_gbp, 122_964.02, abs_tol=0.05)
    assert math.isclose(metrics.damage_gbp, 61_482.01, abs_tol=0.05)
    assert math.isclose(metrics.damage_avoided_gbp, 61_482.01, abs_tol=0.05)
    assert metrics.benefit_cost_ratio is None  # cost 0


def test_building_with_zero_units_never_counts() -> None:
    site = load("tiny")
    blds = [dict(b) for b in site.buildings]
    blds[0]["units"] = 0
    site_mod = dataclasses.replace(site, buildings=blds)
    h = _wet_buildings(site_mod, [0], depth=1.0)
    base = baseline_state(site_mod, _out(site_mod, np.zeros(site_mod.dem.shape)))
    metrics, _ = evaluate(
        site_mod, _brief(), _compiled(site_mod), _out(site_mod, h), base
    )
    assert metrics.properties_flooded == 0
    assert metrics.properties_newly_flooded == 0
    assert metrics.damage_gbp == 0.0


# ---------- areas (§3) ----------


def test_newly_wet_and_deeper_area_exclude_channel_and_footprint() -> None:
    site = load("tiny")
    rows, cols = site.dem.shape
    dx2 = site.manifest.grid.dx**2
    base_h = np.zeros((rows, cols), dtype=np.float32)
    cur_h = np.zeros((rows, cols), dtype=np.float32)

    land = ~site.channel
    idx = np.flatnonzero(land.ravel())
    # Pick land cells far from buildings (no building cells overlap matters only for metrics areas).
    a, b, c, d = idx[:4]
    base_h.ravel()[a] = 0.05  # dry baseline, wet here → newly wet
    cur_h.ravel()[a] = 0.10
    base_h.ravel()[b] = 0.2  # wet both, deeper by 0.06 → deeper
    cur_h.ravel()[b] = 0.26
    base_h.ravel()[c] = 0.2  # wet both, deeper by only 0.04 → not deeper
    cur_h.ravel()[c] = 0.24
    base_h.ravel()[d] = 0.2  # wet both, deeper, but inside footprint → excluded
    cur_h.ravel()[d] = 0.5

    footprint = np.zeros((rows, cols), dtype=bool)
    footprint.ravel()[d] = True

    base = baseline_state(site, _out(site, base_h))
    metrics, _ = evaluate(
        site, _brief(), _compiled(site, footprint=footprint), _out(site, cur_h), base
    )
    assert metrics.newly_wet_area_m2 == dx2
    assert metrics.deeper_area_m2 == dx2


# ---------- downstream stage change (§3) ----------


def test_downstream_change_uses_rating_when_present() -> None:
    site = load("tiny")
    rating = site.manifest.rating
    assert rating is not None
    base_out = _out(site, np.zeros(site.dem.shape), q_peak=4.0)
    base = baseline_state(site, base_out)
    assert base.q_peak_m3s == 4.0

    out = _out(site, np.zeros(site.dem.shape), q_peak=9.0)
    metrics, _ = evaluate(site, _brief(), _compiled(site), out, base)
    expected = (rating.z0 + rating.a * 9.0**rating.b) - (
        rating.z0 + rating.a * 4.0**rating.b
    )
    assert math.isclose(metrics.downstream_stage_change_m, expected, abs_tol=1e-9)


def test_negative_q_peak_is_treated_as_zero_flow() -> None:
    site = load("tiny")
    rating = site.manifest.rating
    assert rating is not None
    base = baseline_state(site, _out(site, np.zeros(site.dem.shape), q_peak=4.0))
    # IMPACTS §3: rating(Q) = z0 + a·max(Q, 0)^b, so rating(-16.78) = z0.
    out = _out(site, np.zeros(site.dem.shape), q_peak=-16.78)
    metrics, diags = evaluate(site, _brief(), _compiled(site), out, base)
    expected = rating.z0 - (rating.z0 + rating.a * 4.0**rating.b)
    assert math.isclose(metrics.downstream_stage_change_m, expected, abs_tol=1e-9)
    assert "downstream_rise" not in {d.code for d in diags}


def test_downstream_change_uses_stage_when_no_rating() -> None:
    site = load("tiny")
    no_rating = dataclasses.replace(
        site, manifest=site.manifest.model_copy(update={"rating": None})
    )
    base = baseline_state(
        no_rating, _out(no_rating, np.zeros(no_rating.dem.shape), down=1.20)
    )
    out = _out(no_rating, np.zeros(no_rating.dem.shape), down=1.27)
    metrics, _ = evaluate(no_rating, _brief(), _compiled(no_rating), out, base)
    assert math.isclose(metrics.downstream_stage_change_m, 0.07, abs_tol=1e-9)


# ---------- ranking (§5) ----------


def _record(simulated: bool, metrics: RunMetrics | None) -> RunRecord:
    return RunRecord(
        run_id="r",
        scheme=Scheme(scheme_id="s", label="s", origin=SchemeOrigin(kind="baseline")),
        event_id="tiny-event",
        window="screen",
        simulated=simulated,
        metrics=metrics,
    )


def _metrics(feasible: bool, score: float) -> RunMetrics:
    return RunMetrics(
        properties_affected=0,
        properties_flooded=0,
        properties_protected=0,
        priority_protected=0,
        properties_newly_flooded=0,
        newly_wet_area_m2=0.0,
        deeper_area_m2=0.0,
        downstream_stage_change_m=0.0,
        cost_gbp=0.0,
        damage_gbp=0.0,
        damage_avoided_gbp=0.0,
        benefit_cost_ratio=None,
        within_budget=True,
        feasible=feasible,
        score=score,
        mass_error_pct=0.0,
    )


def test_rank_key_orders_simulated_feasible_score() -> None:
    records = [
        _record(False, _metrics(True, 999.0)),  # not simulated → last
        _record(True, _metrics(False, 50.0)),  # infeasible
        _record(True, _metrics(True, 10.0)),
        _record(True, _metrics(True, 30.0)),
        _record(True, None),  # unstable, no metrics
    ]
    ordered = sorted(records, key=rank_key, reverse=True)
    assert [r.metrics.score if r.metrics else None for r in ordered] == [
        30.0,
        10.0,
        50.0,
        None,
        999.0,
    ]
    assert ordered[0].simulated and ordered[0].metrics.feasible
    assert ordered[1].simulated and ordered[1].metrics.feasible
    assert ordered[2].simulated and not ordered[2].metrics.feasible
    assert ordered[3].simulated and ordered[3].metrics is None
    assert not ordered[4].simulated
