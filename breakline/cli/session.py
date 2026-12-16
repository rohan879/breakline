"""Session, server and export commands (owner D)."""

from __future__ import annotations

from pathlib import Path

import typer

from breakline.cli._common import not_implemented

session_app = typer.Typer(help="AI session commands.")


@session_app.command("run")
def run(
    brief: Path = typer.Option(..., "--brief", help="Brief JSON file."),
    arm: str = typer.Option(..., "--arm", help="Arm ID."),
    seed: int = typer.Option(0, "--seed", help="Random seed."),
    rounds: int = typer.Option(8, "--rounds", help="Number of rounds."),
    title: str = typer.Option("", "--title", help="Session title."),
) -> None:
    """Run a headless AI session."""
    not_implemented()


def serve(port: int = typer.Option(8000, "--port", help="Port to listen on.")) -> None:
    """Start the API server."""
    not_implemented()


def export(
    session_ids: list[str] = typer.Argument(..., help="Session IDs to export."),
    dest: Path = typer.Option(
        Path("web/public/replays"), "--dest", help="Replay output root."
    ),
    title: str = typer.Option("", "--title", help="Replay title."),
) -> None:
    """Build replay bundles."""
    not_implemented()
