"""Benchmark commands (owner D)."""

from __future__ import annotations

from pathlib import Path

import typer

from breakline.ai.clients import ConfigError
from breakline.bench.harness import run_config
from breakline.bench.report import write_report
from breakline.engine.solver import EngineError

REPO_ROOT = Path(__file__).resolve().parents[2]
RESULTS_DIR = REPO_ROOT / "bench" / "results"
USER_VALUE_DIR = REPO_ROOT / "bench" / "user_value"
EVIDENCE_DIR = REPO_ROOT / "web" / "public" / "evidence"
REPLAYS_DIR = REPO_ROOT / "web" / "public" / "replays"

bench_app = typer.Typer(help="Benchmark commands.")


@bench_app.command("run")
def run(
    config: Path = typer.Argument(..., help="Benchmark config YAML."),
    results_dir: Path | None = typer.Option(
        None, "--results-dir", help="Results root (default bench/results)."
    ),
) -> None:
    """Run every missing benchmark cell and store frame-free sessions."""
    target = results_dir if results_dir is not None else RESULTS_DIR
    try:
        run_config(config, results_dir=target, echo=typer.echo)
    except (ConfigError, EngineError, OSError, RuntimeError, ValueError) as exc:
        typer.echo(f"bench run error: {exc}", err=True)
        raise typer.Exit(code=1) from exc


@bench_app.command("report")
def report(
    results_dir: Path | None = typer.Option(
        None, "--results-dir", help="Results root (default bench/results)."
    ),
    user_value_dir: Path | None = typer.Option(
        None, "--user-value-dir", help="User-value records directory."
    ),
    evidence_dir: Path | None = typer.Option(
        None, "--evidence-dir", help="Evidence-page output directory."
    ),
    config: Path | None = typer.Option(
        None, "--config", help="Optional benchmark config for brief IDs."
    ),
) -> None:
    """Write summary.json and REPORT.md from committed results."""
    results = results_dir if results_dir is not None else RESULTS_DIR
    user_value = user_value_dir if user_value_dir is not None else USER_VALUE_DIR
    evidence = evidence_dir if evidence_dir is not None else EVIDENCE_DIR
    try:
        write_report(
            results,
            user_value,
            evidence,
            config_path=config,
            replays_dir=REPLAYS_DIR,
        )
    except (OSError, RuntimeError, ValueError) as exc:
        typer.echo(f"bench report error: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    typer.echo(f"wrote {results / 'summary.json'}")
    typer.echo(f"wrote {results / 'REPORT.md'}")
    typer.echo(f"wrote {evidence / 'summary.json'}")
