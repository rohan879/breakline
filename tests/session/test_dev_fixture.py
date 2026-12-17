from pathlib import Path

from pydantic import TypeAdapter

from breakline.contracts import Brief, SessionEvent, SessionInfo
from breakline.engine import frames
from scripts.make_dev_fixture import BRIEF_PATH, FIXTURE_ROOT, make_fixture


def test_dev_tiny_brief():
    assert Brief.model_validate_json(BRIEF_PATH.read_bytes()) == Brief(
        site_id="tiny", event_id="synth", budget_gbp=2_000_000, priority_areas=["east"]
    )


def _assert_replay(session: Path):
    adapter = TypeAdapter(SessionEvent)
    events = [
        adapter.validate_json(line)
        for line in (session / "events.jsonl").read_bytes().splitlines()
    ]
    assert [e.seq for e in events] == list(range(len(events)))
    assert [e.t for e in events] == sorted(e.t for e in events)
    assert events[0].t >= 0
    assert events[0].type == "session.started"
    info = SessionInfo.model_validate_json((session / "session.json").read_bytes())
    assert events[0].session.status == "running"
    assert info == events[0].session.model_copy(update={"status": "completed"})
    assert info.session_id == "tiny-fixture"
    assert info.arm.arm_id == "fixture" and info.arm.max_session_usd == 0

    baseline = events[1]
    assert baseline.type == "run.completed" and baseline.round is None
    assert (baseline.record.run_id, baseline.record.window) == ("b-nothing", "screen")
    assert events[2].type == "round.started" and events[2].round == 1
    proposed = {}
    screen = {}
    round_end = next(e for e in events if e.type == "round.completed")
    assert round_end.round == 1
    for event in events[3 : round_end.seq]:
        assert event.round == 1
        if event.type == "proposals.received":
            assert event.call is None and event.strategist == "fixture"
            for scheme in event.schemes:
                assert scheme.origin.kind == "reference"
                assert scheme.scheme_id not in proposed
                proposed[scheme.scheme_id] = scheme
        else:
            assert event.type == "run.completed"
            record = event.record
            assert record.scheme == proposed[record.scheme.scheme_id]
            assert record.scheme.scheme_id not in screen
            assert record.window == "screen"
            screen[record.scheme.scheme_id] = record
    assert len(proposed) == 4 and screen.keys() == proposed.keys()
    (failed,) = [record for record in screen.values() if not record.simulated]
    assert any(d.code == "outside_domain" for d in failed.diagnostics)
    best = max(
        (
            record
            for record in screen.values()
            if record.metrics and record.metrics.feasible
        ),
        key=lambda record: record.metrics.score,
    )
    assert round_end.best_run_id == best.run_id
    assert round_end.best_score == best.metrics.score

    verification = events[round_end.seq + 1]
    assert verification.type == "verification.started"
    assert verification.run_ids == ["v-b-nothing", f"v-{best.run_id}"]
    verified = events[verification.seq + 1 : -1]
    assert [e.type for e in verified] == ["run.completed", "run.completed"]
    assert [e.record.run_id for e in verified] == verification.run_ids
    assert all(e.round is None and e.record.window == "full" for e in verified)
    assert verified[1].record.scheme == best.scheme
    terminal = events[-1]
    assert terminal.type == "session.completed" and not terminal.cancelled
    assert terminal.shortlist == [f"v-{best.run_id}"]
    assert terminal.totals.runs == 7 and terminal.totals.rounds == 1
    assert (
        terminal.totals.llm_calls
        == terminal.totals.tokens_in
        == terminal.totals.tokens_out
        == 0
    )
    assert terminal.totals.cost_usd == {}

    for event in events:
        if event.type != "run.completed":
            continue
        record = event.record
        if not record.simulated:
            assert record.metrics is None and record.frames_file is None
            assert not (session / "runs" / f"{record.run_id}.blf.gz").exists()
            continue
        assert record.metrics is not None
        assert record.frames_file == f"runs/{record.run_id}.blf.gz"
        header, _, _, footprint = frames.decode(
            (session / record.frames_file).read_bytes()
        )
        assert (header.rows, header.cols, header.dx) == (40, 60, 8)
        assert header.n_frames == (12 if record.window == "screen" else 48)
        if record.scheme.scheme_id == "b-nothing":
            assert not footprint.any()
            assert record.metrics.damage_avoided_gbp == record.metrics.score == 0
        else:
            assert footprint.any()


def test_generated_fixture(tmp_path):
    _assert_replay(make_fixture(tmp_path))


def test_checked_in_fixture():
    _assert_replay(FIXTURE_ROOT / "tiny-fixture")
