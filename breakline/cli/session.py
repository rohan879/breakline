"""Session, server and export commands (owner D)."""

from __future__ import annotations

import asyncio
from pathlib import Path

import typer
import uvicorn

from breakline.ai.clients import ConfigError, require_provider_key
from breakline.config import get_settings
from breakline.contracts import ArmConfig, Brief, SessionInfo, SessionRequest
from breakline.session.arms import resolve_arm
from breakline.session.export import ExportError, export_replays
from breakline.session.loop import run_session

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
    settings = get_settings()
    store = settings.data_dir / "sessions"
    try:
        req = SessionRequest(
            brief=Brief.model_validate_json(brief.read_bytes()),
            arm=ArmConfig(arm_id=arm, seed=seed, rounds=rounds),
            title=title,
        )
        provider = resolve_arm(req.arm, settings).provider
        if provider not in ("fireworks", "anthropic"):
            raise ValueError("session run requires an AI arm")
        require_provider_key(provider, settings)
        session_id = asyncio.run(run_session(req, store))
    except (ConfigError, OSError, ValueError) as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=2) from exc
    path = store / session_id
    info = SessionInfo.model_validate_json((path / "session.json").read_bytes())
    typer.echo(f"{info.status}: {path}")
    if info.status == "failed":
        raise typer.Exit(code=1)


def serve(port: int = typer.Option(8000, "--port", help="Port to listen on.")) -> None:
    """Start the API server."""
    uvicorn.run("breakline.api.app:app", host="127.0.0.1", port=port)


def export(
    session_ids: list[str] = typer.Argument(..., help="Session IDs to export."),
    dest: Path = typer.Option(
        Path("web/public/replays"), "--dest", help="Replay output root."
    ),
    title: str = typer.Option("", "--title", help="Replay title."),
) -> None:
    """Build replay bundles."""
    settings = get_settings()
    try:
        result = export_replays(
            session_ids,
            dest,
            title=title,
            sessions_root=settings.data_dir / "sessions",
        )
    except (ExportError, OSError) as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=2) from exc
    for warning in result.warnings:
        typer.echo(f"Warning: {warning}", err=True)
    for session_id in result.sessions:
        typer.echo(f"exported session: {session_id}")
    for site_id in result.sites:
        typer.echo(f"exported site: {site_id}")
    typer.echo(
        f"replay bundle: {result.dest} ({result.total_bytes / (1024 * 1024):.1f} MB)"
    )
