"""Offline integration tests against the real Bewdley template catalogue and pack."""

from __future__ import annotations

import json

import numpy as np
import pytest
import shapely

from breakline.ai.prompts.history import history_block
from breakline.ai.prompts.site_context import site_context
from breakline.ai.proposer import canonical_key, canonical_scheme, dedupe
from breakline.contracts import (
    ArmConfig,
    BankElement,
    Brief,
    RunCompleted,
    RunMetrics,
    RunRecord,
    Scheme,
    SchemeOrigin,
    SessionInfo,
    SessionStarted,
    TemplateElement,
)
from breakline.impacts.economics import (
    COST_ROUNDING_GBP,
    DEMOUNTABLE_RATE,
    URBAN_BUILDING_DISTANCE_M,
    URBAN_FACTOR,
    cost_scheme,
)
from breakline.impacts.metrics import BaselineState
from breakline.schemes.compiler import compile_scheme
from breakline.schemes.templates import template_catalogue
from breakline.session.loop import _bind_result
from breakline.session.store import SessionWriter
from breakline.sites.config_model import load_config
from breakline.sites.sitepack import load
from breakline.validation.verify import verify_session


def _scheme(*, banks=(), templates=(), scheme_id="s") -> Scheme:
    return Scheme(
        scheme_id=scheme_id,
        label=scheme_id,
        bank_elements=list(banks),
        template_elements=list(templates),
        origin=SchemeOrigin(kind="ai"),
    )


def _zero_base(site) -> BaselineState:
    return BaselineState(
        h_max=np.zeros_like(site.dem, dtype=np.float32),
        bld_flooded=np.zeros(len(site.buildings), dtype=bool),
        bld_depth=np.zeros(len(site.buildings), dtype=np.float32),
        damage_gbp=0.0,
        q_peak_m3s=0.0,
        down_stage_max_m=0.0,
    )


def _metrics(score: float = 1.0) -> RunMetrics:
    return RunMetrics(
        properties_affected=0,
        properties_flooded=0,
        properties_protected=10,
        priority_protected=0,
        properties_newly_flooded=0,
        newly_wet_area_m2=0.0,
        deeper_area_m2=0.0,
        downstream_stage_change_m=0.0,
        cost_gbp=1_000_000.0,
        damage_gbp=0.0,
        damage_avoided_gbp=0.0,
        benefit_cost_ratio=None,
        within_budget=True,
        feasible=True,
        score=score,
        mass_error_pct=0.0,
    )


def _wall_rate(mean_height_m: float) -> float:
    if mean_height_m < 1.2:
        return 2200.0
    if mean_height_m < 2.1:
        return 4500.0
    return 5540.0


def test_real_bewdley_catalogue_matches_config_and_compiles() -> None:
    site = load("bewdley")
    config = load_config("bewdley")
    expected: dict[str, set[str]] = {}
    for asset_id, line_id in config.ea_line_ids.items():
        expected.setdefault(line_id, set()).add(asset_id)

    catalogue = template_catalogue(site)
    assert set(catalogue) == set(expected)
    for template_id, line in catalogue.items():
        assert {str(asset["asset_id"]) for asset in line.assets} == expected[
            template_id
        ]
        assert [str(asset["asset_id"]) for asset in line.assets] == sorted(
            expected[template_id]
        )
        assert line.length_m == pytest.approx(
            sum(float(asset["geometry"].length) for asset in line.assets)
        )
        for raise_m in (0.0, 0.2):
            compiled = compile_scheme(
                site,
                _scheme(
                    templates=[
                        TemplateElement(template_id=template_id, crest_raise_m=raise_m)
                    ]
                ),
            )
            assert compiled.feasible
            assert compiled.footprint.any()
            [stat] = compiled.stats
            assert (stat.index, stat.kind, stat.template_id) == (
                0,
                line.kind,
                template_id,
            )
            assert stat.length_m == pytest.approx(line.length_m)
            parts = compiled.template_parts[0]
            assert [part.asset_id for part in parts] == [
                str(asset["asset_id"]) for asset in line.assets
            ]
            assert [part.kind for part in parts] == [
                asset["kind"] for asset in line.assets
            ]
            assert [part.crest_m_aod for part in parts] == [
                pytest.approx(float(asset["crest_m_aod"]) + raise_m)
                for asset in line.assets
            ]

    bank = BankElement(
        kind="wall",
        bank="left",
        setback_m=64,
        from_ch_m=1400.0,
        to_ch_m=1440.0,
        crest_m_aod=22.5,
    )
    mixed = compile_scheme(
        site,
        _scheme(
            banks=[bank],
            templates=[
                TemplateElement(template_id="severnside_north", crest_raise_m=0.0)
            ],
        ),
    )
    assert mixed.feasible
    assert [(stat.index, stat.template_id) for stat in mixed.stats] == [
        (0, None),
        (1, "severnside_north"),
    ]
    assert list(mixed.template_parts) == [1]

    context = site_context(
        site,
        site.events["nov2000"],
        _zero_base(site),
        Brief(
            site_id="bewdley",
            event_id="nov2000",
            budget_gbp=15_000_000,
            priority_areas=["beales_corner", "severnside_north", "severnside_south"],
        ),
    )
    for template_id in expected:
        assert template_id in context
    assert "0.0–0.5 m in 0.1 m increments" in context
    assert "counts as one element" in context
    assert "full construction cost applies" in context


