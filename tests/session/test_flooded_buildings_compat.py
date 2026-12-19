"""Compatibility tests for RunRecord.flooded_buildings across session paths."""

from __future__ import annotations

import json
from pathlib import Path
from shutil import copytree

import pytest
from pydantic import TypeAdapter

from breakline.ai.clients import LlmResult
from breakline.ai.prompts import seed_for
from breakline.contracts import (
    ArmConfig,
    Brief,
    LlmCall,
    ProposedElement,
    ProposedScheme,
    ProposerOutput,
    SessionEvent,
    SessionRequest,
)
from breakline.session import loop
from breakline.sites.sitepack import load
from breakline.validation.verify import verify_session

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "sessions" / "tiny-fixture"


def _request(**kwargs) -> SessionRequest:
    return SessionRequest(
        brief=Brief.model_validate_json(
            Path("bench/briefs/dev_tiny.json").read_bytes()
        ),
        arm=ArmConfig(arm_id="ultrafast", seed=17, **kwargs),
    )


def _result(parsed: ProposerOutput) -> LlmResult:
    return LlmResult(
        parsed=parsed,
        raw_text=parsed.model_dump_json(),
        call=LlmCall(
            provider="fireworks",
            model_requested="requested-model",
            model_served="served-model",
            latency_s=0.1,
            tokens_in=100,
            tokens_out=100,
            cost_usd=0.0,
            ok=True,
        ),
    )


def _schemes() -> ProposerOutput:
    return ProposerOutput(
        schemes=[
            ProposedScheme(
                label="Feasible",
                elements=[
                    ProposedElement(
                        kind="wall",
                        bank="right",
                        setback_m=0,
                        from_ch_m=80.0,
                        to_ch_m=112.0,
                        crest_m_aod=19.0,
                    )
                ],
                rationale="Feasible wall",
            ),
            ProposedScheme(
                label="Rejected",
                elements=[
                    ProposedElement(
                        kind="wall",
                        bank="right",
                        setback_m=0,
                        from_ch_m=80.0,
                        to_ch_m=88.0,
                        crest_m_aod=19.0,
                    )
                ],
                rationale="Too short",
            ),
        ]
    )


def _read_replay(root: Path, session_id: str):
    directory = root / session_id
    adapter = TypeAdapter(SessionEvent)
    events = [
        adapter.validate_json(line)
        for line in (directory / "events.jsonl").read_bytes().splitlines()
    ]
    return directory, events


@pytest.mark.asyncio
async def test_duplicates_rejected_and_full_verification_flooded_buildings(
    tmp_path, monkeypatch
):
    seeds = {seed_for(17, 1, strategist): strategist for strategist in range(2)}

    async def complete(provider, model, system, user, schema, **kwargs):
        assert kwargs["seed"] in seeds
        return _result(_schemes())

    monkeypatch.setattr(loop, "complete_json", complete)
    session_id = await loop.run_session(
        _request(
            rounds=1,
            strategists=2,
            schemes_per_call=2,
            verify_top=1,
        ),
        tmp_path,
    )
    directory, events = _read_replay(tmp_path, session_id)
    assert events[-1].type == "session.completed"
    assert events[-1].shortlist
    records = {
        event.record.run_id: event.record
        for event in events
        if event.type == "run.completed"
    }
    site = load("tiny")

    def units(record) -> int:
        assert record.flooded_buildings is not None
        assert record.flooded_buildings == sorted(record.flooded_buildings)
        return sum(site.buildings[i]["units"] for i in record.flooded_buildings)

    # Feasible proposals: one live simulation and one duplicate with the same
    # full-precision flooded_buildings list.
    feasible_pair = [records["r01-s0-0"], records["r01-s1-0"]]
    live = next(record for record in feasible_pair if record.simulated)
    duplicate = next(record for record in feasible_pair if not record.simulated)
    assert live.metrics is not None and live.metrics.feasible
    assert live.flooded_buildings is not None
    assert units(live) == live.metrics.properties_flooded
    assert duplicate.flooded_buildings == live.flooded_buildings
    assert duplicate.metrics == live.metrics
    assert duplicate.frames_file == live.frames_file

    # Compiler-rejected proposals have no simulation and therefore no building
    # status; their duplicates inherit None.
    rejected_pair = [records["r01-s0-1"], records["r01-s1-1"]]
    original = next(
        record
        for record in rejected_pair
        if not any(d.code == "duplicate" for d in record.diagnostics)
    )
    rejected_duplicate = next(
        record
        for record in rejected_pair
        if any(d.code == "duplicate" for d in record.diagnostics)
    )
    assert not original.simulated and original.flooded_buildings is None
    assert not rejected_duplicate.simulated
    assert rejected_duplicate.flooded_buildings is None
    assert any(d.code == "too_short" for d in original.diagnostics)

    # Full-window verification records carry full-precision building status.
    full = [
        record
        for record in records.values()
        if record.window == "full" and record.simulated
    ]
    assert {record.run_id for record in full} == {
        "v-b-nothing",
        f"v-{live.run_id}",
    }
    for record in full:
        assert record.metrics is not None
        assert units(record) == record.metrics.properties_flooded

    report = verify_session(directory)
    assert report["ok"] is True, report


def test_legacy_session_without_flooded_buildings_verifies():
    adapter = TypeAdapter(SessionEvent)
    events = [
        adapter.validate_json(line)
        for line in (FIXTURE / "events.jsonl").read_bytes().splitlines()
    ]
    records = [event.record for event in events if event.type == "run.completed"]
    assert records
    assert all(record.flooded_buildings is None for record in records)
    report = verify_session(FIXTURE)
    assert report["ok"] is True, report


def test_verification_rejects_flooded_buildings_mismatch(tmp_path):
    session = tmp_path / "tiny-fixture"
    copytree(FIXTURE, session)
    rows = [
        json.loads(line)
        for line in (session / "events.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    mutated = False
    for row in rows:
        if row["type"] == "run.completed" and row["record"]["simulated"]:
            row["record"]["flooded_buildings"] = [999999]
            mutated = True
            break
    assert mutated
    (session / "events.jsonl").write_text(
        "".join(json.dumps(row, separators=(",", ":")) + "\n" for row in rows),
        encoding="utf-8",
    )
    report = verify_session(session)
    assert report["ok"] is False
    assert any(
        "flooded_buildings differ" in problem
        for item in report["details"]
        for problem in item["problems"]
    )
