"""Tests for the benchmark harness and config (EVALUATION §4-6)."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest
from pydantic import TypeAdapter
from typer.testing import CliRunner

from breakline.ai.clients import ConfigError
from breakline.bench import harness
from breakline.bench.harness import (
    BenchCell,
    load_config,
    parse_bench_title,
    run_config,
    validate_config_for_site,
)
from breakline.cli import app
from breakline.config import Settings, get_settings
from breakline.contracts import (
    ArmConfig,
    Brief,
    EvidenceSummary,
    RoundCompleted,
    RoundStarted,
    RunCompleted,
    RunRecord,
    Scheme,
    SchemeOrigin,
    SessionCompleted,
    SessionEvent,
    SessionInfo,
    SessionRequest,
    SessionStarted,
    SessionTotals,
    VerificationStarted,
)
from breakline.session.arms import resolve_arm
from breakline.session.store import SessionWriter
from breakline.sites.sitepack import load
from breakline.validation.verify import verify_session

ROOT = Path(__file__).resolve().parents[2]
CONFIG = ROOT / "bench" / "configs" / "ai_contribution.yaml"
EVENT = TypeAdapter(SessionEvent)
runner = CliRunner()


def _tiny_config(
    path: Path,
    *,
    arms: list[str] | None = None,
    rounds: int = 1,
    seeds: list[int] | None = None,
    briefs: dict | None = None,
    extra: dict | None = None,
) -> Path:
    payload = {
        "name": "tiny_check",
        "site": "tiny",
        "rounds": rounds,
        "escalation": False,
        "seeds": seeds if seeds is not None else [0],
        "briefs": briefs
        if briefs is not None
        else {
            "B1": {
                "event_id": "synth",
                "budget_gbp": 2_000_000,
                "priority_areas": ["east"],
            }
        },
        "arms": arms if arms is not None else ["random"],
    }
    if extra is not None:
        payload["extra"] = extra
    import yaml

    path.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8")
    return path


def test_ai_contribution_config_matches_spec() -> None:
    config = load_config(CONFIG)
    assert config.name == "ai_contribution"
    assert config.site_id == "bewdley"
    assert config.rounds == 8
    assert config.escalation is False
    assert config.seeds == (0, 1, 2)
    assert config.arms == ("ultrafast", "oneshot", "random", "nsga")
    assert config.extra == {"B1": ("standard", "frontier")}
    assert list(config.briefs) == ["B1", "B2", "B3"]
    assert config.briefs["B1"] == Brief(
        site_id="bewdley",
        event_id="nov2000",
        climate_uplift_pct=0,
        budget_gbp=15_000_000,
        priority_areas=["beales_corner", "severnside_north", "severnside_south"],
        max_new_flooded_properties=0,
        max_downstream_rise_m=0.05,
    )
    assert config.briefs["B2"] == Brief(
        site_id="bewdley",
        event_id="oct1998",
        climate_uplift_pct=30,
        budget_gbp=20_000_000,
        priority_areas=[
            "beales_corner",
            "severnside_north",
            "severnside_south",
            "load_street",
        ],
        max_new_flooded_properties=0,
        max_downstream_rise_m=0.05,
    )
    assert config.briefs["B3"] == Brief(
        site_id="bewdley",
        event_id="feb2020",
        climate_uplift_pct=0,
        budget_gbp=8_000_000,
        priority_areas=["beales_corner", "load_street"],
        max_new_flooded_properties=2,
        max_downstream_rise_m=0.05,
    )
    # 4 arms x 3 briefs x 3 seeds + 2 extra arms x 1 brief x 3 seeds.
    assert len(config.cells) == 42
    assert config.cells[0] == BenchCell("B1", "ultrafast", 0)
    assert BenchCell("B1", "frontier", 2) in config.cells
    validate_config_for_site(config, load("bewdley"))


def test_config_rejects_invalid_values(tmp_path: Path) -> None:
    path = _tiny_config(tmp_path / "bad_arm.yaml", arms=["manual"])
    with pytest.raises(ValueError, match="unknown arm"):
        load_config(path)

    path = _tiny_config(tmp_path / "bad_extra.yaml", extra={"B9": ["random"]})
    with pytest.raises(ValueError, match="unknown brief"):
        load_config(path)

    path = _tiny_config(tmp_path / "bad_seed.yaml", seeds=[0, 0])
    with pytest.raises(ValueError, match="duplicate"):
        load_config(path)

    path = _tiny_config(tmp_path / "bad_event.yaml")
    config = replace(
        load_config(path),
        briefs={"B1": Brief(site_id="tiny", event_id="nope", budget_gbp=1)},
    )
    with pytest.raises(ValueError, match="unknown event"):
        validate_config_for_site(config, load("tiny"))

    path = _tiny_config(
        tmp_path / "bad_area.yaml",
        briefs={
            "B1": {
                "event_id": "synth",
                "budget_gbp": 2_000_000,
                "priority_areas": ["nope"],
            }
        },
    )
    with pytest.raises(ValueError, match="unknown priority areas"):
        validate_config_for_site(load_config(path), load("tiny"))


def test_bench_run_produces_frame_free_session_and_resumes(tmp_path: Path) -> None:
    config_path = _tiny_config(tmp_path / "config.yaml", rounds=1, seeds=[0])
    results = tmp_path / "results"
    outcome = run_config(
        config_path,
        results_dir=results,
        data_dir=tmp_path / "var",
        echo=lambda _line: None,
    )
    assert len(outcome.ran) == 1 and not outcome.skipped
    cell, session_id = outcome.ran[0]
    assert cell == BenchCell("B1", "random", 0)

    session = results / "sessions" / session_id
    assert sorted(item.name for item in session.iterdir()) == [
        "events.jsonl",
        "session.json",
    ]
    info = SessionInfo.model_validate_json((session / "session.json").read_bytes())
    assert info.status == "completed"
    assert parse_bench_title(info.title) == {
        "name": "tiny_check",
        "brief_id": "B1",
        "arm": "random",
        "seed": 0,
    }
    events = [
        EVENT.validate_json(line)
        for line in (session / "events.jsonl").read_bytes().splitlines()
    ]
    runs = [event.record for event in events if event.type == "run.completed"]
    assert runs
    assert all(record.frames_file is None for record in runs)
    original = tmp_path / "var" / "sessions" / session_id
    original_runs = [
        event.record
        for line in (original / "events.jsonl").read_bytes().splitlines()
        if (event := EVENT.validate_json(line)).type == "run.completed"
        and event.record.simulated
    ]
    assert {record.window for record in original_runs} == {"screen", "full"}
    assert all(
        record.frames_file and (original / record.frames_file).is_file()
        for record in original_runs
    )
    report = verify_session(session)
    assert report["ok"] is True, report["details"]

    again = run_config(
        config_path,
        results_dir=results,
        data_dir=tmp_path / "var",
        echo=lambda _line: None,
    )
    assert not again.ran
    assert again.skipped == ((cell, session_id),)
    assert len(list((results / "sessions").iterdir())) == 1


@pytest.mark.parametrize(
    ("arm_id", "provider", "model"),
    [
        (
            "ultrafast",
            "fireworks",
            "accounts/fireworks/routers/deepseek-v4p1-flash-1214-ultrafast",
        ),
        ("standard", "fireworks", "accounts/fireworks/models/deepseek-v4p1-flash-1214"),
        ("frontier", "anthropic", "claude-opus-5-5"),
    ],
)
def test_bench_run_ai_arm_uses_config_and_stores_title(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, arm_id, provider, model
) -> None:
    config_path = _tiny_config(
        tmp_path / "config.yaml",
        arms=[arm_id],
        rounds=2,
        seeds=[3],
    )
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path / "var",
        fireworks_api_key="fake-key",
        anthropic_api_key="fake-key",
        proposer_model="accounts/fireworks/routers/deepseek-v4p1-flash-1214-ultrafast",
        standard_model="accounts/fireworks/models/deepseek-v4p1-flash-1214",
    )
    calls: list[SessionRequest] = []

    async def fake_run_session(request: SessionRequest, store: Path) -> str:
        calls.append(request)
        arm = resolve_arm(request.arm, settings)
        info = SessionInfo(
            session_id="ai-session",
            created_utc="2026-12-20T00:00:00Z",
            site_id=request.brief.site_id,
            brief=request.brief,
            arm=arm,
            status="running",
            title=request.title,
        )
        writer = SessionWriter(store, info)
        writer.emit(SessionStarted(seq=0, t=0.0, session=info))

        def baseline(window, run_id):
            writer.emit(
                RunCompleted(
                    seq=0,
                    t=0,
                    round=None,
                    record=RunRecord(
                        run_id=run_id,
                        window=window,
                        event_id=request.brief.event_id,
                        simulated=True,
                        metrics=None,
                        scheme=Scheme(
                            scheme_id="b-nothing",
                            label="Baseline",
                            origin=SchemeOrigin(kind="baseline"),
                        ),
                    ),
                )
            )

        baseline("screen", "b-nothing")
        for number in (1, 2):
            writer.emit(RoundStarted(seq=0, t=0, round=number))
            writer.emit(
                RoundCompleted(
                    seq=0,
                    t=0,
                    round=number,
                    best_run_id=None,
                    best_score=None,
                    round_llm_s=0,
                    round_sim_s=0,
                )
            )
        writer.emit(VerificationStarted(seq=0, t=0, run_ids=["v-b-nothing"]))
        baseline("full", "v-b-nothing")
        writer.emit(
            SessionCompleted(
                seq=1,
                t=1.0,
                shortlist=[],
                totals=SessionTotals(
                    runs=2,
                    rounds=2,
                    llm_calls=0,
                    llm_s=0.0,
                    sim_s=0.0,
                    tokens_in=0,
                    tokens_out=0,
                    cost_usd={},
                ),
            )
        )
        writer.set_status("completed")
        return info.session_id

    monkeypatch.setattr(harness, "run_session", fake_run_session)
    outcome = run_config(
        config_path,
        results_dir=tmp_path / "results",
        settings=settings,
        echo=lambda _line: None,
    )
    assert len(outcome.ran) == 1
    request = calls[0]
    assert request.arm == ArmConfig(arm_id=arm_id, rounds=2, escalation=False, seed=3)
    assert request.title == f"bench:tiny_check:B1:{arm_id}:3"
    stored = tmp_path / "results" / "sessions" / "ai-session"
    info = SessionInfo.model_validate_json((stored / "session.json").read_bytes())
    assert info.title == request.title
    assert info.arm.provider == provider
    assert info.arm.proposer_model == model
    assert info.arm.feedback is True
    assert info.arm.escalation is False


def test_bench_run_requires_provider_key_before_any_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config_path = _tiny_config(tmp_path / "config.yaml", arms=["ultrafast"])
    settings = Settings(_env_file=None, data_dir=tmp_path / "var")

    async def unexpected(*_args, **_kwargs):
        pytest.fail("session started without a provider key")

    monkeypatch.setattr(harness, "run_session", unexpected)
    with pytest.raises(ConfigError):
        run_config(
            config_path,
            results_dir=tmp_path / "results",
            settings=settings,
            echo=lambda _line: None,
        )
    assert not (tmp_path / "results").exists()


def test_bench_cli_run_and_report(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config_path = _tiny_config(tmp_path / "config.yaml")
    results = tmp_path / "results"
    monkeypatch.setenv("BREAKLINE_DATA_DIR", str(tmp_path / "var"))
    get_settings.cache_clear()
    try:
        result = runner.invoke(
            app,
            ["bench", "run", str(config_path), "--results-dir", str(results)],
        )
        assert result.exit_code == 0, result.output
        assert "ran B1 random seed 0" in result.output
        (session,) = list((results / "sessions").iterdir())
        assert (session / "session.json").is_file()

        evidence = tmp_path / "evidence"
        report_result = runner.invoke(
            app,
            [
                "bench",
                "report",
                "--results-dir",
                str(results),
                "--user-value-dir",
                str(tmp_path / "user_value"),
                "--evidence-dir",
                str(evidence),
            ],
        )
        assert report_result.exit_code == 0, report_result.output
    finally:
        get_settings.cache_clear()
    summary_path = results / "summary.json"
    report_path = results / "REPORT.md"
    assert summary_path.is_file() and report_path.is_file()
    summary = EvidenceSummary.model_validate_json(summary_path.read_bytes())
    assert [claim["id"] for claim in summary.claims] == [
        "C1",
        "C2",
        "C3",
        "C4",
        "C5",
        "C6",
        "C7",
    ]
    assert summary.ai_contribution[0]["brief_id"] == "B1"
    assert summary.ai_contribution[0]["arm"] == "random"
    assert "pending" in report_path.read_text(encoding="utf-8")
    assert (evidence / "summary.json").read_bytes() == summary_path.read_bytes()


def test_b2_retains_original_constraints_and_staging():
    config = load_config(CONFIG)
    orig = Brief.model_validate_json(
        (ROOT / "bench/briefs/B2_original.json").read_bytes()
    )
    current = Brief.model_validate_json((ROOT / "bench/briefs/B2.json").read_bytes())
    assert orig.event_id == "nov2000"
    assert (
        current
        == orig.model_copy(update={"event_id": "oct1998"})
        == config.briefs["B2"]
    )
    staged = load_config(CONFIG.with_name("ai_contribution_staged.yaml"))
    assert len(staged.cells) == 30 and len(config.cells) == 42
    assert all(config.briefs[k] == v for k, v in staged.briefs.items())
