import asyncio
import json
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import TypeAdapter

from breakline.ai.budget import BudgetExceeded, guard_for
from breakline.ai.clients import LlmResult
from breakline.ai.prompts import seed_for
from breakline.ai.proposer import canonical_key
from breakline.config import Settings
from breakline.contracts import (
    ArmConfig,
    Brief,
    Diagnostic,
    LlmCall,
    ProposerOutput,
    SessionEvent,
    SessionInfo,
    SessionRequest,
)
from breakline.engine.frames import decode
from breakline.engine.solver import EngineError
from breakline.session import loop
from breakline.session.store import SessionWriter


@dataclass
class Replay:
    directory: Path
    info: SessionInfo
    events: list[SessionEvent]


def read_replay(root, session_id):
    directory = root / session_id
    adapter = TypeAdapter(SessionEvent)
    events = [
        adapter.validate_json(line)
        for line in (directory / "events.jsonl").read_bytes().splitlines()
    ]
    return Replay(
        directory,
        SessionInfo.model_validate_json((directory / "session.json").read_bytes()),
        events,
    )


def request(arm_id="ultrafast", **kwargs):
    return SessionRequest(
        brief=Brief.model_validate_json(
            Path("bench/briefs/dev_tiny.json").read_bytes()
        ),
        arm=ArmConfig(arm_id=arm_id, seed=17, **kwargs),
    )


def reply(provider, model, *, crest=19, ok=True, copies=1, rationale="A wall"):
    parsed = (
        ProposerOutput.model_validate(
            {
                "schemes": [
                    {
                        "label": "East wall",
                        "rationale": rationale,
                        "elements": [
                            {
                                "kind": "wall",
                                "bank": "right",
                                "setback_m": 0,
                                "from_ch_m": 80,
                                "to_ch_m": 112,
                                "crest_m_aod": crest,
                            }
                        ],
                    }
                ]
                * copies
            }
        )
        if ok
        else None
    )
    return LlmResult(
        parsed,
        parsed.model_dump_json() if parsed else "",
        LlmCall(
            provider=provider,
            model_requested=model,
            model_served=model,
            latency_s=0.25,
            tokens_in=350,
            tokens_out=100,
            cost_usd=0,
            ok=ok,
            error=None if ok else "unavailable",
        ),
    )


