"""Tests for the NSGA-II baseline (IMPACTS §6)."""

from __future__ import annotations

import math
import statistics
from pathlib import Path

import numpy as np
import pytest
from pydantic import TypeAdapter
from typer.testing import CliRunner

from breakline.baselines import nsga
from breakline.baselines.common import scheme_key
from breakline.cli import app
from breakline.config import get_settings
from breakline.contracts import (
    Brief,
    RunMetrics,
    RunRecord,
    SchemeOrigin,
    SessionEvent,
    SessionInfo,
)
from breakline.impacts.score import rank_key
from breakline.schemes.compiler import MAX_HEIGHT_M, compile_scheme
from breakline.schemes.templates import CREST_RAISES_M, template_catalogue
from breakline.sites.sitepack import SitePack, load
from breakline.validation.verify import verify_session

EVENT = TypeAdapter(SessionEvent)
ROOT = Path(__file__).resolve().parents[2]
TINY_BRIEF = Brief.model_validate_json(
    (ROOT / "bench" / "briefs" / "dev_tiny.json").read_bytes()
)


def _median_ground(
    site: SitePack, bank: str, setback: int, from_ch: float, to_ch: float
) -> float:
    profile = site.profiles.profiles[bank][str(setback)]
    step = site.profiles.step_m
    values = [
        value
        for index, value in enumerate(profile)
        if value is not None and from_ch - 1e-9 <= index * step <= to_ch + 1e-9
    ]
    assert values
    return float(statistics.median(values))


def _read(path: Path) -> tuple[list[SessionEvent], SessionInfo]:
    events = [
        EVENT.validate_json(line)
        for line in (path / "events.jsonl").read_bytes().splitlines()
    ]
    info = SessionInfo.model_validate_json((path / "session.json").read_bytes())
    return events, info


def _genes(slots: list[tuple[float, ...]]) -> np.ndarray:
    genes = np.zeros(nsga.N_GENES)
    for slot, values in enumerate(slots):
        genes[slot * 7 : (slot + 1) * 7] = values
    return genes


@pytest.mark.parametrize("site_id", ["tiny", "bewdley"])
def test_decode_follows_spec(site_id: str) -> None:
    site = load(site_id)
    bank_lengths = {info.bank: info.length_m for info in site.manifest.banks}
    setbacks = site.manifest.setbacks_m
    # Two active slots and two inactive (one exactly at the 0.5 threshold).
    genes = _genes(
        [
            (0.9, 0.0, 0.2, 0.1, 0.5, 0.3, 0.0),
            (0.5, 0.9, 0.9, 0.9, 0.9, 0.9, 0.9),
            (0.6, 0.74, 0.7, 0.9, 0.5, 0.0, 1.0),
        ]
    )
    scheme = nsga.decode_scheme(site, genes, 7, 2)
    assert scheme.scheme_id == "x0007"
    assert scheme.origin == SchemeOrigin(kind="nsga", strategist="nsga", round=2)
    assert scheme.polyline_elements == []
    assert len(scheme.bank_elements) == 2
    first, second = scheme.bank_elements
    assert (first.kind, first.bank) == ("wall", "left")
    assert first.setback_m == setbacks[0]
    assert second.kind == "demountable"
    assert second.bank == "right"
    assert second.setback_m == setbacks[-1]
    for element, length_gene, height_gene in (
        (first, 0.3, 0.0),
        (second, 0.0, 1.0),
    ):
        length = min(48.0 + length_gene * (600.0 - 48.0), bank_lengths[element.bank])
        assert element.to_ch_m - element.from_ch_m == pytest.approx(length)
        centre = (element.from_ch_m + element.to_ch_m) / 2.0
        assert any(
            area.bank == element.bank
            and area.chainage_m[0] - 100.0 <= centre <= area.chainage_m[1] + 100.0
            for area in site.manifest.areas
        )
        ground = _median_ground(
            site,
            element.bank,
            element.setback_m,
            element.from_ch_m,
            element.to_ch_m,
        )
        expected = ground + 0.3 + height_gene * (MAX_HEIGHT_M[element.kind] - 0.3)
        assert element.crest_m_aod == pytest.approx(round(expected, 1), abs=1e-9)


def test_all_inactive_slots_decode_to_empty_scheme() -> None:
    site = load("tiny")
    scheme = nsga.decode_scheme(site, _genes([(0.0,) * 7]), 0, 1)
    assert scheme.bank_elements == []


