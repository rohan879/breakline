"""Baseline commands (owner B)."""

from __future__ import annotations

from pathlib import Path

import typer

from breakline.cli._common import not_implemented


def baseline(
    method: str = typer.Argument(..., help="nothing|ea|random|nsga|hybrid|manual"),
    brief: Path = typer.Option(..., "--brief", help="Brief JSON file."),
    sims: int = typer.Option(128, "--sims", help="Simulation budget."),
    seed: int = typer.Option(0, "--seed", help="Random seed."),
    before: str | None = typer.Option(None, "--before", help="Year YYYY."),
    from_session: Path | None = typer.Option(
        None, "--from-session", help="Source session."
    ),
    participant: str | None = typer.Option(
        None, "--participant", help="Participant ID."
    ),
) -> None:
    """Run a baseline and write a session directory."""
    not_implemented()