@pytest.mark.asyncio
async def test_round_interleaving_duplicates_feedback_and_verification(
    tmp_path, monkeypatch
):
    settings = Settings(_env_file=None, data_dir=tmp_path / "ledger")
    monkeypatch.setattr(loop, "get_settings", lambda: settings)
    guard = guard_for(settings)
    early_run = asyncio.Event()
    original_emit = SessionWriter.emit

    def emit(writer, event):
        written = original_emit(writer, event)
        if event.type == "run.completed" and event.record.run_id == "r01-s0-0":
            early_run.set()
        return written

    seeds = {seed_for(17, r, s): (r, s) for r in (1, 2) for s in range(4)}
    prompts = {}

    async def complete(provider, model, system, user, schema, **kwargs):
        r, s = seeds[kwargs["seed"]]
        prompts[r, s] = (system, user)
        assert schema is ProposerOutput and kwargs["max_tokens"] == 3000
        assert kwargs["temperature"] == 0.8 and kwargs["session_id"]
        if (r, s) == (1, 0):
            # The provider wrapper reconciles every paid attempt, including a
            # rejected attempt that isn't represented by the final LlmCall.
            guard.record(provider, 0.001, session_id=kwargs["session_id"])
            guard.record(provider, 0.002, session_id=kwargs["session_id"])
        if r == 1 and s != 0:
            await asyncio.wait_for(early_run.wait(), timeout=5)
        if s > 1:
            return reply(provider, model, ok=False)
        if r == 1:
            return reply(provider, model, copies=2 if s == 0 else 1)
        return reply(provider, model, rationale="Compared r01-s0-0 to r01-s1-0")

    monkeypatch.setattr(loop, "complete_json", complete)
    monkeypatch.setattr(SessionWriter, "emit", emit)
    session_id = await loop.run_session(request(rounds=2), tmp_path)
    replay = read_replay(tmp_path, session_id)
    events = replay.events
    assert replay.info.status == "completed", events[-1]
    assert replay.info.arm.feedback and replay.info.arm.escalation
    assert [e.seq for e in events] == list(range(len(events)))
    assert [e.t for e in events] == sorted(e.t for e in events)
    assert events[0].type == "session.started"
    assert events[1].record.run_id == "b-nothing"
    assert not any(e.type == "escalated" for e in events)
    assert len(prompts) == 8

    runs = {}
    available = set()
    for r in (1, 2):
        start = next(
            e.seq for e in events if e.type == "round.started" and e.round == r
        )
        end = next(
            e.seq for e in events if e.type == "round.completed" and e.round == r
        )
        proposals = set()
        completed = set()
        strategists = set()
        for event in events[start + 1 : end]:
            assert event.round == r
            if event.type == "proposals.received":
                strategists.add(event.strategist)
                proposals.update(s.scheme_id for s in event.schemes)
            else:
                assert event.type == "run.completed"
                record = event.record
                assert record.run_id in proposals - completed
                completed.add(record.run_id)
                runs[record.run_id] = record
        assert proposals == completed
        assert strategists == {"direct", "setback", "targeted", "explorer"}
        available.update(completed)
    assert available == {"r01-s0-0", "r01-s0-1", "r01-s1-0", "r02-s0-0", "r02-s1-0"}
    original = runs["r01-s0-0"]
    assert original.simulated and original.frames_file
    for run_id in available - {original.run_id}:
        duplicate = runs[run_id]
        assert not duplicate.simulated and duplicate.sim_wall_s is None
        assert (
            duplicate.metrics == original.metrics
            and duplicate.frames_file == original.frames_file
        )
        (diagnostic,) = duplicate.diagnostics
        assert (
            diagnostic.code,
            diagnostic.severity,
            diagnostic.source,
            diagnostic.message,
        ) == (
            "duplicate",
            "info",
            "session",
            "Duplicate of r01-s0-0",
        )
    for s in range(4):
        assert "HISTORY" not in prompts[1, s][1]
    assert '"id":"r01-s0-0"' in prompts[2, 0][1].split("YOUR LAST ROUND:")[1]
    assert '"id":"r01-s1-0"' in prompts[2, 1][1].split("YOUR LAST ROUND:")[1]
    assert runs["r02-s0-0"].scheme.origin.parent_ids == ["r01-s0-0"]
    assert runs["r02-s1-0"].scheme.origin.parent_ids == ["r01-s0-0", "r01-s1-0"]

    verification = next(e for e in events if e.type == "verification.started")
    assert original.metrics.feasible and original.metrics.score == pytest.approx(-0.23)
    assert verification.run_ids == ["v-b-nothing", "v-r01-s0-0"]
    assert events[verification.seq + 1].record.run_id == "v-b-nothing"
    for event in events[verification.seq + 1 : -1]:
        assert event.type == "run.completed" and event.round is None
        assert event.record.window == "full"
        header, *_ = decode((replay.directory / event.record.frames_file).read_bytes())
        assert header.n_frames == 48
    terminal = events[-1]
    assert terminal.type == "session.completed" and not terminal.cancelled
    assert terminal.shortlist == ["v-r01-s0-0"]
    assert terminal.totals.runs == 8
    assert terminal.totals.rounds == 2 and terminal.totals.llm_calls == 8
    assert terminal.totals.cost_usd == {"fireworks": pytest.approx(0.003)}


