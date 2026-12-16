"""Simulation, validation and verification commands (owner A)."""

from __future__ import annotations

from pathlib import Path

import typer

from breakline.cli._common import not_implemented

sim_app = typer.Typer(help="Run simulations and engine checks.")


@sim_app.command("run")
def run(
    site_id: str = typer.Argument(..., help="Site ID."),
    event: str = typer.Option(..., "--event", help="Event ID."),
    window: str = typer.Option("screen", "--window", help="screen or full."),
    scheme: Path | None = typer.Option(None, "--scheme", help="Scheme JSON file."),
    uplift: float = typer.Option(0.0, "--uplift", help="Climate uplift percent."),
    out: Path | None = typer.Option(None, "--out", help="Output .blf.gz file."),
) -> None:
    """Run one simulation."""
    not_implemented()


@sim_app.command("bench")
def bench(
    site_id: str = typer.Argument(..., help="Site ID."),
    n: int = typer.Option(16, "--n", help="Number of schemes."),
    window: str = typer.Option("screen", "--window", help="screen or full."),
    reps: int = typer.Option(5, "--reps", help="Repetitions."),
) -> None:
    """Measure engine timing."""
    not_implemented()


def validate(
    site_id: str = typer.Argument(..., help="Site ID."),
    event: str | None = typer.Option(None, "--event", help="Event ID."),
    window: str = typer.Option("screen", "--window", help="screen or full."),
) -> None:
    """Validate the engine against recorded outlines."""
    not_implemented()


def robust(
    session_dir: Path = typer.Argument(..., help="Session directory."),
    top: int = typer.Option(4, "--top", help="Number of top runs."),
) -> None:
    """Rank stability under parameter perturbation."""
    not_implemented()


def verify(
    session_dir: Path = typer.Argument(..., help="Session directory or replay."),
    out: Path | None = typer.Option(None, "--out", help="Output JSON file."),
) -> None:
    """Re-simulate every run in a session or replay."""
    not_implemented()
