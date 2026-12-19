"""Baseline commands (owner B)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import typer

from breakline.baselines import hybrid, manual, nsga, random_search, reference
from breakline.cli._common import not_implemented
from breakline.config import get_settings
from breakline.contracts import Brief
from breakline.sites.sitepack import load


def _load_brief_or_exit(path: Path) -> Brief:
    try:
        return Brief.model_validate_json(path.read_bytes())
    except (OSError, ValueError) as exc:
        typer.echo(f"cannot read brief {path}: {exc}", err=True)
        raise typer.Exit(code=1)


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
    if method not in {"nothing", "ea", "random", "nsga", "hybrid", "manual"}:
        not_implemented()
    brief_model = _load_brief_or_exit(brief)
    try:
        site = load(brief_model.site_id)
    except FileNotFoundError:
        typer.echo(f"unknown site: {brief_model.site_id}", err=True)
        raise typer.Exit(code=1)
    event = site.events.get(brief_model.event_id)
    if event is None:
        typer.echo(f"unknown event: {brief_model.event_id}", err=True)
        raise typer.Exit(code=1)
    root = get_settings().data_dir / "sessions"
    if method == "nothing":
        path = reference.run_nothing(site, brief_model, event, root)
    elif method == "ea":
        before_year = None
        if before is not None:
            try:
                before_year = int(before)
            except ValueError:
                typer.echo(f"--before must be a year: {before}", err=True)
                raise typer.Exit(code=2)
        path = reference.run_ea(site, brief_model, event, root, before=before_year)
    elif method == "random":
        if sims < 1:
            typer.echo("--sims must be >= 1", err=True)
            raise typer.Exit(code=2)
        path = random_search.run_random(
            site, brief_model, event, root, sims=sims, seed=seed
        )
        sampler = json.loads((path / "sampler.json").read_bytes())
        attempts = [item["attempts"] for item in sampler["schemes"]]
        typer.echo(
            f"sampler: {sampler['total_attempts']} attempts for {len(attempts)} "
            f"schemes (min {min(attempts)}, median {sorted(attempts)[len(attempts) // 2]}, "
            f"max {max(attempts)})"
        )
    elif method == "nsga":
        if sims < 16 or sims % 16 != 0:
            typer.echo("--sims must be a positive multiple of 16 for nsga", err=True)
            raise typer.Exit(code=2)
        path = nsga.run_nsga(site, brief_model, event, root, sims=sims, seed=seed)
        best = nsga.best_feasible_score(path)
        if best is None:
            typer.echo("nsga: no feasible scheme")
        else:
            typer.echo(f"nsga: best feasible screen score {best:.4f}")
    elif method == "hybrid":
        if sims < 16 or sims % 16 != 0:
            typer.echo("--sims must be a positive multiple of 16 for hybrid", err=True)
            raise typer.Exit(code=2)
        if from_session is None:
            typer.echo("hybrid needs --from-session", err=True)
            raise typer.Exit(code=2)
        try:
            path = hybrid.run_hybrid(
                site,
                brief_model,
                event,
                root,
                from_session,
                sims=sims,
                seed=seed,
            )
        except (OSError, ValueError) as exc:
            typer.echo(f"hybrid: {exc}", err=True)
            raise typer.Exit(code=1)
        best = nsga.best_feasible_score(path)
        if best is None:
            typer.echo("hybrid: no feasible scheme")
        else:
            typer.echo(f"hybrid: best feasible screen score {best:.4f}")
    else:
        if participant is None:
            typer.echo("manual needs --participant", err=True)
            raise typer.Exit(code=2)
        path = manual.run_manual(
            site,
            brief_model,
            event,
            root,
            sys.stdin,
            participant=participant,
            echo=typer.echo,
        )
    typer.echo(f"wrote {path}")