@pytest.mark.asyncio
async def test_reversing_strategist_completion_preserves_duplicates_and_requests(
    tmp_path, monkeypatch
):
    real_evaluate = loop.evaluate_schemes
    event_loop = asyncio.get_running_loop()
    seeds = {seed_for(17, r, s): (r, s) for r in (1, 2) for s in range(4)}

    async def run(order):
        early_finished = asyncio.Event()
        turn = [asyncio.Event() for _ in order]
        turn[0].set()
        positions = {index: position for position, index in enumerate(order)}
        first_duplicate, second_duplicate = [
            index for index in order if index in (0, 1)
        ]
        prompts = {}
        screen_evaluations = []

        def evaluate(site, brief, event, window, schemes, base, **kwargs):
            for record, data in real_evaluate(
                site, brief, event, window, schemes, base, **kwargs
            ):
                if window == "screen":
                    screen_evaluations.append(record.run_id)
                    if record.run_id == f"r01-s{first_duplicate}-0":
                        event_loop.call_soon_threadsafe(early_finished.set)
                # Force a score tie to exercise canonical ordering at both
                # screening and verification, while still running real simulations.
                if record.metrics is not None:
                    record.metrics.score = 0.25
                yield record, data

        async def complete(provider, model, system, user, schema, **kwargs):
            r, s = seeds[kwargs["seed"]]
            if r == 2:
                prompts[s] = (system, user)
                return reply(provider, model, ok=False)
            pos = positions[s]
            await asyncio.wait_for(turn[pos].wait(), timeout=10)
            if s == second_duplicate:
                # Evaluation of the first equivalent proposal must already have
                # finished, even if that proposal has a higher strategist index.
                await asyncio.wait_for(early_finished.wait(), timeout=10)
            if pos < 3:
                turn[pos + 1].set()
            if s == 3:
                return reply(provider, model, ok=False)
            result = reply(provider, model)
            if s in (0, 1):
                (scheme,) = result.parsed.schemes
                other = scheme.elements[0].model_copy(
                    update={"from_ch_m": 144, "to_ch_m": 176}
                )
                scheme.elements.append(other)
                if s == 1:
                    scheme.elements.reverse()
                    scheme.label = "Same walls, reversed"
                result.raw_text = result.parsed.model_dump_json()
            return result

        monkeypatch.setattr(loop, "evaluate_schemes", evaluate)
        monkeypatch.setattr(loop, "complete_json", complete)
        req = request(rounds=2)
        req.brief.budget_gbp = 4_000_000  # two walls cost more than the dev brief cap
        session_id = await loop.run_session(req, tmp_path)
        replay = read_replay(tmp_path, session_id)
        assert replay.info.status == "completed", replay.events[-1]
        proposals = [
            e for e in replay.events if e.type == "proposals.received" and e.round == 1
        ]
        names = ["direct", "setback", "targeted", "explorer"]
        assert [e.strategist for e in proposals] == [names[i] for i in order]
        assert sorted(screen_evaluations) == [f"r01-s{first_duplicate}-0", "r01-s2-0"]
        assert len(prompts) == 4
        return replay, prompts

    forward, forward_prompts = await run([0, 1, 2, 3])
    reverse, reverse_prompts = await run([3, 2, 1, 0])
    assert forward_prompts == reverse_prompts
    ranked_keys = []
    for replay, live_index in ((forward, 0), (reverse, 1)):
        runs = {e.record.run_id: e for e in replay.events if e.type == "run.completed"}
        owner = runs[f"r01-s{live_index}-0"].record
        duplicate = runs[f"r01-s{1 - live_index}-0"].record
        other = runs["r01-s2-0"].record
        assert owner.simulated and owner.metrics.feasible
        assert other.simulated and other.metrics.feasible
        assert owner.frames_file == f"runs/{owner.run_id}.blf.gz"
        assert not duplicate.simulated and duplicate.frames_file == owner.frames_file
        assert duplicate.metrics == owner.metrics
        assert duplicate.diagnostics[0].message == f"Duplicate of {owner.run_id}"
        for proposal in [e for e in replay.events if e.type == "proposals.received"]:
            for scheme in proposal.schemes:
                assert runs[scheme.scheme_id].seq > proposal.seq
                assert runs[scheme.scheme_id].record.scheme == scheme
        verification = next(
            e for e in replay.events if e.type == "verification.started"
        )
        # The two-wall key sorts first (first canonical chainage 144 vs 80).
        expected_ids = [f"v-{owner.run_id}", "v-r01-s2-0"]
        assert verification.run_ids == ["v-b-nothing", *expected_ids]
        assert replay.events[-1].shortlist == expected_ids
        ranked_keys.append(
            [canonical_key(runs[run_id].record.scheme) for run_id in expected_ids]
        )
        assert [
            e.best_run_id for e in replay.events if e.type == "round.completed"
        ] == [owner.run_id] * 2
    assert ranked_keys[0] == ranked_keys[1]


