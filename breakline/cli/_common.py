"""Shared CLI helpers."""

from __future__ import annotations

import typer


def not_implemented() -> None:
    """Print the P0 stub message and exit with status 2."""
    typer.echo("not implemented")
    raise typer.Exit(code=2)
