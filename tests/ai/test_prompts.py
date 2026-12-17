"""Offline tests for the prompt builders (AI §3)."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from breakline.ai.prompts import (
    HISTORY_TOKEN_CAP,
    JSON_ONLY,
    STRATEGISTS,
    TEMPERATURE,
    brief_line,
    build_prompt,
    history_block,
    max_tokens_for,
    seed_for,
    task_line,
)
from breakline.ai.prompts.site_context import site_context
from breakline.ai.prompts.strategists import get_strategist
from breakline.ai.prompts.system import min_length_m, system_prompt
from breakline.contracts import (
    Brief,
    ProposerOutput,
    Diagnostic,
    RunMetrics,
    RunRecord,
    Scheme,
    SchemeOrigin,
)
from breakline.engine.solver import simulate
from breakline.impacts.metrics import BaselineState, baseline_state
from breakline.sites.sitepack import load

FIXTURE_DIR = Path(__file__).resolve().parents[1] / "fixtures" / "prompts"
TINY_BRIEF = Brief.model_validate_json(
    (
        Path(__file__).resolve().parents[2] / "bench" / "briefs" / "dev_tiny.json"
    ).read_bytes()
)


@pytest.fixture(scope="module")
def tiny():
    site = load("tiny")
    event = site.events["synth"]
    base = baseline_state(site, simulate(site, event, "screen"))
    return site, event, base


def _record(
    run_id: str,
    score: float,
    *,
    label: str | None = None,
    feasible: bool = True,
    simulated: bool = True,
    protected: int = 10,
    newly_flooded: int = 0,
    cost_gbp: float = 100_000.0,
    diagnostics: list[Diagnostic] | None = None,
) -> RunRecord:
    metrics = RunMetrics(
        properties_affected=0,
        properties_flooded=0,
        properties_protected=protected,
        priority_protected=0,
        properties_newly_flooded=newly_flooded,
        newly_wet_area_m2=0.0,
        deeper_area_m2=0.0,
        downstream_stage_change_m=0.0,
        cost_gbp=cost_gbp,
        damage_gbp=0.0,
        damage_avoided_gbp=0.0,
        benefit_cost_ratio=None,
        within_budget=True,
        feasible=feasible,
        score=score,
        mass_error_pct=0.0,
    )
    return RunRecord(
        run_id=run_id,
        scheme=Scheme(
            scheme_id=run_id,
            label=label or run_id,
            origin=SchemeOrigin(kind="ai"),
        ),
        event_id="synth",
        window="screen",
        simulated=simulated,
        metrics=metrics,
        diagnostics=diagnostics or [],
    )


def _golden(name: str) -> str:
    return (FIXTURE_DIR / name).read_text(encoding="utf-8").removesuffix("\n")


def test_tiny_golden_prompts_and_shared_prefix(tiny):
    site, event, base = tiny
    prompts = [
        build_prompt(
            site=site,
            event=event,
            base=base,
            brief=TINY_BRIEF,
            round_number=1,
            strategist=index,
            n=4,
        )
        for index in range(4)
    ]
    assert prompts[0].system == _golden("tiny-system.txt")
    assert all(prompt.system == prompts[0].system for prompt in prompts)
    assert all(prompt.prefix == prompts[0].prefix for prompt in prompts)
    assert all(prompt.user.startswith(prompts[0].prefix) for prompt in prompts)
    for prompt, name in zip(
        prompts, ("direct", "setback", "targeted", "explorer"), strict=True
    ):
        assert prompt.user == _golden(f"tiny-{name}.txt")

    assert "minimum length 24 m" in prompts[0].system
    assert JSON_ONLY in prompts[0].system
    assert all(JSON_ONLY in prompt.user for prompt in prompts)
    schema_line = next(
        line for line in prompts[0].system.splitlines() if line.startswith("Schema: ")
    )
    schema = json.loads(schema_line.removeprefix("Schema: "))
    assert schema == ProposerOutput.model_json_schema()
    assert {"ProposedScheme", "ProposedElement"} <= set(schema["$defs"])
    # Exact instructions fixed by AI §3, with the tiny manifest's setback ranges.
    assert (
        "Protect the priority areas with continuous defences on or near the bank "
        "(setback 0–16 m). Use the lowest crest that clears the peak level with "
        "0.3–0.5 m freeboard."
    ) in prompts[0].user
    assert (
        "Keep room for the river: set defences back 32 m, use embankments where "
        "ground allows, and avoid raising levels downstream."
    ) in prompts[1].user
    assert (
        "Minimise cost: short walls or demountables only in front of the densest "
        "flooded building clusters; tie each end into high ground."
    ) in prompts[2].user
    assert (
        "Explore: propose schemes that differ clearly from the current best (other "
        "bank, other setbacks, combinations). Test one hypothesis per scheme and say "
        "which in the rationale."
    ) in prompts[3].user
    assert task_line(4) in prompts[0].user


def test_bewdley_manifest_values_and_brief_line():
    site = load("bewdley")
    assert min_length_m(site) == 24.0
    assert "minimum length 24 m" in system_prompt(site)
    assert "setback 0–16 m" in get_strategist(0).instruction(site)
    assert "back 32–96 m" in get_strategist(1).instruction(site)

    brief = Brief(
        site_id="bewdley",
        event_id="oct1998",
        budget_gbp=15_000_000,
        priority_areas=["beales_corner", "severnside_north", "severnside_south"],
        notes="Keep walls low.",
    )
    assert brief_line(brief, site) == (
        "Budget £15,000,000. Priority areas: Beales Corner, Severnside North, "
        "Severnside South. Event: October 1998 (+0% flow). Constraints: no more "
        "than 0 properties newly flooded; downstream rise ≤ 0.05 m. "
        "Notes: Keep walls low."
    )

    zero_base = BaselineState(
        h_max=np.zeros_like(site.dem, dtype=np.float32),
        bld_flooded=np.zeros(len(site.buildings), dtype=bool),
        bld_depth=np.zeros(len(site.buildings), dtype=np.float32),
        damage_gbp=0.0,
        q_peak_m3s=0.0,
        down_stage_max_m=0.0,
    )
    context = site_context(site, site.events["oct1998"], zero_base, brief)
    assert "SITE CONTEXT: Bewdley (bewdley), River Severn, event oct1998." in context
    assert "Banks: left 1575 m, right 1552 m." in context
    assert "Allowed setbacks (m): 0, 16, 32, 64, 96." in context
    assert "severnside_north | Severnside North | right | 1283–1517 | 58 |" in context
    assert "beales_corner | Beales Corner | left | 1454–1575 | 34 |" in context
    assert (
        "Existing EA defences (context only; kind | bank | crest m AOD | length m):"
        in context
    )
    assert "wall | right | 22.3 |" in context
    assert "2,200/m" in context and "5,540/m" in context and "4,200/m" in context
    assert "Budget: £15,000,000" in context


def test_site_context_bank_table_values_and_blanks(tiny):
    site, event, base = tiny
    context = site_context(site, event, base, TINY_BRIEF)
    assert (
        "left: ch | ground@0 | ground@16 | ground@32 | peak WL (no scheme)\n"
        "0 | 16.5 | 18.2 | 18.4 | 19.5\n"
        "50 | 16.5 | 18.2 | 18.4 | 19.5"
    ) in context
    assert "east | East | left | 90–134 | 6 | 6" in context
    assert "west | West | right | 186–230 | 6 | 6" in context
    assert "Existing EA defences: none." in context

    bewdley = load("bewdley")
    zero_base = BaselineState(
        h_max=np.zeros_like(bewdley.dem, dtype=np.float32),
        bld_flooded=np.zeros(len(bewdley.buildings), dtype=bool),
        bld_depth=np.zeros(len(bewdley.buildings), dtype=np.float32),
        damage_gbp=0.0,
        q_peak_m3s=0.0,
        down_stage_max_m=0.0,
    )
    brief = Brief(site_id="bewdley", event_id="oct1998", budget_gbp=15_000_000)
    text = site_context(bewdley, bewdley.events["oct1998"], zero_base, brief)
    assert "0 | 19.7 | 21.9 |  |  |  |" in text
    prefixes = [
        build_prompt(
            site=bewdley,
            event=bewdley.events["oct1998"],
            base=zero_base,
            brief=brief,
            round_number=1,
            strategist=index,
            n=4,
        ).prefix
        for index in range(4)
    ]
    assert "Sampled building-free main-line chainage pairs" in prefixes[0]
    assert all(prefix == prefixes[0] for prefix in prefixes)


def test_history_selection_and_diagnostics():
    top = [_record(f"r{i:02}", score=float(i), protected=i) for i in range(1, 9)] + [
        _record("infeasible", score=100.0, feasible=False),
        _record("duplicate", score=99.0, simulated=False),
    ]
    diagnostics = [
        Diagnostic(
            code="no_benefit", severity="info", source="impacts", message="info msg"
        ),
        Diagnostic(
            code="overtopped",
            severity="critical",
            source="impacts",
            message="critical msg",
        ),
        Diagnostic(
            code="priority_unprotected",
            severity="warning",
            source="impacts",
            message="warning msg",
        ),
        Diagnostic(
            code="downstream_rise", severity="info", source="impacts", message="info 2"
        ),
        Diagnostic(
            code="outflanked",
            severity="critical",
            source="impacts",
            message="critical 2",
        ),
    ]
    last = _record("r07-s0-0", score=7.0, diagnostics=diagnostics)
    text = history_block(top=top, last_round=[last])
    assert text.startswith("HISTORY\nTOP SO FAR:\n")
    assert "infeasible" not in text and "duplicate" not in text
    assert '"id":"r08"' in text and '"id":"r03"' in text
    assert '"id":"r02"' not in text and '"id":"r01"' not in text
    assert (
        '{"id":"r08","score":8.0,"protected":8,"newly_flooded":0,"cost_gbp":100000}'
    ) in text
    assert "YOUR LAST ROUND:\n" in text
    assert '"severity":"critical","code":"overtopped","message":"critical msg"' in text
    assert '"severity":"critical","code":"outflanked","message":"critical 2"' in text
    assert (
        '"severity":"warning","code":"priority_unprotected","message":"warning msg"'
        in text
    )
    assert "info msg" not in text and "info 2" not in text
    assert (
        text.index("critical msg")
        < text.index("critical 2")
        < text.index("warning msg")
    )


def test_history_only_after_first_round_and_with_feedback(tiny):
    site, event, base = tiny
    top = [_record("r01-s0-0", score=1.0)]
    kwargs = dict(
        site=site,
        event=event,
        base=base,
        brief=TINY_BRIEF,
        strategist=0,
        n=4,
        top=top,
    )
    first = build_prompt(round_number=1, feedback=True, **kwargs)
    assert "HISTORY" not in first.user and "TOP SO FAR" not in first.user
    oneshot = build_prompt(round_number=2, feedback=False, **kwargs)
    assert "HISTORY" not in oneshot.user and "TOP SO FAR" not in oneshot.user
    second = build_prompt(round_number=2, feedback=True, **kwargs)
    assert "HISTORY" in second.user and "TOP SO FAR" in second.user
    assert second.user.startswith(second.prefix)


def test_history_cap_drops_lowest_ranked_first():
    records = [
        _record(f"r0{i}-s0-0", score=float(i), label="x" * 400) for i in (4, 3, 2, 1)
    ]
    full = history_block(last_round=records, token_cap=100_000)
    assert "r01-s0-0" in full and "r04-s0-0" in full
    two = history_block(last_round=records[:2], token_cap=100_000)
    cap = (len(two) + 3) // 4
    capped = history_block(last_round=records, token_cap=cap)
    assert capped == two
    assert "r01-s0-0" not in capped and "r02-s0-0" not in capped
    assert HISTORY_TOKEN_CAP == 2500


def test_task_line_max_tokens_and_seed():
    assert task_line(4) == (
        "Return exactly 4 new schemes as JSON. Do not repeat an evaluated scheme. "
        "Each rationale: what it protects and why it should avoid the listed failures "
        "(≤ 300 characters)."
    )
    assert max_tokens_for(4) == 3000
    assert max_tokens_for(1) == 900
    assert TEMPERATURE == 0.8
    seed = seed_for(0, 1, 0)
    assert seed == seed_for(0, 1, 0)
    assert len({seed, seed_for(0, 1, 1), seed_for(0, 2, 0), seed_for(1, 1, 0)}) == 4
    assert 0 <= seed < 2**31
    assert len(STRATEGISTS) == 4