@pytest.mark.asyncio
async def test_unique_fast_run_published_while_earlier_strategist_is_blocked(
    tmp_path, monkeypatch
):
    release = asyncio.Event()
    published = asyncio.Event()
    original_emit = SessionWriter.emit

    def emit(writer, event):
        written = original_emit(writer, event)
        if event.type == "run.completed" and event.record.run_id == "r01-s1-0":
            published.set()
        return written

    async def complete(provider, model, *args, seed, **kwargs):
        if seed == seed_for(17, 1, 0):
            await release.wait()
            return reply(provider, model, crest=18.9)
        if seed == seed_for(17, 1, 1):
            return reply(provider, model)
        return reply(provider, model, ok=False)

    monkeypatch.setattr(SessionWriter, "emit", emit)
    monkeypatch.setattr(loop, "complete_json", complete)
    session = asyncio.create_task(
        loop.run_session(request(rounds=1, verify_top=0), tmp_path)
    )
    try:
        await asyncio.wait_for(published.wait(), timeout=5)
    finally:
        release.set()
        session_id = await session
    replay = read_replay(tmp_path, session_id)
    assert replay.info.status == "completed"
    fast = next(
        e
        for e in replay.events
        if e.type == "run.completed" and e.record.run_id == "r01-s1-0"
    )
    slow = next(
        e
        for e in replay.events
        if e.type == "proposals.received" and e.strategist == "direct"
    )
    assert fast.record.simulated and fast.seq < slow.seq


@pytest.mark.asyncio
@pytest.mark.parametrize("cancel", [False, True])
async def test_failed_strategists_finish_empty_round_and_cancel_between_rounds(
    tmp_path, monkeypatch, cancel
):
    calls = []

    async def complete(provider, model, system, user, schema, **kwargs):
        calls.append(user)
        if len(calls) % 2:
            raise RuntimeError("fake transport exception")
        return reply(provider, model, ok=False)

    monkeypatch.setattr(loop, "complete_json", complete)
    session_id = await loop.run_session(
        request("oneshot", rounds=2), tmp_path, cancelled=lambda: cancel and bool(calls)
    )
    replay = read_replay(tmp_path, session_id)
    assert replay.info.status == ("cancelled" if cancel else "completed")
    assert len(calls) == (4 if cancel else 8)
    assert all("HISTORY" not in user for user in calls)
    events = replay.events
    for e in events:
        if e.type == "proposals.received":
            assert e.call.ok is False and e.schemes == []
        if e.type == "round.completed":
            assert e.best_run_id is e.best_score is None
    ids = [e.record.run_id for e in events if e.type == "run.completed"]
    assert ids == (["b-nothing"] if cancel else ["b-nothing", "v-b-nothing"])
    terminal = events[-1]
    assert terminal.type == "session.completed" and terminal.cancelled == cancel
    assert terminal.totals.runs == len(ids) and terminal.shortlist == []


