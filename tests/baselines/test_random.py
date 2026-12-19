"""Tests for the random-search baseline (IMPACTS §6)."""

from __future__ import annotations

import json
import statistics
from collections import Counter
from pathlib import Path

import pytest
from pydantic import TypeAdapter
from typer.testing import CliRunner

from breakline.baselines import random_search
from breakline.baselines.common import scheme_key
from breakline.cli import app
from breakline.config import get_settings
from breakline.contracts import Brief, SessionEvent, SessionInfo
from breakline.engine import frames
from breakline.impacts.score import rank_key
from breakline.schemes.compiler import MAX_HEIGHT_M, compile_scheme
from breakline.schemes.templates import CREST_RAISES_M, template_catalogue
from breakline.sites.sitepack import SitePack, load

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


@pytest.mark.parametrize("site_id", ["tiny", "bewdley"])
def test_sampler_follows_spec(site_id: str) -> None:
    site = load(site_id)
    catalogue = template_catalogue(site)
    bank_lengths = {info.bank: info.length_m for info in site.manifest.banks}
    sampled = random_search.sample_schemes(site, 128, seed=0)
    assert len(sampled) == 128
    schemes = [item.scheme for item in sampled]
    assert [s.scheme_id for s in schemes] == [f"x{i:04}" for i in range(128)]
    for index, (scheme, attempts) in enumerate(sampled):
        assert attempts >= 1
        assert scheme.origin.kind == "random"
        assert scheme.origin.strategist == "random"
        assert scheme.origin.round == index // 16 + 1
        assert scheme.polyline_elements == []
        n_t = len(scheme.template_elements)
        n_b = len(scheme.bank_elements)
        assert 1 <= n_t + n_b <= 4
        if n_t == 0:
            assert 1 <= n_b <= 4
        else:
            assert n_t <= min(4, len(catalogue))
            assert 0 <= n_b <= 4 - n_t
        if not catalogue:
            assert scheme.template_elements == []
        assert random_search.cheap_checks_pass(site, scheme)
        assert compile_scheme(site, scheme).feasible
        template_ids = [element.template_id for element in scheme.template_elements]
        assert len(template_ids) == len(set(template_ids))
        for template in scheme.template_elements:
            assert template.template_id in catalogue
            assert template.crest_raise_m in CREST_RAISES_M
        for element in scheme.bank_elements:
            assert element.kind in ("wall", "embankment", "demountable")
            assert element.bank in ("left", "right")
            assert element.setback_m in site.manifest.setbacks_m
            assert 0.0 <= element.from_ch_m < element.to_ch_m
            assert element.to_ch_m <= bank_lengths[element.bank]
            length = element.to_ch_m - element.from_ch_m
            assert 48.0 - 1e-9 <= length <= 600.0 + 1e-9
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
            margin = element.crest_m_aod - ground
            assert 0.3 - 0.05 <= margin <= MAX_HEIGHT_M[element.kind] + 0.05
            assert element.crest_m_aod == pytest.approx(
                round(element.crest_m_aod, 1), abs=1e-9
            )
    if catalogue:
        bank_only = sum(1 for s in schemes if not s.template_elements)
        assert abs(bank_only - 64) <= 16
        used_ids = {t.template_id for s in schemes for t in s.template_elements}
        used_raises = {t.crest_raise_m for s in schemes for t in s.template_elements}
        assert used_ids == set(catalogue)
        assert used_raises == set(CREST_RAISES_M)


def test_sampler_is_deterministic_and_element_counts_in_bounds() -> None:
    site = load("tiny")
    first = random_search.sample_schemes(site, 32, seed=0)
    assert first == random_search.sample_schemes(site, 32, seed=0)
    assert first != random_search.sample_schemes(site, 32, seed=1)

    counts = Counter(
        len(item.scheme.bank_elements)
        for item in random_search.sample_schemes(site, 800, seed=3)
    )
    # k ~ U{1..4} per attempt; whole-scheme rejection skews accepted counts low.
    assert set(counts) == {1, 2, 3, 4}
    assert counts[1] == max(counts.values())
    assert counts[1] > counts[4]


