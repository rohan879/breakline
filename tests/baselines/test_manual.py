"""Tests for the manual arm (IMPACTS §6, EVALUATION §8)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import TypeAdapter
from typer.testing import CliRunner

from breakline.baselines.common import scheme_key
from breakline.baselines.manual import run_manual
from breakline.cli import app
from breakline.config import get_settings
from breakline.contracts import (
    BankElement,
    Brief,
    PolylineElement,
    Scheme,
    SchemeOrigin,
    SessionEvent,
    SessionInfo,
    TemplateElement,
)
from breakline.engine import frames
from breakline.impacts.score import rank_key
from breakline.schemes.compiler import compile_scheme
from breakline.schemes.templates import template_catalogue
from breakline.sites.sitepack import load

EVENT = TypeAdapter(SessionEvent)
ROOT = Path(__file__).resolve().parents[2]
TINY_BRIEF = ROOT / "bench" / "briefs" / "dev_tiny.json"
TEMPLATE = ROOT / "bench" / "user_value" / "scheme_template.json"
VERIFY_IMPLEMENTED = (ROOT / "breakline" / "validation" / "verify.py").is_file()


def _scheme_file(path: Path, payload: dict) -> Path:
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def _write_schemes(tmp_path: Path) -> tuple[Path, Path, Path]:
    template = json.loads(TEMPLATE.read_text(encoding="utf-8"))
    first = _scheme_file(tmp_path / "first.json", template)
    outside = _scheme_file(
        tmp_path / "outside.json",
        {
            "scheme_id": "outside-wall",
            "label": "Out-of-domain wall",
            "polyline_elements": [
                {
                    "kind": "wall",
                    "coords": [[-8.0, 140.0], [40.0, 140.0]],
                    "crest_m_aod": 19.0,
                    "source": "user",
                }
            ],
            "origin": {"kind": "user"},
        },
    )
    third = _scheme_file(
        tmp_path / "third.json",
        {
            "scheme_id": "east-wall",
            "label": "East wall",
            "polyline_elements": [
                {
                    "kind": "wall",
                    "coords": [[284.0, 232.0], [284.0, 200.0]],
                    "crest_m_aod": 19.0,
                    "source": "user",
                }
            ],
            "origin": {"kind": "user"},
        },
    )
    return first, outside, third


def _read(path: Path) -> tuple[list[SessionEvent], SessionInfo]:
    events = [
        EVENT.validate_json(line)
        for line in (path / "events.jsonl").read_bytes().splitlines()
    ]
    info = SessionInfo.model_validate_json((path / "session.json").read_bytes())
    return events, info


def _invoke_manual(
    tmp_path: Path, monkeypatch, stdin: str, participant: str | None = "P1"
):
    monkeypatch.setenv("BREAKLINE_DATA_DIR", str(tmp_path))
    get_settings.cache_clear()
    args = ["baseline", "manual", "--brief", str(TINY_BRIEF)]
    if participant is not None:
        args += ["--participant", participant]
    try:
        result = CliRunner().invoke(app, args, input=stdin)
    finally:
        get_settings.cache_clear()
    return result


def test_template_is_a_valid_tiny_scheme() -> None:
    scheme = Scheme.model_validate_json(TEMPLATE.read_bytes())
    assert scheme.origin.kind == "user"
    assert len(scheme.bank_elements) == 1
    assert isinstance(scheme.bank_elements[0], BankElement)
    assert len(scheme.polyline_elements) == 1
    assert isinstance(scheme.polyline_elements[0], PolylineElement)
    assert scheme.polyline_elements[0].source == "user"
    compiled = compile_scheme(load("tiny"), scheme)
    assert compiled.feasible


def test_manual_session_invariants_and_verification(
    tmp_path: Path, monkeypatch
) -> None:
    first, outside, third = _write_schemes(tmp_path)
    stdin = f"{first}\n{outside}\n{third}\ndone\n"
    result = _invoke_manual(tmp_path, monkeypatch, stdin)

    assert result.exit_code == 0, result.output
    assert "properties protected" in result.output
    assert "newly flooded" in result.output
    assert "cost £" in result.output
    assert "diagnostics:" in result.output
    assert "outside_domain" in result.output
    assert "infeasible" in result.output

    (session,) = list((tmp_path / "sessions").iterdir())
    events, info = _read(session)
    assert [e.seq for e in events] == list(range(len(events)))
    assert [e.t for e in events] == sorted(e.t for e in events)
    assert events[0].type == "session.started"
    assert events[0].t >= 0
    assert info.session_id.startswith("tiny-manual-")
    assert info.status == "completed"
    assert info.title == "Manual arm (P1)"
    assert info.arm.arm_id == "manual"
    assert info.arm.provider == "none"
    assert info.arm.rounds == 0
    assert info.arm.max_session_usd == 0
    assert info.arm.verify_top == 4
    assert info == events[0].session.model_copy(update={"status": "completed"})

    baseline = events[1]
    assert baseline.type == "run.completed" and baseline.round is None
    assert (baseline.record.run_id, baseline.record.window) == ("b-nothing", "screen")

    screen: dict[str, object] = {}
    proposals_by_run: dict[str, object] = {}
    cursor = 2
    for round_, (expected_id, scheme_count) in enumerate(
        [("m0000", 1), ("m0001", 1), ("m0002", 1)], start=1
    ):
        started = events[cursor]
        assert started.type == "round.started" and started.round == round_
        cursor += 1
        proposals = events[cursor]
        assert proposals.type == "proposals.received"
        assert proposals.round == round_ and proposals.strategist == "manual"
        assert proposals.call is None
        assert proposals.parse_errors == []
        assert len(proposals.schemes) == scheme_count
        assert all(s.origin.kind == "user" for s in proposals.schemes)
        for scheme in proposals.schemes:
            proposals_by_run[expected_id] = scheme
        cursor += 1
        runs = []
        while events[cursor].type == "run.completed":
            run = events[cursor]
            assert run.round == round_
            assert run.record.window == "screen"
            assert run.record.run_id == expected_id
            assert run.record.scheme == proposals_by_run[expected_id]
            if run.record.simulated:
                assert run.record.metrics is not None
                assert run.record.frames_file
                header, *_ = frames.decode(
                    (session / run.record.frames_file).read_bytes()
                )
                assert header.rows == load("tiny").manifest.grid.rows
                assert header.n_frames == len(header.frame_times_s) > 0
            runs.append(run.record)
            screen[run.record.run_id] = run.record
            cursor += 1
        assert len(runs) == 1
        done = events[cursor]
        assert done.type == "round.completed" and done.round == round_
        feasible_so_far = [
            r for r in screen.values() if r.metrics is not None and r.metrics.feasible
        ]
        best_score = max(r.metrics.score for r in feasible_so_far)
        assert done.best_score == best_score
        assert done.best_run_id in {
            r.run_id for r in feasible_so_far if r.metrics.score == best_score
        }
        cursor += 1

    assert screen["m0000"].simulated and screen["m0000"].metrics is not None
    assert screen["m0000"].metrics.feasible
    assert screen["m0001"].simulated is False
    assert screen["m0001"].metrics is None
    assert screen["m0001"].frames_file is None
    assert any(
        d.code == "outside_domain" and d.severity == "critical"
        for d in screen["m0001"].diagnostics
    )
    assert screen["m0002"].simulated and screen["m0002"].metrics is not None
    assert screen["m0002"].metrics.feasible

    started = events[cursor]
    assert started.type == "verification.started"
    cursor += 1
    verified_events = []
    while events[cursor].type == "run.completed":
        run = events[cursor]
        assert run.round is None and run.record.window == "full"
        assert run.record.frames_file
        frames.decode((session / run.record.frames_file).read_bytes())
        verified_events.append(run.record)
        cursor += 1
    terminal = events[cursor]
    assert terminal.type == "session.completed"
    assert cursor == len(events) - 1

    feasible = sorted(
        (r for r in screen.values() if r.metrics and r.metrics.feasible),
        key=lambda r: r.run_id,
    )
    feasible.sort(key=rank_key, reverse=True)
    expected_ids = ["v-b-nothing", *(f"v-{r.run_id}" for r in feasible[:4])]
    assert started.run_ids == expected_ids
    assert verified_events[0].run_id == "v-b-nothing"
    assert set(r.run_id for r in verified_events) == set(expected_ids)
    verified_by_id = {r.run_id: r for r in verified_events}
    for record in feasible[:4]:
        assert verified_by_id[f"v-{record.run_id}"].scheme == record.scheme

    scored = [r for r in verified_events if r.run_id != "v-b-nothing"]
    expected_shortlist = [
        r.run_id for r in sorted(scored, key=lambda r: -r.metrics.score)
    ]
    assert terminal.shortlist == expected_shortlist
    assert not terminal.cancelled
    assert terminal.totals.rounds == 3
    assert terminal.totals.runs == 1 + 3 + 1 + len(scored)
    assert terminal.totals.llm_calls == 0 and terminal.totals.cost_usd == {}


def test_scheme_key_distinguishes_template_schemes() -> None:
    site = load("bewdley")
    template_ids = sorted(template_catalogue(site))

    def template_only(template_id: str, crest_raise_m: float = 0.0) -> Scheme:
        return Scheme(
            scheme_id="t",
            label="t",
            template_elements=[
                TemplateElement(template_id=template_id, crest_raise_m=crest_raise_m)
            ],
            origin=SchemeOrigin(kind="user"),
        )

    first = template_only(template_ids[0])
    assert scheme_key(first) != scheme_key(template_only(template_ids[1]))
    assert scheme_key(first) != scheme_key(template_only(template_ids[0], 0.1))
    assert scheme_key(first) == scheme_key(template_only(template_ids[0]))


def test_verification_shortlist_keeps_distinct_template_schemes(
    tmp_path: Path,
) -> None:
    site = load("bewdley")
    brief = Brief.model_validate_json(
        (ROOT / "bench" / "briefs" / "B2_original.json").read_bytes()
    )
    first = _scheme_file(
        tmp_path / "south.json",
        {
            "scheme_id": "south-template",
            "label": "Severnside South template",
            "template_elements": [
                {"template_id": "severnside_south", "crest_raise_m": 0.0}
            ],
            "origin": {"kind": "user"},
        },
    )
    second = _scheme_file(
        tmp_path / "north.json",
        {
            "scheme_id": "north-template",
            "label": "Beales Corner North template",
            "template_elements": [
                {"template_id": "beales_corner_north", "crest_raise_m": 0.0}
            ],
            "origin": {"kind": "user"},
        },
    )
    session = run_manual(
        site,
        brief,
        site.events["nov2000"],
        tmp_path,
        [f"{first} {second}", "done"],
        participant="P1",
        echo=lambda _line: None,
    )
    events, _ = _read(session)
    runs = {
        e.record.run_id: e.record
        for e in events
        if e.type == "run.completed" and e.round is not None
    }
    assert runs["m0000"].metrics is not None and runs["m0000"].metrics.feasible
    assert runs["m0001"].metrics is not None and runs["m0001"].metrics.feasible
    verification = next(e for e in events if e.type == "verification.started")
    assert set(verification.run_ids) == {"v-b-nothing", "v-m0000", "v-m0001"}


def test_manual_parse_errors_duplicates_and_done_before_feasible(
    tmp_path: Path, monkeypatch
) -> None:
    first, outside, _ = _write_schemes(tmp_path)
    missing = tmp_path / "missing.json"
    bad_json = tmp_path / "bad.json"
    bad_json.write_text("{not json", encoding="utf-8")
    stdin = f"{outside}\n{missing}\n{bad_json}\n{first}\n{first}\ndone\n"
    result = _invoke_manual(tmp_path, monkeypatch, stdin)
    assert result.exit_code == 0, result.output
    assert "parse error" in result.output

    (session,) = list((tmp_path / "sessions").iterdir())
    events, _ = _read(session)
    proposals = [e for e in events if e.type == "proposals.received"]
    assert len(proposals) == 5
    assert proposals[0].schemes[0].scheme_id == "outside-wall"
    assert proposals[1].schemes == []
    assert len(proposals[1].parse_errors) == 1
    assert str(missing) in proposals[1].parse_errors[0]
    assert proposals[2].schemes == []
    assert len(proposals[2].parse_errors) == 1
    assert str(bad_json) in proposals[2].parse_errors[0]
    assert [s.scheme_id for s in proposals[3].schemes] == ["user-template"]
    assert [s.scheme_id for s in proposals[4].schemes] == ["user-template"]

    runs = {
        e.record.run_id: e.record
        for e in events
        if e.type == "run.completed" and e.round is not None
    }
    assert set(runs) == {"m0000", "m0001", "m0002"}
    original = runs["m0001"]
    assert original.simulated and original.metrics is not None
    duplicate = runs["m0002"]
    assert duplicate.simulated is False
    assert duplicate.metrics == original.metrics
    assert duplicate.frames_file == original.frames_file
    assert [d.model_dump() for d in duplicate.diagnostics] == [
        {
            "code": "duplicate",
            "severity": "info",
            "source": "session",
            "element_index": None,
            "message": "Duplicate of m0001",
            "location": None,
            "value": None,
        }
    ]

    verification = next(e for e in events if e.type == "verification.started")
    # m0000 is compiler-infeasible and m0002 duplicates m0001, so only m0001
    # is verified.
    assert verification.run_ids == ["v-b-nothing", "v-m0001"]
    terminal = events[-1]
    assert terminal.type == "session.completed"
    assert terminal.shortlist == ["v-m0001"]


def test_manual_done_before_any_feasible_run_verifies_nothing_only(
    tmp_path: Path, monkeypatch
) -> None:
    _, outside, _ = _write_schemes(tmp_path)
    result = _invoke_manual(tmp_path, monkeypatch, f"{outside}\ndone\n")
    assert result.exit_code == 0, result.output
    (session,) = list((tmp_path / "sessions").iterdir())
    events, _ = _read(session)
    verification = next(e for e in events if e.type == "verification.started")
    assert verification.run_ids == ["v-b-nothing"]
    verified = [
        e.record for e in events if e.type == "run.completed" and e.round is None
    ]
    assert [r.run_id for r in verified] == ["b-nothing", "v-b-nothing"]
    terminal = events[-1]
    assert terminal.type == "session.completed"
    assert terminal.shortlist == []


def test_manual_requires_participant(tmp_path: Path, monkeypatch) -> None:
    result = _invoke_manual(tmp_path, monkeypatch, "done\n", participant=None)
    assert result.exit_code == 2
    assert "--participant" in result.output


@pytest.mark.skipif(
    not VERIFY_IMPLEMENTED,
    reason="breakline verify lands in A's P2-A2",
)
def test_manual_session_passes_verify(tmp_path: Path, monkeypatch) -> None:
    first, outside, third = _write_schemes(tmp_path)
    result = _invoke_manual(
        tmp_path, monkeypatch, f"{first}\n{outside}\n{third}\ndone\n"
    )
    assert result.exit_code == 0, result.output
    (session,) = list((tmp_path / "sessions").iterdir())
    verified = CliRunner().invoke(app, ["verify", str(session)])
    assert verified.exit_code == 0, verified.output