@pytest.mark.asyncio
async def test_budget_failure_drains_in_flight_call_without_retry(
    tmp_path, monkeypatch
):
    settings = Settings(_env_file=None, data_dir=tmp_path, daily_usd=1)
    monkeypatch.setattr(loop, "get_settings", lambda: settings)
    guard = guard_for(settings)
    attempted = []
    stopped = asyncio.Event()
    retry_blocked = asyncio.Event()
    set_limit = guard.set_session_limit

    def capture_stop(session_id, limit):
        set_limit(session_id, limit)
        if limit == 0:
            stopped.set()

    monkeypatch.setattr(guard, "set_session_limit", capture_stop)

    async def complete(
        provider, model, system, user, schema, *, session_id, max_tokens, **_
    ):
        reservation = guard.reserve(
            provider,
            model,
            system=system,
            user=user,
            max_tokens=max_tokens,
            session_id=session_id,
        )
        attempted.append(reservation)
        try:
            await asyncio.wait_for(stopped.wait(), timeout=5)
        finally:
            guard.reconcile(reservation, actual_usd=0.002)
        with pytest.raises(BudgetExceeded):
            guard.reserve(
                provider,
                model,
                system=system,
                user=user,
                max_tokens=max_tokens,
                session_id=session_id,
            )
        retry_blocked.set()
        return reply(provider, model, ok=False)

    monkeypatch.setattr(loop, "complete_json", complete)
    session_id = await loop.run_session(
        request(rounds=2, max_session_usd=0.008), tmp_path
    )
    replay = read_replay(tmp_path, session_id)
    assert len(attempted) == 1 and retry_blocked.is_set()
    assert guard.session_spend(session_id) == pytest.approx(0.002)
    assert guard.session_reserved(session_id) == 0
    assert replay.info.status == "failed"
    assert replay.events[-1].type == "session.failed"
    assert "session budget exceeded" in replay.events[-1].error
    assert not any(
        e.type in {"verification.started", "round.completed"} for e in replay.events
    )


@pytest.mark.asyncio
async def test_engine_failure_is_terminal(tmp_path, monkeypatch):
    async def complete(provider, model, *args, **kwargs):
        return reply(provider, model)

    def crash(*args, **kwargs):
        raise EngineError("simulated engine crash for test")

    monkeypatch.setattr(loop, "complete_json", complete)
    monkeypatch.setattr(loop, "evaluate_schemes", crash)
    session_id = await loop.run_session(request(rounds=2), tmp_path)
    replay = read_replay(tmp_path, session_id)
    assert replay.info.status == "failed"
    assert replay.events[-1].type == "session.failed"
    assert replay.events[-1].error == "simulated engine crash for test"
    assert not any(
        e.type in {"verification.started", "round.completed"} for e in replay.events
    )


@pytest.mark.asyncio
async def test_cancel_after_successful_round_keeps_screen_shortlist(
    tmp_path, monkeypatch
):
    called = []

    async def complete(provider, model, *args, **kwargs):
        called.append(kwargs["seed"])
        return reply(provider, model)

    monkeypatch.setattr(loop, "complete_json", complete)
    session_id = await loop.run_session(
        request(rounds=2), tmp_path, cancelled=lambda: bool(called)
    )
    replay = read_replay(tmp_path, session_id)
    assert len(called) == 4
    assert replay.info.status == "cancelled"
    assert not any(e.type == "verification.started" for e in replay.events)
    assert replay.events[-1].shortlist == ["r01-s0-0"]


