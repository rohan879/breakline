"""Tests for the CLI stub surface."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from typer.testing import CliRunner

from breakline.cli import app
from breakline.cli import sim as sim_cli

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
        ["robust", "var/sessions/example"],
        ["verify", "var/sessions/example"],
        ["baseline", "nothing", "--brief", "brief.json"],
        ["session", "run", "--brief", "brief.json", "--arm", "ultrafast"],
        ["serve"],
        ["export", "session-1"],
        ["bench", "run", "config.yaml"],
        ["bench", "report"],
    ],
)
def test_every_command_is_a_stub(args: list[str]) -> None:
    result = runner.invoke(app, args)

    assert result.exit_code == 2, result.output
    assert "not implemented" in result.output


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