def test_template_slot_decode_follows_spec() -> None:
    site = load("bewdley")
    template_ids = sorted(template_catalogue(site))
    assert len(template_ids) == 4
    # Slot 0: kind bin 3 (template), bank gene -> 2nd template, setback gene -> raise 0.4.
    # The centre, length and height genes are unused for a template slot.
    genes = _genes([(0.9, 0.9, 0.3, 0.75, 0.1, 0.2, 0.3)])
    scheme = nsga.decode_scheme(site, genes, 0, 1)
    assert scheme.bank_elements == []
    assert len(scheme.template_elements) == 1
    template = scheme.template_elements[0]
    assert template.template_id == template_ids[int(0.3 * 4)]
    assert template.crest_raise_m == CREST_RAISES_M[int(0.75 * 6)]
    assert template.crest_raise_m in CREST_RAISES_M

    other = nsga.decode_scheme(
        site, _genes([(0.9, 0.9, 0.3, 0.75, 0.9, 0.8, 0.7)]), 0, 1
    )
    assert other.template_elements == [template]

    # On tiny the catalogue is empty, so the kind gene keeps 3 bins.
    tiny = load("tiny")
    tiny_scheme = nsga.decode_scheme(
        tiny, _genes([(0.9, 0.9, 0.3, 0.75, 0.1, 0.2, 0.3)]), 0, 1
    )
    assert tiny_scheme.template_elements == []
    assert tiny_scheme.bank_elements[0].kind == "demountable"


def test_repeated_template_slot_is_failing_and_decodes_once() -> None:
    site = load("bewdley")
    genes = _genes([(0.9, 0.9, 0.3, 0.75, 0.0, 0.0, 0.0)] * 2)
    scheme = nsga.decode_scheme(site, genes, 0, 1)
    assert len(scheme.template_elements) == 1
    slots = nsga._decode_slots(site, genes, template_catalogue(site))
    assert [slot.failing for slot in slots] == [False, True, False, False]


def test_repair_redraws_only_failing_slots() -> None:
    site = load("bewdley")
    catalogue = template_catalogue(site)
    # Slot 0 is a valid template; slot 1 repeats it, so only its selector gene
    # (slot gene 2) is redrawn.
    first = (0.9, 0.9, 0.3, 0.75, 0.0, 0.0, 0.0)
    genes = _genes([first, first])
    repaired = nsga._repair_row(site, genes, catalogue, 0, 1, np.random.default_rng(0))
    row, scheme = repaired.row, repaired.scheme
    assert not repaired.exhausted
    assert np.array_equal(row[:7], np.array(first))
    assert np.array_equal(row[7:9], np.array(first[:2]))
    assert np.array_equal(row[10:14], np.array(first[3:]))
    assert len(scheme.template_elements) == 2
    assert len({t.template_id for t in scheme.template_elements}) == 2
    expected = nsga.decode_scheme(site, _genes([first]), 0, 1)
    assert scheme.template_elements[0] == expected.template_elements[0]
    assert compile_scheme(site, scheme).feasible

    # Slot 1's bank decode has no ground at setback 0 (profile nulls); its
    # genes are redrawn except the kind gene (slot gene 1), so it stays a bank slot.
    valid_bank = (0.9, 0.5608, 0.7954, 0.4411, 0.0408, 0.1882, 0.0907)
    no_ground = (0.9, 0.0, 0.6, 0.0, 0.3433, 0.0, 0.5)
    repaired = nsga._repair_row(
        site, _genes([valid_bank, no_ground]), catalogue, 0, 1, np.random.default_rng(0)
    )
    row, scheme = repaired.row, repaired.scheme
    assert not repaired.exhausted
    assert np.array_equal(row[:7], np.array(valid_bank))
    assert row[7 + 1] == no_ground[1]
    expected = nsga.decode_scheme(site, _genes([valid_bank]), 0, 1)
    assert scheme.bank_elements[0] == expected.bank_elements[0]
    assert compile_scheme(site, scheme).feasible


def test_repair_with_no_active_slot_redraws_one_slot() -> None:
    site = load("tiny")
    catalogue = template_catalogue(site)
    inactive = (0.5,) * 7
    genes = _genes([inactive] * 4)
    scheme, failing = nsga._check_row(
        site, genes, catalogue, 0, 1, np.random.default_rng(0)
    )
    assert scheme is None and failing is not None and len(failing) == 1
    repaired = nsga._repair_row(site, genes, catalogue, 0, 1, np.random.default_rng(0))
    row, scheme = repaired.row, repaired.scheme
    assert not repaired.exhausted
    changed = [
        slot
        for slot in range(4)
        if not np.array_equal(row[slot * 7 : (slot + 1) * 7], np.array(inactive))
    ]
    assert changed
    for slot in changed:
        assert row[slot * 7 + 1] == inactive[1]
    assert any(row[slot * 7] > 0.5 for slot in changed)
    assert scheme.bank_elements and compile_scheme(site, scheme).feasible