@pytest.mark.parametrize(
    "name,event,budget,uplift,areas,newly_flooded",
    [
        (
            "dev_bewdley",
            "oct1998",
            15e6,
            0,
            ["beales_corner", "severnside_north", "severnside_south"],
            0,
        ),
        (
            "B1",
            "nov2000",
            15e6,
            0,
            ["beales_corner", "severnside_north", "severnside_south"],
            0,
        ),
        (
            "B2",
            "oct1998",
            20e6,
            30,
            ["beales_corner", "severnside_north", "severnside_south", "load_street"],
            0,
        ),
        ("B3", "feb2020", 8e6, 0, ["beales_corner", "load_street"], 2),
    ],
)
def test_bewdley_briefs(name, event, budget, uplift, areas, newly_flooded):
    assert Brief.model_validate(
        json.loads(Path(f"bench/briefs/{name}.json").read_bytes())
    ) == Brief(
        site_id="bewdley",
        event_id=event,
        budget_gbp=budget,
        climate_uplift_pct=uplift,
        priority_areas=areas,
        max_new_flooded_properties=newly_flooded,
        max_downstream_rise_m=0.05,
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "rounds, cancel_at, escalation, failing, expected",
    [
        (7, None, True, {"targeted"}, [(2, "targeted"), (5, "targeted")]),
        (
            7,
            None,
            True,
            {"direct", "setback", "targeted"},
            [(2, "direct"), (2, "setback")],
        ),
        (2, None, True, {"targeted"}, []),
        (4, 2, True, {"targeted"}, []),
        (4, None, False, {"targeted"}, []),
    ],
)
async def test_escalation_schedule(
    tmp_path, monkeypatch, rounds, cancel_at, escalation, failing, expected
):
    settings = Settings(_env_file=None, data_dir=tmp_path / "ledger")
    monkeypatch.setattr(loop, "get_settings", lambda: settings)
    guard = guard_for(settings)
    calls = {}
    finished_round = 0
    original_emit = SessionWriter.emit

    def emit(writer, event):
        nonlocal finished_round
        written = original_emit(writer, event)
        if event.type == "round.completed":
            finished_round = event.round
        return written

    async def complete(provider, model, system, user, schema, **kwargs):
        strategist = user.split("STRATEGIST: ")[1].splitlines()[0]
        round_number = finished_round + 1
        calls[round_number, strategist] = (provider, model)
        if provider == "anthropic":
            assert kwargs["seed"] is None and kwargs["max_tokens"] == 1600
        # Account for a second billed attempt not included in the final LlmCall.
        for usd in (0.001, 0.002):
            guard.record(provider, usd, session_id=kwargs["session_id"])
        if strategist not in failing:
            return reply(provider, model, ok=False)
        return reply(provider, model, crest=25, copies=2)

    monkeypatch.setattr(SessionWriter, "emit", emit)
    monkeypatch.setattr(loop, "complete_json", complete)
    session_id = await loop.run_session(
        request(rounds=rounds, escalation=escalation, schemes_per_call=2),
        tmp_path,
        cancelled=lambda: finished_round == cancel_at,
    )
    replay = read_replay(tmp_path, session_id)
    events = replay.events
    escalations = [e for e in events if e.type == "escalated"]
    assert [(e.round, e.strategist) for e in escalations] == expected
    assert {
        slot for slot, (provider, _) in calls.items() if provider == "anthropic"
    } == {(r + 1, strategist) for r, strategist in expected}
    for e in escalations:
        assert "2 rounds without improvement" in e.reason
        assert "2 of 2" in e.reason
        assert e.model == "claude-opus-5-5"
        assert calls[e.round + 1, e.strategist] == ("anthropic", e.model)
        assert (
            next(
                x.seq
                for x in events
                if x.type == "round.completed" and x.round == e.round
            )
            < e.seq
        )
        assert e.seq < next(
            x.seq
            for x in events
            if x.type == "round.started" and x.round == e.round + 1
        )
    assert any(
        e.type == "run.completed"
        and any(d.severity == "critical" for d in e.record.diagnostics)
        for e in events
    )
    for number in range(1, (cancel_at or rounds) + 1):
        completed = next(
            e for e in events if e.type == "round.completed" and e.round == number
        )
        proposals = {
            s.scheme_id: e.seq
            for e in events
            if e.type == "proposals.received" and e.round == number
            for s in e.schemes
        }
        runs = [e for e in events if e.type == "run.completed" and e.round == number]
        assert sorted(e.record.run_id for e in runs) == sorted(proposals)
        assert all(proposals[e.record.run_id] < e.seq < completed.seq for e in runs)
    terminal = events[-1]
    assert terminal.type == "session.completed"
    assert terminal.cancelled == (cancel_at is not None)
    assert terminal.shortlist == []
    verifications = [e.run_ids for e in events if e.type == "verification.started"]
    assert verifications == ([] if cancel_at is not None else [["v-b-nothing"]])
    assert terminal.totals.cost_usd == {
        "fireworks": pytest.approx(0.003 * (len(calls) - len(expected))),
        **({"anthropic": pytest.approx(0.003 * len(expected))} if expected else {}),
    }


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "protected, damage, critical, copies, expected",
    [
        (0, 10_000, False, 2, True),  # Damage avoidance does not prevent no benefit.
        (1, -100, False, 2, False),  # Protecting a property is a benefit.
        (0, 0, True, 1, False),  # A critical no-benefit scheme counts only once.
    ],
)
async def test_escalation_no_benefit(
    tmp_path, monkeypatch, protected, damage, critical, copies, expected
):
    monkeypatch.setattr(
        loop, "get_settings", lambda: Settings(_env_file=None, data_dir=tmp_path)
    )
    original = loop.evaluate_schemes

    def evaluate(*args, **kwargs):
        for record, data in original(*args, **kwargs):
            assert record.metrics is not None and record.metrics.feasible
            metrics = record.metrics.model_copy(
                update={
                    "properties_protected": protected,
                    "damage_avoided_gbp": damage,
                    "feasible": not critical,
                }
            )
            diagnostic = Diagnostic(
                code="over_budget",
                severity="critical",
                source="impacts",
                message="Over budget",
            )
            yield (
                record.model_copy(
                    update={
                        "metrics": metrics,
                        "diagnostics": [diagnostic] if critical else [],
                    }
                ),
                data,
            )

    async def complete(provider, model, *args, **kwargs):
        return reply(provider, model, copies=copies)

    monkeypatch.setattr(loop, "complete_json", complete)
    monkeypatch.setattr(loop, "evaluate_schemes", evaluate)
    session_id = await loop.run_session(
        request(rounds=4, strategists=1, schemes_per_call=2), tmp_path
    )
    events = read_replay(tmp_path, session_id).events
    assert events[-1].type == "session.completed"
    assert [e.round for e in events if e.type == "escalated"] == (
        [3] if expected else []
    )


