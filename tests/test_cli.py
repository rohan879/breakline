"""Tests for the CLI stub surface."""

from __future__ import annotations

import pytest
from typer.testing import CliRunner

from breakline.cli import app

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
        ["site", "build", "tiny"],
        ["site", "check", "tiny"],
        ["sim", "run", "tiny", "--event", "nov2000"],
        ["sim", "bench", "tiny"],
        ["validate", "tiny"],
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
