"""Site-pack commands (owner B)."""

from __future__ import annotations

import typer

from breakline.sites.build.tiny import build_tiny
from breakline.sites.check import SiteCheckError, check

site_app = typer.Typer(help="Build and check site packs.")


@site_app.command("build")
def build(
    site_id: str = typer.Argument(..., help="Site ID."),
    refresh: bool = typer.Option(False, "--refresh", help="Refetch cached raw data."),
) -> None:
    """Fetch raw data and write sitepacks/<site_id>/."""
    if site_id == "tiny":
        out = build_tiny()
        typer.echo(f"built {out}")
        return
    typer.echo(f"unknown site: {site_id}", err=True)
    raise typer.Exit(code=1)


@site_app.command("check")
def check_cmd(site_id: str = typer.Argument(..., help="Site ID.")) -> None:
    """Validate a site pack against the contract."""
    try:
        result = check(site_id)
    except (SiteCheckError, FileNotFoundError) as exc:
        typer.echo(f"fail: {exc}", err=True)
        raise typer.Exit(code=1)
    typer.echo(result.summary())