def test_repair_exhaustion_is_flagged(monkeypatch) -> None:
    site = load("bewdley")
    catalogue = template_catalogue(site)
    # A duplicate template slot with the cap exhausted keeps one template and
    # flags the row instead of silently dropping the repeated slot.
    genes = _genes([(0.9, 0.9, 0.3, 0.75, 0.0, 0.0, 0.0)] * 2)
    monkeypatch.setattr(nsga, "MAX_ATTEMPTS", 0)
    repaired = nsga._repair_row(site, genes, catalogue, 0, 1, np.random.default_rng(0))
    assert repaired.exhausted
    assert np.array_equal(repaired.row, genes)
    assert len(repaired.scheme.template_elements) == 1

    # No active slot with the cap exhausted decodes to the empty scheme.
    tiny = load("tiny")
    inactive = _genes([(0.5,) * 7] * 4)
    repaired = nsga._repair_row(
        tiny, inactive, template_catalogue(tiny), 0, 1, np.random.default_rng(0)
    )
    assert repaired.exhausted
    assert repaired.scheme.bank_elements == []
    assert repaired.scheme.template_elements == []


def test_nsga_exhausted_rows_get_failed_objectives(tmp_path: Path, monkeypatch) -> None:
    site = load("tiny")
    event = site.events["synth"]
    seen: list[bool] = []
    real = nsga.objectives

    def spy(record: RunRecord, brief: Brief, *, exhausted: bool = False):
        seen.append(exhausted)
        return real(record, brief, exhausted=exhausted)

    monkeypatch.setattr(nsga, "MAX_ATTEMPTS", 0)
    monkeypatch.setattr(nsga, "objectives", spy)
    path = nsga.run_nsga(site, TINY_BRIEF, event, tmp_path, sims=16, seed=0)
    assert len(seen) == 16
    assert all(seen)
    events, _ = _read(path)
    screen_runs = [
        e.record for e in events if e.type == "run.completed" and e.round is not None
    ]
    # A capped row's last decoded scheme is recorded as a normal run.
    assert len(screen_runs) == 16
    report = verify_session(path)
    assert report["ok"] and report["mismatches"] == 0


def _record(
    *,
    simulated: bool = True,
    protected: int = 10,
    newly: int = 1,
    cost: float = 15_000_000.0,
    rise: float = 0.02,
    mass_error_pct: float = 0.001,
    diagnostics: list | None = None,
) -> RunRecord:
    metrics = (
        RunMetrics(
            properties_affected=20,
            properties_flooded=5,
            properties_protected=protected,
            priority_protected=0,
            properties_newly_flooded=newly,
            newly_wet_area_m2=0.0,
            deeper_area_m2=0.0,
            downstream_stage_change_m=rise,
            cost_gbp=cost,
            damage_gbp=0.0,
            damage_avoided_gbp=0.0,
            benefit_cost_ratio=None,
            within_budget=cost <= 15_000_000.0,
            feasible=True,
            score=0.5,
            mass_error_pct=mass_error_pct,
        )
        if simulated
        else None
    )
    return RunRecord(
        run_id="x0000",
        scheme=nsga.decode_scheme(load("tiny"), _genes([]), 0, 1),
        event_id="nov2000",
        window="screen",
        simulated=simulated,
        metrics=metrics,
        diagnostics=diagnostics or [],
    )


def test_objectives_and_constraints_follow_spec() -> None:
    brief = Brief(
        site_id="bewdley",
        event_id="nov2000",
        budget_gbp=15_000_000.0,
        max_new_flooded_properties=0,
        max_downstream_rise_m=0.05,
    )
    f, g = nsga.objectives(_record(), brief)
    assert f.tolist() == [-7.0, 1.0]
    assert g.tolist() == [1.0, pytest.approx(0.02 - 0.05), 0.0]

    for failed in (_record(simulated=False), _record(mass_error_pct=math.nan)):
        f, g = nsga.objectives(failed, brief)
        assert f.tolist() == [0.0, 10.0]
        assert g.tolist() == [1e6, 1e6, 1e6]

    # A row that hit the resampling cap gets the same failed objectives even
    # though its last decoded scheme ran normally.
    f, g = nsga.objectives(_record(), brief, exhausted=True)
    assert f.tolist() == [0.0, 10.0]
    assert g.tolist() == [1e6, 1e6, 1e6]


