"""Benchmark commands (owner D)."""

from __future__ import annotations

from pathlib import Path

import typer

from breakline.cli._common import not_implemented

bench_app = typer.Typer(help="Benchmark commands.")


@bench_app.command("run")
def run(config: Path = typer.Argument(..., help="Benchmark config YAML.")) -> None:
    """Run a benchmark configuration."""
    not_implemented()


@bench_app.command("report")
def report() -> None:
    """Write benchmark report tables."""
    not_implemented()
