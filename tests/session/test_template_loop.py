"""Template elements through the pipelined session loop and verification."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from pathlib import Path

import pytest
from pydantic import TypeAdapter
from shapely.geometry import LineString

from breakline.ai.clients import LlmResult
from breakline.ai.prompts import seed_for
from breakline.ai.proposer import canonical_key, canonical_scheme
from breakline.contracts import (
    ArmConfig,
    BankElement,
    Brief,
    LlmCall,
    ProposedElement,
    ProposedScheme,
    ProposerOutput,
    RunRecord,
    Scheme,
    SchemeOrigin,
    SessionEvent,
    SessionInfo,
    SessionRequest,
    TemplateElement,
)
from breakline.engine import frames
from breakline.schemes.compiler import compile_scheme
from breakline.session import loop, pipeline
from breakline.session.loop import _bind_result
from breakline.sites.sitepack import load
from breakline.validation import verify
from breakline.validation.verify import verify_session


def _asset(asset_id, kind, crest, coords, line_id):
    return {
        "asset_id": asset_id,
        "kind": kind,
        "crest_m_aod": crest,
        "crest_source": "actual",
        "built": "2025",
        "line_id": line_id,
        "geometry": LineString(coords),
    }


T1 = _asset("t1a", "wall", 20.5, [(400, 200), (400, 160)], "t1")
T2 = _asset("t2a", "wall", 20.5, [(420, 200), (420, 160)], "t2")


@pytest.fixture(scope="module")
def template_site():
    tiny = load("tiny")
    return replace(tiny, defences_ea=[T1, T2])


def request(**kwargs) -> SessionRequest:
    return SessionRequest(
        brief=Brief.model_validate_json(
            Path("bench/briefs/dev_tiny.json").read_bytes()
        ),
        arm=ArmConfig(arm_id="ultrafast", seed=17, **kwargs),
    )


def read_replay(root: Path, session_id: str):
    directory = root / session_id
    adapter = TypeAdapter(SessionEvent)
    events = [
        adapter.validate_json(line)
        for line in (directory / "events.jsonl").read_bytes().splitlines()
    ]
    return (
        directory,
        SessionInfo.model_validate_json((directory / "session.json").read_bytes()),
        events,
    )


def _result(parsed: ProposerOutput | None) -> LlmResult:
    return LlmResult(
        parsed=parsed,
        raw_text=parsed.model_dump_json() if parsed is not None else "",
        call=LlmCall(
            provider="fireworks",
            model_requested="requested-model",
            model_served="served-model",
            latency_s=0.1,
            tokens_in=100,
            tokens_out=100,
            cost_usd=0.0,
            ok=parsed is not None,
            error=None if parsed is not None else "unavailable",
        ),
    )


def _template_proposal(*templates: TemplateElement, label: str = "Template"):
    return ProposedScheme(
        label=label,
        elements=[],
        template_elements=list(templates),
        rationale="Existing defence line",
    )


def _mixed_proposal(bank: ProposedElement, *templates: TemplateElement, label="Mixed"):
    return ProposedScheme(
        label=label,
        elements=[bank],
        template_elements=list(templates),
        rationale="Bank and template",
    )


def _seeds(rounds: int = 1):
    return {
        seed_for(17, round_number, strategist): (round_number, strategist)
        for round_number in range(1, rounds + 1)
        for strategist in range(4)
    }


@pytest.mark.asyncio
async def test_template_only_session_runs_verifies_and_replays(
    tmp_path, monkeypatch, template_site
):
    seeds = _seeds()
    template = TemplateElement(template_id="t1", crest_raise_m=0.0)

    async def complete(provider, model, system, user, schema, **kwargs):
        _, strategist = seeds[kwargs["seed"]]
        if strategist == 0:
            return _result(ProposerOutput(schemes=[_template_proposal(template)]))
        return _result(None)

    monkeypatch.setattr(loop, "load", lambda site_id: template_site)
    monkeypatch.setattr(loop, "complete_json", complete)
    session_id = await loop.run_session(request(rounds=1, verify_top=1), tmp_path)
    directory, info, events = read_replay(tmp_path, session_id)
    assert info.status == "completed", events[-1]

    proposals = [e for e in events if e.type == "proposals.received"]
    direct = next(e for e in proposals if e.strategist == "direct")
    (scheme,) = direct.schemes
    assert scheme.bank_elements == []
    assert scheme.template_elements == [template]

    runs = {e.record.run_id: e.record for e in events if e.type == "run.completed"}
    record = runs["r01-s0-0"]
    assert record.simulated
    assert record.frames_file == "runs/r01-s0-0.blf.gz"
    assert record.metrics is not None and record.metrics.cost_gbp > 0
    [stat] = record.element_stats
    assert stat.index == 0 and stat.template_id == "t1"
    assert stat.kind == "wall" and stat.length_m == pytest.approx(40.0)
    header, _, _, footprint = frames.decode(
        (directory / record.frames_file).read_bytes()
    )
    assert header.n_frames == 12 and footprint.any()

    verification = next(e for e in events if e.type == "verification.started")
    assert verification.run_ids == ["v-b-nothing", "v-r01-s0-0"]
    terminal = events[-1]
    assert terminal.type == "session.completed" and terminal.shortlist == ["v-r01-s0-0"]

    monkeypatch.setattr(verify, "load", lambda site_id: template_site)
    report = verify_session(directory)
    assert report["ok"] is True, report


@pytest.mark.asyncio
async def test_mixed_scheme_session_preserves_bank_then_template_indices(
    tmp_path, monkeypatch, template_site
):
    seeds = _seeds()
    bank = ProposedElement(
        kind="wall",
        bank="right",
        setback_m=0,
        from_ch_m=80.0,
        to_ch_m=112.0,
        crest_m_aod=19.0,
    )
    template = TemplateElement(template_id="t1", crest_raise_m=0.2)

    async def complete(provider, model, system, user, schema, **kwargs):
        _, strategist = seeds[kwargs["seed"]]
        if strategist == 0:
            return _result(ProposerOutput(schemes=[_mixed_proposal(bank, template)]))
        return _result(None)

    monkeypatch.setattr(loop, "load", lambda site_id: template_site)
    monkeypatch.setattr(loop, "complete_json", complete)
    session_id = await loop.run_session(request(rounds=1, verify_top=1), tmp_path)
    directory, info, events = read_replay(tmp_path, session_id)
    assert info.status == "completed", events[-1]

    record = next(
        e.record
        for e in events
        if e.type == "run.completed" and e.record.run_id == "r01-s0-0"
    )
    assert record.simulated
    assert len(record.scheme.bank_elements) == 1
    assert len(record.scheme.template_elements) == 1
    assert [stat.index for stat in record.element_stats] == [0, 1]
    assert record.element_stats[0].template_id is None
    assert record.element_stats[1].template_id == "t1"

    monkeypatch.setattr(verify, "load", lambda site_id: template_site)
    report = verify_session(directory)
    assert report["ok"] is True, report


def test_bind_result_remaps_reordered_bank_and_template_indices_and_diagnostics(
    template_site,
):
    b_right_short = BankElement(
        kind="wall",
        bank="right",
        setback_m=0,
        from_ch_m=80.0,
        to_ch_m=88.0,
        crest_m_aod=19.0,
    )
    b_left = BankElement(
        kind="wall",
        bank="left",
        setback_m=0,
        from_ch_m=0.0,
        to_ch_m=40.0,
        crest_m_aod=19.0,
    )
    t2 = TemplateElement(template_id="t2", crest_raise_m=0.0)
    t1 = TemplateElement(template_id="t1", crest_raise_m=0.0)
    owner = Scheme(
        scheme_id="r01-s0-0",
        label="Reordered",
        bank_elements=[b_right_short, b_left],
        template_elements=[t2, t1],
        origin=SchemeOrigin(kind="ai"),
    )
    ordered = canonical_scheme(owner)
    compiled = compile_scheme(template_site, ordered)
    record = RunRecord(
        run_id="r01-s0-0",
        scheme=ordered,
        event_id="synth",
        window="screen",
        simulated=False,
        metrics=None,
        element_stats=compiled.stats,
        diagnostics=compiled.diagnostics,
    )
    bound = _bind_result(record, owner, "r01-s0-0")
    assert bound.scheme == owner
    # Element 0 is too short, so the compiler emits no stat for it; the other
    # indices are remapped to the owner's bank -> template order.
    assert [stat.index for stat in bound.element_stats] == [1, 2, 3]
    assert [stat.template_id for stat in bound.element_stats] == [None, "t2", "t1"]

    recompiled = compile_scheme(template_site, owner)
    assert [
        (stat.index, stat.template_id, stat.length_m, stat.footprint_cells)
        for stat in bound.element_stats
    ] == [
        (stat.index, stat.template_id, stat.length_m, stat.footprint_cells)
        for stat in recompiled.stats
    ]
    assert [(d.code, d.element_index) for d in bound.diagnostics] == [
        (d.code, d.element_index) for d in recompiled.diagnostics
    ]


@pytest.mark.asyncio
async def test_reordered_rejected_scheme_diagnostics_verify(
    tmp_path, monkeypatch, template_site
):
    seeds = _seeds()
    owner = ProposedScheme(
        label="Reordered rejected",
        elements=[
            ProposedElement(
                kind="wall",
                bank="right",
                setback_m=0,
                from_ch_m=80.0,
                to_ch_m=88.0,
                crest_m_aod=19.0,
            ),
            ProposedElement(
                kind="wall",
                bank="left",
                setback_m=0,
                from_ch_m=0.0,
                to_ch_m=40.0,
                crest_m_aod=19.0,
            ),
        ],
        template_elements=[
            TemplateElement(template_id="t2", crest_raise_m=0.0),
            TemplateElement(template_id="t1", crest_raise_m=0.0),
        ],
        rationale="Reordered",
    )

    async def complete(provider, model, system, user, schema, **kwargs):
        _, strategist = seeds[kwargs["seed"]]
        if strategist == 0:
            return _result(ProposerOutput(schemes=[owner]))
        return _result(None)

    monkeypatch.setattr(loop, "load", lambda site_id: template_site)
    monkeypatch.setattr(loop, "complete_json", complete)
    session_id = await loop.run_session(request(rounds=1, verify_top=0), tmp_path)
    directory, info, events = read_replay(tmp_path, session_id)
    assert info.status == "completed", events[-1]
    record = next(
        e.record
        for e in events
        if e.type == "run.completed" and e.record.run_id == "r01-s0-0"
    )
    assert not record.simulated
    assert record.diagnostics

    monkeypatch.setattr(verify, "load", lambda site_id: template_site)
    report = verify_session(directory)
    assert report["ok"] is True, report


@pytest.mark.asyncio
async def test_reordered_template_schemes_dedupe_and_reuse_frames(
    tmp_path, monkeypatch, template_site
):
    seeds = _seeds()
    t1 = TemplateElement(template_id="t1", crest_raise_m=0.1)
    t2 = TemplateElement(template_id="t2", crest_raise_m=0.2)

    async def complete(provider, model, system, user, schema, **kwargs):
        _, strategist = seeds[kwargs["seed"]]
        if strategist == 0:
            return _result(
                ProposerOutput(schemes=[_template_proposal(t1, t2, label="First")])
            )
        if strategist == 1:
            return _result(
                ProposerOutput(schemes=[_template_proposal(t2, t1, label="Reordered")])
            )
        return _result(None)

    monkeypatch.setattr(loop, "load", lambda site_id: template_site)
    monkeypatch.setattr(loop, "complete_json", complete)
    session_id = await loop.run_session(request(rounds=1, verify_top=1), tmp_path)
    directory, info, events = read_replay(tmp_path, session_id)
    assert info.status == "completed", events[-1]

    runs = {
        e.record.run_id: e.record
        for e in events
        if e.type == "run.completed" and e.record.run_id.startswith("r01-")
    }
    assert set(runs) == {"r01-s0-0", "r01-s1-0"}
    assert canonical_key(runs["r01-s0-0"].scheme) == canonical_key(
        runs["r01-s1-0"].scheme
    )
    live = [r for r in runs.values() if r.simulated]
    duplicates = [r for r in runs.values() if not r.simulated]
    assert len(live) == 1 and len(duplicates) == 1
    duplicate = duplicates[0]
    assert duplicate.frames_file == live[0].frames_file
    assert duplicate.metrics == live[0].metrics
    assert duplicate.diagnostics[0].code == "duplicate"
    assert duplicate.diagnostics[0].message == f"Duplicate of {live[0].run_id}"

    verification = next(e for e in events if e.type == "verification.started")
    assert verification.run_ids == ["v-b-nothing", f"v-{live[0].run_id}"]
    assert events[-1].shortlist == [f"v-{live[0].run_id}"]


@pytest.mark.asyncio
async def test_different_template_ids_and_raises_remain_distinct(
    tmp_path, monkeypatch, template_site
):
    seeds = _seeds()
    proposals = {
        0: _template_proposal(TemplateElement(template_id="t1", crest_raise_m=0.0)),
        1: _template_proposal(TemplateElement(template_id="t1", crest_raise_m=0.1)),
        2: _template_proposal(TemplateElement(template_id="t2", crest_raise_m=0.0)),
    }

    async def complete(provider, model, system, user, schema, **kwargs):
        _, strategist = seeds[kwargs["seed"]]
        if strategist in proposals:
            return _result(ProposerOutput(schemes=[proposals[strategist]]))
        return _result(None)

    monkeypatch.setattr(loop, "load", lambda site_id: template_site)
    monkeypatch.setattr(loop, "complete_json", complete)
    session_id = await loop.run_session(request(rounds=1, verify_top=0), tmp_path)
    _, info, events = read_replay(tmp_path, session_id)
    assert info.status == "completed", events[-1]

    runs = {
        e.record.run_id: e.record
        for e in events
        if e.type == "run.completed" and e.record.run_id.startswith("r01-")
    }
    assert set(runs) == {"r01-s0-0", "r01-s1-0", "r01-s2-0"}
    assert all(record.simulated for record in runs.values())
    assert len({canonical_key(record.scheme) for record in runs.values()}) == 3
    assert len({record.frames_file for record in runs.values()}) == 3


@pytest.mark.asyncio
async def test_compiler_that_ignores_templates_is_rejected(
    tmp_path, monkeypatch, template_site
):
    seeds = _seeds()
    template = TemplateElement(template_id="t1", crest_raise_m=0.0)

    async def complete(provider, model, system, user, schema, **kwargs):
        _, strategist = seeds[kwargs["seed"]]
        if strategist == 0:
            return _result(ProposerOutput(schemes=[_template_proposal(template)]))
        return _result(None)

    real_compile = pipeline.compile_scheme

    def ignoring_compile(site, scheme):
        stripped = scheme.model_copy(update={"template_elements": []})
        return real_compile(site, stripped)

    monkeypatch.setattr(loop, "load", lambda site_id: template_site)
    monkeypatch.setattr(loop, "complete_json", complete)
    monkeypatch.setattr(pipeline, "compile_scheme", ignoring_compile)
    session_id = await loop.run_session(request(rounds=1, verify_top=0), tmp_path)
    _, info, events = read_replay(tmp_path, session_id)
    assert info.status == "failed"
    assert events[-1].type == "session.failed"
    assert "template" in events[-1].error.lower()
    assert not any(
        e.type == "run.completed" and e.record.run_id == "r01-s0-0" for e in events
    )


@pytest.mark.asyncio
async def test_signed_zero_template_raises_dedupe_reordered_mixed_and_reuse_frames(
    tmp_path, monkeypatch, template_site
):
    seeds = _seeds()
    bank = ProposedElement(
        kind="wall",
        bank="right",
        setback_m=0,
        from_ch_m=80.0,
        to_ch_m=112.0,
        crest_m_aod=19.0,
    )
    zero_neg = TemplateElement(template_id="t1", crest_raise_m=-0.0)
    zero_pos = TemplateElement(template_id="t2", crest_raise_m=0.0)
    zero_t1_pos = TemplateElement(template_id="t1", crest_raise_m=0.0)
    higher = TemplateElement(template_id="t1", crest_raise_m=0.1)

    async def complete(provider, model, system, user, schema, **kwargs):
        _, strategist = seeds[kwargs["seed"]]
        if strategist == 0:
            return _result(
                ProposerOutput(
                    schemes=[_mixed_proposal(bank, zero_neg, zero_pos, label="First")]
                )
            )
        if strategist == 1:
            return _result(
                ProposerOutput(
                    schemes=[
                        _mixed_proposal(bank, zero_pos, zero_t1_pos, label="Reordered")
                    ]
                )
            )
        if strategist == 2:
            return _result(
                ProposerOutput(
                    schemes=[_mixed_proposal(bank, higher, zero_pos, label="Higher")]
                )
            )
        return _result(None)

    monkeypatch.setattr(loop, "load", lambda site_id: template_site)
    monkeypatch.setattr(loop, "complete_json", complete)
    session_id = await loop.run_session(request(rounds=1, verify_top=0), tmp_path)
    directory, info, events = read_replay(tmp_path, session_id)
    assert info.status == "completed", events[-1]

    runs = {
        e.record.run_id: e.record
        for e in events
        if e.type == "run.completed" and e.record.run_id.startswith("r01-")
    }
    assert set(runs) == {"r01-s0-0", "r01-s1-0", "r01-s2-0"}
    first, second = runs["r01-s0-0"], runs["r01-s1-0"]
    assert canonical_key(first.scheme) == canonical_key(second.scheme)
    live = [record for record in (first, second) if record.simulated]
    duplicates = [record for record in (first, second) if not record.simulated]
    assert len(live) == 1 and len(duplicates) == 1
    live_record, duplicate = live[0], duplicates[0]
    assert live_record.frames_file == f"runs/{live_record.run_id}.blf.gz"
    assert (directory / live_record.frames_file).is_file()
    assert duplicate.frames_file == live_record.frames_file
    assert duplicate.metrics == live_record.metrics
    assert duplicate.element_stats == []
    assert duplicate.diagnostics[0].code == "duplicate"
    assert duplicate.diagnostics[0].message == f"Duplicate of {live_record.run_id}"

    different = runs["r01-s2-0"]
    assert different.simulated
    assert canonical_key(different.scheme) != canonical_key(live_record.scheme)
    assert different.frames_file == "runs/r01-s2-0.blf.gz"
    assert different.frames_file != live_record.frames_file
    assert not any(d.code == "duplicate" for d in different.diagnostics)


@pytest.mark.asyncio
async def test_reversed_completion_order_history_is_deterministic_for_reordered_mixed_schemes(
    tmp_path, monkeypatch, template_site
):
    seeds = _seeds(rounds=2)
    bank = ProposedElement(
        kind="wall",
        bank="right",
        setback_m=0,
        from_ch_m=80.0,
        to_ch_m=112.0,
        crest_m_aod=19.0,
    )
    t1 = TemplateElement(template_id="t1", crest_raise_m=-0.0)
    t2 = TemplateElement(template_id="t2", crest_raise_m=0.1)
    first_scheme = _mixed_proposal(bank, t1, t2, label="First")
    reordered_scheme = _mixed_proposal(bank, t2, t1, label="Reordered")

    async def run(order):
        turn = [asyncio.Event() for _ in order]
        turn[0].set()
        positions = {strategist: position for position, strategist in enumerate(order)}
        prompts = {}

        async def complete(provider, model, system, user, schema, **kwargs):
            round_number, strategist = seeds[kwargs["seed"]]
            if round_number == 2:
                prompts[strategist] = (system, user)
                return _result(None)
            position = positions[strategist]
            await asyncio.wait_for(turn[position].wait(), timeout=5)
            if position + 1 < len(order):
                turn[position + 1].set()
            if strategist == 0:
                return _result(ProposerOutput(schemes=[first_scheme]))
            if strategist == 1:
                return _result(ProposerOutput(schemes=[reordered_scheme]))
            return _result(None)

        monkeypatch.setattr(loop, "load", lambda site_id: template_site)
        monkeypatch.setattr(loop, "complete_json", complete)
        session_id = await loop.run_session(
            request(rounds=2, strategists=2, verify_top=0),
            tmp_path / f"order-{''.join(map(str, order))}",
        )
        return session_id, prompts

    forward_id, forward_prompts = await run([0, 1])
    reverse_id, reverse_prompts = await run([1, 0])
    assert forward_prompts == reverse_prompts
    assert set(forward_prompts) == {0, 1}
    for _, user in forward_prompts.values():
        assert "HISTORY" in user
        assert "Element summaries:" in user
        assert '"templates":[[' in user
        assert '"banks":[[' in user
        assert '"id":"r01-s0-0"' in user
        assert '"templates":[["t1",0.0],["t2",0.1]]' in user
        assert '"banks":[["wall","right",0,80.0,112.0,19.0]]' in user
    assert forward_id != reverse_id


def test_legacy_replay_fixture_loads_without_template_fields():
    root = (
        Path(__file__).resolve().parents[1] / "fixtures" / "sessions" / "tiny-fixture"
    )
    adapter = TypeAdapter(SessionEvent)
    events = [
        adapter.validate_json(line)
        for line in (root / "events.jsonl").read_bytes().splitlines()
        if line.strip()
    ]
    completed = [e.record for e in events if e.type == "run.completed"]
    assert completed
    for record in completed:
        assert record.scheme.template_elements == []
        assert all(stat.template_id is None for stat in record.element_stats)