def test_random_session_on_tiny(tmp_path: Path) -> None:
    site = load("tiny")
    event = site.events["synth"]
    path = random_search.run_random(site, TINY_BRIEF, event, tmp_path, sims=32, seed=0)

    events, info = _read(path)
    sampler = json.loads((path / "sampler.json").read_bytes())
    assert sampler["seed"] == 0 and sampler["sims"] == 32
    assert [item["scheme_id"] for item in sampler["schemes"]] == [
        f"x{i:04}" for i in range(32)
    ]
    assert all(item["attempts"] >= 1 for item in sampler["schemes"])
    assert sampler["total_attempts"] == sum(
        item["attempts"] for item in sampler["schemes"]
    )
    assert [e.seq for e in events] == list(range(len(events)))
    assert [e.t for e in events] == sorted(e.t for e in events)
    assert events[0].type == "session.started"
    assert events[0].t >= 0
    assert info.session_id.startswith("tiny-random-")
    assert info.status == "completed"
    assert info.arm.arm_id == "random"
    assert info.arm.provider == "none"
    assert info.arm.max_session_usd == 0
    assert info.arm.feedback is False and info.arm.escalation is False
    assert info.arm.rounds == 2 and info.arm.verify_top == 4
    assert info.arm.seed == 0
    assert info == events[0].session.model_copy(update={"status": "completed"})

    baseline = events[1]
    assert baseline.type == "run.completed" and baseline.round is None
    assert (baseline.record.run_id, baseline.record.window) == ("b-nothing", "screen")

    # Walk the two rounds: one proposals.received with 16 schemes, then the runs.
    screen: dict[str, object] = {}
    cursor = 2
    for round_ in (1, 2):
        assert events[cursor].type == "round.started"
        assert events[cursor].round == round_
        cursor += 1
        proposals = events[cursor]
        assert proposals.type == "proposals.received"
        assert proposals.round == round_ and proposals.strategist == "random"
        assert proposals.call is None
        assert len(proposals.schemes) == 16
        assert [s.scheme_id for s in proposals.schemes] == [
            f"x{i:04}" for i in range((round_ - 1) * 16, round_ * 16)
        ]
        by_id = {s.scheme_id: s for s in proposals.schemes}
        cursor += 1
        runs = []
        while events[cursor].type == "run.completed":
            run = events[cursor]
            assert run.round == round_
            assert run.record.window == "screen"
            assert run.record.scheme == by_id[run.record.run_id]
            assert run.record.simulated == (run.record.metrics is not None)
            if run.record.simulated:
                assert run.record.frames_file
                assert run.record.metrics is not None
                data = (path / run.record.frames_file).read_bytes()
                header, *_ = frames.decode(data)
                assert header.rows == site.manifest.grid.rows
                assert header.cols == site.manifest.grid.cols
                assert header.n_frames == len(header.frame_times_s) > 0
            else:
                assert run.record.frames_file is None
                assert any(d.severity == "critical" for d in run.record.diagnostics)
            screen[run.record.run_id] = run.record
            runs.append(run.record)
            cursor += 1
        assert len(runs) == 16
        assert set(screen) >= {r.run_id for r in runs}
        done = events[cursor]
        assert done.type == "round.completed" and done.round == round_
        feasible_so_far = [
            r for r in screen.values() if r.metrics is not None and r.metrics.feasible
        ]
        if feasible_so_far:
            best_score = max(r.metrics.score for r in feasible_so_far)
            best_ids = {
                r.run_id for r in feasible_so_far if r.metrics.score == best_score
            }
            assert done.best_run_id in best_ids
            assert done.best_score == best_score
        else:
            assert done.best_run_id is None and done.best_score is None
        cursor += 1

    started = events[cursor]
    assert started.type == "verification.started"
    cursor += 1
    verified_events = []
    while events[cursor].type == "run.completed":
        run = events[cursor]
        assert run.round is None and run.record.window == "full"
        verified_events.append(run.record)
        cursor += 1
    assert cursor == len(events) - 1
    assert events[cursor].type == "session.completed"

    # Expected verification set from the spec: best 4 feasible distinct schemes.
    feasible = sorted(
        (r for r in screen.values() if r.metrics and r.metrics.feasible),
        key=lambda r: r.run_id,
    )
    feasible.sort(key=rank_key, reverse=True)
    distinct: list = []
    seen: set[str] = set()
    for record in feasible:
        key = scheme_key(record.scheme)
        if key in seen:
            continue
        seen.add(key)
        distinct.append(record)
        if len(distinct) == 4:
            break
    expected_ids = ["v-b-nothing", *(f"v-{r.run_id}" for r in distinct)]
    assert started.run_ids == expected_ids
    assert verified_events[0].run_id == "v-b-nothing"
    assert set(r.run_id for r in verified_events) == set(expected_ids)
    verified_by_id = {r.run_id: r for r in verified_events}
    for record in distinct:
        assert verified_by_id[f"v-{record.run_id}"].scheme == record.scheme

    terminal = events[cursor]
    assert terminal.type == "session.completed"
    assert not terminal.cancelled
    verified_scored = [r for r in verified_events if r.run_id != "v-b-nothing"]
    expected_shortlist = [
        r.run_id for r in sorted(verified_scored, key=lambda r: -r.metrics.score)
    ]
    assert terminal.shortlist == expected_shortlist
    assert terminal.totals.runs == 1 + 32 + 1 + len(verified_scored)
    assert terminal.totals.rounds == 2
    assert terminal.totals.llm_calls == 0 and terminal.totals.cost_usd == {}


def test_baseline_cli_random_writes_session(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("BREAKLINE_DATA_DIR", str(tmp_path))
    get_settings.cache_clear()
    try:
        result = CliRunner().invoke(
            app,
            [
                "baseline",
                "random",
                "--brief",
                str(ROOT / "bench" / "briefs" / "dev_tiny.json"),
                "--sims",
                "2",
                "--seed",
                "5",
            ],
        )
    finally:
        get_settings.cache_clear()
    assert result.exit_code == 0, result.output
    (session,) = list((tmp_path / "sessions").iterdir())
    info = SessionInfo.model_validate_json((session / "session.json").read_bytes())
    assert info.arm.arm_id == "random" and info.arm.seed == 5
    assert info.arm.rounds == 1
    assert "sampler:" in result.output
    sampler = json.loads((session / "sampler.json").read_bytes())
    assert sampler["seed"] == 5 and sampler["sims"] == 2
    assert len(sampler["schemes"]) == 2