@pytest.mark.asyncio
async def test_escalation_preserves_opus_best_and_shortlist_uses_full_scores(
    tmp_path, monkeypatch
):
    settings = Settings(_env_file=None, data_dir=tmp_path)
    monkeypatch.setattr(loop, "get_settings", lambda: settings)
    evaluate_schemes = loop.evaluate_schemes
    round_number = 0
    # R1 establishes a best; R2–R3 qualify; Opus improves it in R4.
    # R5 would improve the pre-Opus best, but not the true historical best.
    screen_scores = {1: 1, 2: 1, 3: 1, 4: 3, 5: 2.2, 6: 2.1, 7: 2}
    full_scores = {4: 0.5, 5: 0.9}

    async def complete(provider, model, *args, **kwargs):
        nonlocal round_number
        round_number += 1
        # Distinct canonical geometry per round; both proposals receive the same result.
        return reply(provider, model, copies=2, crest=18.9 + round_number / 10)

    def evaluate(*args, **kwargs):
        for record, data in evaluate_schemes(*args, **kwargs):
            assert record.metrics is not None and record.metrics.feasible
            proposal_round = int(record.run_id[1:3])
            metrics = record.metrics.model_copy(
                update={
                    "score": (
                        screen_scores if record.window == "screen" else full_scores
                    )[proposal_round],
                    "properties_protected": 0,
                }
            )
            yield record.model_copy(update={"metrics": metrics}), data

    monkeypatch.setattr(loop, "complete_json", complete)
    monkeypatch.setattr(loop, "evaluate_schemes", evaluate)
    session_id = await loop.run_session(
        request(rounds=7, strategists=1, schemes_per_call=2, verify_top=2), tmp_path
    )
    events = read_replay(tmp_path, session_id).events
    assert events[-1].type == "session.completed", events[-1]
    assert [e.round for e in events if e.type == "escalated"] == [3, 6]
    assert [
        e.round
        for e in events
        if e.type == "proposals.received" and e.call.provider == "anthropic"
    ] == [4, 7]
    assert next(e.run_ids for e in events if e.type == "verification.started") == [
        "v-b-nothing",
        "v-r04-s0-0",
        "v-r05-s0-0",
    ]
    assert events[-1].shortlist == ["v-r05-s0-0", "v-r04-s0-0"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "mode",
    [
        "success",
        "provider-failure",
        "too-long",
        "headless",
        "disabled",
        "cancelled",
        "empty",
        "missing-key",
    ],
)
async def test_optional_nexus_memo_uses_verified_shortlist(tmp_path, monkeypatch, mode):
    from breakline.ai import nexus

    settings = Settings(
        _env_file=None,
        data_dir=tmp_path / "ledger",
        nexus_api_key="fake-nexus",
        anthropic_api_key=None if mode == "missing-key" else "fake-anthropic",
        enable_nexus_memo=mode != "disabled",
    )
    monkeypatch.setattr(loop, "get_settings", lambda: settings)
    fixture = read_replay(Path("tests/fixtures/sessions"), "tiny-fixture")
    records = {
        e.record.run_id: e.record for e in fixture.events if e.type == "run.completed"
    }
    verified = records["v-west-wall"]

    async def fake_baseline(session, window):
        record = records["b-nothing" if window == "screen" else "v-b-nothing"]
        session._emit_run(record.model_copy(update={"frames_file": None}), None)

    async def fake_evaluate(_session, _scheme, _base, window):
        record = records["west-wall"] if window == "screen" else verified
        return record.model_copy(update={"frames_file": None}), None

    monkeypatch.setattr(loop._Session, "_baseline", fake_baseline)
    monkeypatch.setattr(loop._Session, "_evaluate", fake_evaluate)
    monkeypatch.setattr(
        loop,
        "build_prompt",
        lambda **_: SimpleNamespace(system="", user="", history_ids=set()),
    )
    proposer_calls = []
    memo_payloads = []
    should_call = mode in {"success", "provider-failure", "too-long"}

    async def propose(provider, model, *args, **kwargs):
        proposer_calls.append(provider)
        return reply(provider, model, ok=mode != "empty")

    async def complete(provider, model, system, user, schema, **kwargs):
        assert should_call, "unexpected Nexus memo call"
        assert (provider, model) == ("nexus", "auto")
        assert '"memo"' in system and "screening" in system
        assert "Respond only with JSON matching the schema" in system
        assert "Respond only with JSON matching the schema" in user
        assert kwargs["extra_headers"] == {"x-anthropic-api-key": "fake-anthropic"}
        assert "fake-anthropic" not in system + user
        memo_payloads.append((kwargs["session_id"], json.loads(user.split("\n", 1)[1])))
        parsed = (
            None
            if mode == "provider-failure"
            else schema(
                memo="word " * 250
                if mode == "too-long"
                else "The shortlist is ready for review."
            )
        )
        return LlmResult(
            parsed,
            "",
            LlmCall(
                provider="nexus",
                model_requested="auto",
                model_served="test-model",
                latency_s=0.5,
                tokens_in=11,
                tokens_out=7,
                cost_usd=0,
                ok=parsed is not None,
            ),
        )

    monkeypatch.setattr(loop, "complete_json", propose)
    monkeypatch.setattr(nexus, "complete_json", complete)
    session_id = await loop.run_session(
        request(rounds=1, strategists=1, schemes_per_call=1, verify_top=1),
        tmp_path,
        allow_memo=mode != "headless",
        cancelled=lambda: mode == "cancelled" and bool(proposer_calls),
    )
    events = read_replay(tmp_path, session_id).events
    terminal = events[-1]
    assert terminal.type == "session.completed", terminal
    assert terminal.cancelled == (mode == "cancelled")
    assert len(memo_payloads) == int(should_call)
    assert terminal.totals.llm_calls == 1 + int(should_call)
    assert terminal.totals.tokens_in == 350 + (11 if should_call else 0)
    if should_call:
        assert terminal.shortlist == ["v-r01-s0-0"]
        assert memo_payloads == [
            (
                session_id,
                [
                    {
                        "run_id": "v-r01-s0-0",
                        "window": "full",
                        "simulated": True,
                        "metrics": verified.metrics.model_dump(mode="json"),
                        "diagnostics": [
                            d.model_dump(mode="json") for d in verified.diagnostics
                        ],
                    }
                ],
            )
        ]
        assert terminal.totals.cost_usd == {"fireworks": 0.0, "nexus": 0.0}
    if mode == "success":
        assert terminal.memo == (
            "The shortlist is ready for review.\n\n"
            "These are screening results, not a design or a guarantee of flood protection."
        )
        assert len(terminal.memo.split()) <= 250
    else:
        assert terminal.memo is None