def test_real_bewdley_template_constituent_costing() -> None:
    site = load("bewdley")
    for template_id in ("beales_corner_south", "severnside_north"):
        compiled = compile_scheme(
            site,
            _scheme(
                templates=[TemplateElement(template_id=template_id, crest_raise_m=0.0)]
            ),
        )
        parts = compiled.template_parts[0]
        assert {part.kind for part in parts} <= {"wall", "demountable"}
        line = compiled.element_lines[0]
        urban = bool(site.building_geometries) and (
            float(shapely.distance(line, site.building_geometries).min())
            <= URBAN_BUILDING_DISTANCE_M
        )
        expected = sum(
            part.length_m
            * (
                _wall_rate(part.mean_height_m)
                if part.kind == "wall"
                else DEMOUNTABLE_RATE
            )
            for part in parts
        )
        if urban:
            expected *= URBAN_FACTOR
        expected = float(round(expected / COST_ROUNDING_GBP) * COST_ROUNDING_GBP)
        assert cost_scheme(site, compiled) == pytest.approx(expected)

        representative_cost = sum(part.length_m for part in parts) * (
            _wall_rate(compiled.stats[0].mean_height_m)
            if compiled.stats[0].kind == "wall"
            else DEMOUNTABLE_RATE
        )
        if urban:
            representative_cost *= URBAN_FACTOR
        representative_cost = float(
            round(representative_cost / COST_ROUNDING_GBP) * COST_ROUNDING_GBP
        )
        assert cost_scheme(site, compiled) != pytest.approx(representative_cost)


def test_real_bewdley_template_dedup_and_feedback_history() -> None:
    site = load("bewdley")
    first = _scheme(
        scheme_id="first",
        templates=[
            TemplateElement(template_id="severnside_north", crest_raise_m=-0.0),
            TemplateElement(template_id="severnside_south", crest_raise_m=0.1),
        ],
    )
    reordered = _scheme(
        scheme_id="reordered",
        templates=[
            TemplateElement(template_id="severnside_south", crest_raise_m=0.1),
            TemplateElement(template_id="severnside_north", crest_raise_m=0.0),
        ],
    )
    higher = _scheme(
        scheme_id="higher",
        templates=[
            TemplateElement(template_id="severnside_north", crest_raise_m=0.2),
            TemplateElement(template_id="severnside_south", crest_raise_m=0.1),
        ],
    )
    assert canonical_key(first) == canonical_key(reordered)
    assert canonical_key(higher) != canonical_key(first)
    unique, duplicates = dedupe([first, reordered, higher])
    assert [scheme.scheme_id for scheme in unique] == ["first", "higher"]
    assert [(dup.scheme.scheme_id, dup.original_id) for dup in duplicates] == [
        ("reordered", "first")
    ]

    compiled = compile_scheme(site, first)
    assert compiled.feasible
    assert [stat.template_id for stat in compiled.stats] == [
        "severnside_north",
        "severnside_south",
    ]
    assert cost_scheme(site, compiled) > 0
    record = RunRecord(
        run_id="r01-s0-0",
        scheme=first,
        event_id="nov2000",
        window="screen",
        simulated=True,
        metrics=_metrics(),
        element_stats=compiled.stats,
        diagnostics=compiled.diagnostics,
    )
    text = history_block(top=[record], last_round=[record])
    assert "-0.0" not in text
    assert "zero-based" in text
    assert "bank → polyline → template" in text
    assert "coords" not in text
    lines = [
        json.loads(row)
        for row in text.splitlines()
        if row.startswith('{"id":"r01-s0-0"')
    ]
    assert len(lines) == 2
    top_line, last_line = lines
    for line in lines:
        assert line["templates"] == [
            ["severnside_north", 0.0],
            ["severnside_south", 0.1],
        ]
        assert "banks" not in line
    assert "diagnostics" not in top_line
    assert last_line["diagnostics"]
    assert {diag["element_index"] for diag in last_line["diagnostics"]} <= {0, 1}