def test_nsga_session_on_tiny(tmp_path: Path) -> None:
    site = load("tiny")
    event = site.events["synth"]
    path = nsga.run_nsga(site, TINY_BRIEF, event, tmp_path, sims=128, seed=0)

    events, info = _read(path)
    assert info.session_id.startswith("tiny-nsga-")
    assert info.status == "completed"
    assert info.arm.arm_id == "nsga"
    assert info.arm.provider == "none"
    assert info.arm.max_session_usd == 0
    assert info.arm.rounds == 8
    assert info.arm.schemes_per_call == 16
    assert info.arm.verify_top == 4
    assert info.arm.seed == 0
    assert [e.seq for e in events] == list(range(len(events)))
    assert events[0].type == "session.started"

    screen: dict[str, RunRecord] = {}
    cursor = 2
    for round_ in range(1, 9):
        assert events[cursor].type == "round.started" and events[cursor].round == round_
        cursor += 1
        proposals = events[cursor]
        assert proposals.type == "proposals.received"
        assert proposals.round == round_ and proposals.strategist == "nsga"
        assert proposals.call is None
        assert [s.scheme_id for s in proposals.schemes] == [
            f"x{i:04}" for i in range((round_ - 1) * 16, round_ * 16)
        ]
        assert all(s.origin.kind == "nsga" for s in proposals.schemes)
        cursor += 1
        runs = []
        while events[cursor].type == "run.completed":
            record = events[cursor].record
            assert events[cursor].round == round_
            assert record.window == "screen"
            assert record.simulated and record.metrics is not None
            assert record.scheme.bank_elements
            assert not any(
                d.source == "compiler" and d.severity == "critical"
                for d in record.diagnostics
            )
            screen[record.run_id] = record
            runs.append(record)
            cursor += 1
        assert len(runs) == 16
        done = events[cursor]
        assert done.type == "round.completed" and done.round == round_
        cursor += 1

    started = events[cursor]
    assert started.type == "verification.started"
    assert started.run_ids[0] == "v-b-nothing"
    feasible = sorted(
        (r for r in screen.values() if r.metrics and r.metrics.feasible),
        key=lambda r: r.run_id,
    )
    feasible.sort(key=rank_key, reverse=True)
    distinct: list[RunRecord] = []
    seen: set[str] = set()
    for record in feasible:
        key = scheme_key(record.scheme)
        if key in seen:
            continue
        seen.add(key)
        distinct.append(record)
        if len(distinct) == 4:
            break
    assert started.run_ids == ["v-b-nothing", *(f"v-{r.run_id}" for r in distinct)]

    # Deterministic proposals for a seed.
    first = nsga.run_nsga(site, TINY_BRIEF, event, tmp_path / "again", sims=32, seed=0)
    again = nsga.run_nsga(site, TINY_BRIEF, event, tmp_path / "again2", sims=32, seed=0)
    other = nsga.run_nsga(site, TINY_BRIEF, event, tmp_path / "seed1", sims=32, seed=1)

    def proposals(path: Path) -> list:
        events_, _ = _read(path)
        return [s for e in events_ if e.type == "proposals.received" for s in e.schemes]

    assert proposals(first) == proposals(again)
    assert proposals(first) != proposals(other)

    assert nsga.best_feasible_score(path) is not None

    report = verify_session(path)
    assert report["ok"] and report["mismatches"] == 0


def test_baseline_cli_nsga_writes_session(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("BREAKLINE_DATA_DIR", str(tmp_path))
    get_settings.cache_clear()
    try:
        result = CliRunner().invoke(
            app,
            [
                "baseline",
                "nsga",
                "--brief",
                str(ROOT / "bench" / "briefs" / "dev_tiny.json"),
                "--sims",
                "16",
                "--seed",
                "5",
            ],
        )
    finally:
        get_settings.cache_clear()
    assert result.exit_code == 0, result.output
    (session,) = list((tmp_path / "sessions").iterdir())
    info = SessionInfo.model_validate_json((session / "session.json").read_bytes())
    assert info.arm.arm_id == "nsga" and info.arm.seed == 5
    assert info.arm.rounds == 1
    assert "nsga:" in result.output


def test_baseline_cli_nsga_rejects_bad_sims(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("BREAKLINE_DATA_DIR", str(tmp_path))
    get_settings.cache_clear()
    try:
        result = CliRunner().invoke(
            app,
            [
                "baseline",
                "nsga",
                "--brief",
                str(ROOT / "bench" / "briefs" / "dev_tiny.json"),
                "--sims",
                "10",
            ],
        )
    finally:
        get_settings.cache_clear()
    assert result.exit_code == 2
    assert "multiple of 16" in result.output
