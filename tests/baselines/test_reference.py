"""Tests for the nothing and EA baselines (IMPACTS §6)."""

from __future__ import annotations

from pathlib import Path

from pydantic import TypeAdapter
from typer.testing import CliRunner

from breakline.baselines import reference
from breakline.cli import app
from breakline.config import get_settings
from breakline.contracts import Brief, SessionEvent, SessionInfo
from breakline.engine import frames
from breakline.sites.sitepack import load

EVENT = TypeAdapter(SessionEvent)
ROOT = Path(__file__).resolve().parents[2]
TINY_BRIEF = Brief.model_validate_json(
    (ROOT / "bench" / "briefs" / "dev_tiny.json").read_bytes()
)


def _read(path: Path) -> tuple[list[SessionEvent], SessionInfo]:
    events = [
        EVENT.validate_json(line)
        for line in (path / "events.jsonl").read_bytes().splitlines()
    ]
    info = SessionInfo.model_validate_json((path / "session.json").read_bytes())
    return events, info


def _check_log(path: Path, events: list[SessionEvent]) -> None:
    assert [e.seq for e in events] == list(range(len(events)))
    assert [e.t for e in events] == sorted(e.t for e in events)
    assert events[0].t >= 0
    assert events[0].type == "session.started"
    for event in events:
        if event.type == "run.completed" and event.record.frames_file:
            data = (path / event.record.frames_file).read_bytes()
            header, *_ = frames.decode(data)
            assert header.n_frames == len(header.frame_times_s) > 0


def test_nothing_session_on_tiny(tmp_path: Path) -> None:
    site = load("tiny")
    event = site.events["synth"]
    path = reference.run_nothing(site, TINY_BRIEF, event, tmp_path)

    events, info = _read(path)
    assert [e.type for e in events] == [
        "session.started",
        "run.completed",
        "verification.started",
        "run.completed",
        "session.completed",
    ]
    _check_log(path, events)
    assert info.session_id.startswith("tiny-nothing-")
    assert info.status == "completed"
    assert info.arm.arm_id == "nothing"
    assert info.arm.provider == "none"
    assert info.arm.max_session_usd == 0
    assert info.arm.rounds == 0
    assert info == events[0].session.model_copy(update={"status": "completed"})

    screen = events[1]
    assert screen.type == "run.completed" and screen.round is None
    assert (screen.record.run_id, screen.record.window) == ("b-nothing", "screen")
    assert screen.record.simulated
    assert screen.record.metrics is not None
    assert screen.record.metrics.properties_flooded > 0
    assert screen.record.metrics.properties_protected == 0
    assert screen.record.metrics.properties_newly_flooded == 0
    assert screen.record.metrics.damage_avoided_gbp == 0

    started = events[2]
    assert started.type == "verification.started"
    assert started.run_ids == ["v-b-nothing"]
    full = events[3]
    assert full.type == "run.completed" and full.round is None
    assert (full.record.run_id, full.record.window) == ("v-b-nothing", "full")
    assert full.record.metrics is not None
    assert full.record.metrics.properties_protected == 0
    assert full.record.metrics.properties_newly_flooded == 0
    assert full.record.metrics.damage_avoided_gbp == 0

    done = events[4]
    assert done.type == "session.completed"
    assert done.shortlist == []
    assert not done.cancelled
    assert done.totals.runs == 2 and done.totals.rounds == 0
    assert done.totals.llm_calls == 0 and done.totals.cost_usd == {}


def test_ea_scheme_matches_pack() -> None:
    tiny = load("tiny")
    assert reference.ea_scheme(tiny).polyline_elements == []

    site = load("bewdley")
    scheme = reference.ea_scheme(site)
    assets = {str(asset["asset_id"]): asset for asset in site.defences_ea}
    assert len(site.defences_ea) == 17
    assert len(scheme.polyline_elements) == 17
    for element in scheme.polyline_elements:
        assert element.source == "ea_asset"
        assert element.ref in assets
        asset = assets[element.ref]
        assert element.kind == asset["kind"]
        assert element.crest_m_aod == asset["crest_m_aod"]
        coords = list(asset["geometry"].geoms[0].coords)
        assert element.coords == [(float(x), float(y)) for x, y in coords]


def test_ea_before_keeps_assets_built_earlier() -> None:
    site = load("bewdley")
    before_2010 = reference.ea_scheme(site, before=2010)
    assert sorted(e.ref for e in before_2010.polyline_elements) == sorted(
        ["164677", "492599", "77860", "78462", "96560", "96561"]
    )
    built = {str(a["asset_id"]): a["built"] for a in site.defences_ea}
    assert all(int(built[e.ref]) < 2010 for e in before_2010.polyline_elements)

    before_2006 = reference.ea_scheme(site, before=2006)
    assert [e.ref for e in before_2006.polyline_elements] == ["77860"]


def test_ea_session_on_tiny(tmp_path: Path) -> None:
    site = load("tiny")
    event = site.events["synth"]
    path = reference.run_ea(site, TINY_BRIEF, event, tmp_path)

    events, info = _read(path)
    assert [e.type for e in events] == [
        "session.started",
        "run.completed",
        "round.started",
        "proposals.received",
        "run.completed",
        "round.completed",
        "verification.started",
        "run.completed",
        "run.completed",
        "session.completed",
    ]
    _check_log(path, events)
    assert info.arm.arm_id == "ea" and info.arm.rounds == 1
    assert info.status == "completed"

    proposals = events[3]
    assert proposals.type == "proposals.received"
    assert proposals.round == 1 and proposals.strategist == "ea"
    assert proposals.call is None
    assert [s.scheme_id for s in proposals.schemes] == ["b-ea"]
    assert proposals.schemes[0].polyline_elements == []

    run = events[4]
    assert run.type == "run.completed" and run.round == 1
    assert run.record.run_id == "b-ea" and run.record.window == "screen"
    assert run.record.simulated and run.record.metrics is not None
    assert run.record.metrics.feasible

    round_done = events[5]
    assert round_done.type == "round.completed"
    assert round_done.round == 1
    assert round_done.best_run_id == "b-ea"
    assert round_done.best_score == run.record.metrics.score

    started = events[6]
    assert started.type == "verification.started"
    assert started.run_ids == ["v-b-nothing", "v-b-ea"]
    verified = events[7:9]
    assert [e.record.run_id for e in verified] == ["v-b-nothing", "v-b-ea"]
    assert all(e.round is None and e.record.window == "full" for e in verified)
    assert all(e.record.simulated for e in verified)
    assert events[9].type == "session.completed"
    assert events[9].shortlist == ["v-b-ea"]
    assert events[9].totals.runs == 4 and events[9].totals.rounds == 1


def test_baseline_cli_nothing_writes_session(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("BREAKLINE_DATA_DIR", str(tmp_path))
    get_settings.cache_clear()
    try:
        result = CliRunner().invoke(
            app,
            [
                "baseline",
                "nothing",
                "--brief",
                str(ROOT / "bench" / "briefs" / "dev_tiny.json"),
            ],
        )
    finally:
        get_settings.cache_clear()
    assert result.exit_code == 0, result.output
    sessions = list((tmp_path / "sessions").iterdir())
    assert len(sessions) == 1
    assert str(sessions[0]) in result.output
    assert (sessions[0] / "events.jsonl").is_file()


def test_baseline_cli_missing_brief_fails(tmp_path: Path) -> None:
    result = CliRunner().invoke(
        app, ["baseline", "nothing", "--brief", str(tmp_path / "missing.json")]
    )
    assert result.exit_code == 1
    assert "cannot read brief" in result.output