def test_real_bewdley_reordered_template_diagnostics_verify(tmp_path) -> None:
    site = load("bewdley")
    owner = _scheme(
        scheme_id="r01-s0-0",
        templates=[
            TemplateElement(template_id="severnside_south", crest_raise_m=0.2),
            TemplateElement(template_id="severnside_north", crest_raise_m=0.0),
        ],
    )
    ordered = canonical_scheme(owner)
    compiled = compile_scheme(site, ordered)
    assert compiled.diagnostics
    record = RunRecord(
        run_id="r01-s0-0",
        scheme=ordered,
        event_id="nov2000",
        window="screen",
        simulated=False,
        metrics=None,
        element_stats=compiled.stats,
        diagnostics=compiled.diagnostics,
    )
    bound = _bind_result(record, owner, "r01-s0-0")
    assert [diag.element_index for diag in bound.diagnostics] == sorted(
        diag.element_index for diag in bound.diagnostics
    )
    assert {(diag.code, diag.element_index) for diag in bound.diagnostics} == {
        ("outside_domain", 0),
        ("crosses_channel", 0),
        ("crosses_channel", 1),
        ("crosses_building", 1),
    }

    info = SessionInfo(
        session_id="bewdley-template-verify",
        created_utc="2026-12-18T00:00:00Z",
        site_id="bewdley",
        brief=Brief(site_id="bewdley", event_id="nov2000", budget_gbp=15_000_000),
        arm=ArmConfig(
            arm_id="fixture",
            provider="none",
            feedback=False,
            escalation=False,
            max_session_usd=0.0,
            rounds=1,
            strategists=1,
            schemes_per_call=1,
            verify_top=0,
        ),
        status="running",
    )
    writer = SessionWriter(tmp_path, info)
    writer.emit(SessionStarted(seq=0, t=0.0, session=info))
    writer.emit(RunCompleted(seq=0, t=0.0, round=1, record=bound))
    writer.set_status("completed")

    report = verify_session(tmp_path / "bewdley-template-verify")
    assert report["ok"] is True, report
    assert report["mismatches"] == 0


def test_bewdley_missing_setback_elevations_render_blank() -> None:
    site = load("bewdley")
    # PR #56 left nulls where the offset point is in the channel or off-grid.
    assert site.profiles.profiles["right"]["96"][1500 // 25] is None
    assert site.profiles.profiles["right"]["96"][1550 // 25] is None
    context = site_context(
        site,
        site.events["nov2000"],
        _zero_base(site),
        Brief(site_id="bewdley", event_id="nov2000", budget_gbp=15_000_000),
    )
    assert "None" not in context
    assert (
        "right: ch | ground@0 | ground@16 | ground@32 | ground@64 | ground@96"
        in context
    )
    assert "1500 | 19.7 | 22.5 | 22.1 |  |  | 19.0" in context
    assert "1550 | 20.8 |  |  |  |  | 20.6" in context
