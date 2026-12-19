"""Tests for the CLI stub surface."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from typer.testing import CliRunner

from breakline.cli import app
from breakline.cli import sim as sim_cli
from breakline.cli import session as session_cli
from breakline.config import Settings
from breakline.contracts import ArmConfig, Brief, SessionInfo

runner = CliRunner()

TOP_LEVEL_COMMANDS = (
    "site",
    "sim",
    "validate",
    "robust",
    "verify",
    "baseline",
    "session",
    "serve",
    "export",
    "bench",
)


def test_help_lists_all_commands() -> None:
    result = runner.invoke(app, ["--help"])

    assert result.exit_code == 0, result.output
    for command in TOP_LEVEL_COMMANDS:
        assert command in result.output


@pytest.mark.parametrize(
    "args",
    [
        ["export", "session-1"],
        ["bench", "run", "config.yaml"],
        ["bench", "report"],
    ],
)
def test_every_command_is_a_stub(args: list[str]) -> None:
    result = runner.invoke(app, args)

    assert result.exit_code == 2, result.output
    assert "not implemented" in result.output


def test_serve_starts_the_api(monkeypatch):
    calls = []

    def fake_run(app_name, host="127.0.0.1", port=8000):
        calls.append((app_name, host, port))

    monkeypatch.setattr(session_cli.uvicorn, "run", fake_run)
    result = runner.invoke(app, ["serve", "--port", "8001"])

    assert result.exit_code == 0, result.output
    assert calls == [("breakline.api.app:app", "127.0.0.1", 8001)]


@pytest.mark.parametrize(
    "arm,missing",
    [
        ("ultrafast", "FIREWORKS_API_KEY"),
        ("standard", "FIREWORKS_API_KEY"),
        ("oneshot", "FIREWORKS_API_KEY"),
        ("frontier", "ANTHROPIC_API_KEY"),
    ],
)
def test_session_run_fails_before_execution_without_provider_key(
    tmp_path, monkeypatch, arm, missing
):
    secret = "configured-key-for-other-provider"
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path,
        fireworks_api_key=None if missing == "FIREWORKS_API_KEY" else secret,
        anthropic_api_key=None if missing == "ANTHROPIC_API_KEY" else secret,
    )
    monkeypatch.setattr(session_cli, "get_settings", lambda: settings)

    async def unexpected(*args):
        pytest.fail("session execution started without the required credential")

    monkeypatch.setattr(session_cli, "run_session", unexpected)
    result = runner.invoke(
        app,
        [
            "session",
            "run",
            "--brief",
            "bench/briefs/dev_tiny.json",
            "--arm",
            arm,
            "--rounds",
            "2",
        ],
    )
    assert result.exit_code == 2, result.exception
    assert missing in result.stderr and secret not in result.output
    assert not (tmp_path / "sessions").exists()
    assert not (tmp_path / "spend.json").exists()


@pytest.mark.parametrize("status,code", [("completed", 0), ("failed", 1)])
def test_session_run_passes_brief_options_and_reports_status(
    tmp_path, monkeypatch, status, code
):
    async def run_session(request, store):
        assert request.arm == ArmConfig(arm_id="ultrafast", rounds=2, seed=6)
        assert request.brief == Brief(
            site_id="tiny",
            event_id="synth",
            budget_gbp=2_000_000,
            priority_areas=["east"],
        )
        assert request.title == "Tiny check"
        assert store == tmp_path / "sessions"
        session = store / "test-session"
        session.mkdir(parents=True)
        info = SessionInfo(
            session_id="test-session",
            created_utc="2026-12-17T00:00:00Z",
            site_id="tiny",
            brief=request.brief,
            arm=request.arm,
            status=status,
            title=request.title,
        )
        (session / "session.json").write_text(info.model_dump_json())
        return info.session_id

    monkeypatch.setattr(
        session_cli,
        "get_settings",
        lambda: Settings(
            _env_file=None, data_dir=tmp_path, fireworks_api_key="fake-key"
        ),
    )
    monkeypatch.setattr(session_cli, "run_session", run_session)
    result = runner.invoke(
        app,
        [
            "session",
            "run",
            "--brief",
            "bench/briefs/dev_tiny.json",
            "--arm",
            "ultrafast",
            "--rounds",
            "2",
            "--seed",
            "6",
            "--title",
            "Tiny check",
        ],
    )
    assert result.exit_code == code, result.exception
    assert "test-session" in result.output


def test_validate_defaults_to_full_window(monkeypatch: pytest.MonkeyPatch) -> None:
    called: list[str] = []

    def fake_validate(site, window):
        called.append(window)
        return {
            "site_id": site.manifest.site_id,
            "primary_event": "synth",
            "windows": {
                window: {
                    "events": [
                        {
                            "event_id": "synth",
                            "csi": 0.6,
                            "hit_rate": 0.75,
                            "false_alarm_ratio": 0.2,
                            "bias": 0.9,
                            "gauge_peak_error_m": 0.01,
                            "mass_error_pct": 0.1,
                            "plane_csi": 0.5,
                        }
                    ]
                }
            },
        }

    monkeypatch.setattr(sim_cli, "validate_site", fake_validate)
    result = runner.invoke(app, ["validate", "tiny"])

    assert result.exit_code == 0, result.output
    assert called == ["full"]
    assert "CSI 0.6000" in result.output


def _wet_cells(output: str) -> int:
    match = re.search(r"wet cells (\d+)", output)
    assert match is not None, output
    return int(match.group(1))


def test_sim_run_prints_metrics() -> None:
    result = runner.invoke(app, ["sim", "run", "tiny", "--event", "synth"])

    assert result.exit_code == 0, result.output
    assert "properties flooded" in result.output
    assert "mass error" in result.output
    assert "unstable no" in result.output


def test_sim_run_uplift_floods_more_cells() -> None:
    base = runner.invoke(app, ["sim", "run", "tiny", "--event", "synth"])
    up = runner.invoke(
        app, ["sim", "run", "tiny", "--event", "synth", "--uplift", "30"]
    )
    assert base.exit_code == 0, base.output
    assert up.exit_code == 0, up.output
    assert _wet_cells(up.output) > _wet_cells(base.output)


def test_sim_run_unknown_event_fails() -> None:
    result = runner.invoke(app, ["sim", "run", "tiny", "--event", "nope"])

    assert result.exit_code == 1
    assert "unknown event" in result.output


def test_sim_bench_writes_result(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sim_cli, "RESULTS_DIR", tmp_path)
    result = runner.invoke(
        app, ["sim", "bench", "tiny", "--n", "2", "--window", "screen", "--reps", "1"]
    )

    assert result.exit_code == 0, result.output
    assert "median" in result.output
    files = list(tmp_path.glob("engine_tiny_*.json"))
    assert len(files) == 1
    doc = json.loads(files[0].read_text(encoding="utf-8"))
    assert doc["site_id"] == "tiny"
    assert doc["window"] == "screen"
    assert doc["n"] == 2
    assert doc["reps"] == 1
    assert len(doc["batch_s"]) == 1
    assert doc["median_s"] > 0
    assert doc["p95_s"] >= doc["median_s"] * 0.0
    assert doc["cpu_model"]
    assert doc["cores"] >= 1
    assert doc["engine_version"]
