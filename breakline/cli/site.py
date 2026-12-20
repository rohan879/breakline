"""Site-pack commands (owner B)."""

from __future__ import annotations

import typer

from breakline.sites.build import build as build_site
from breakline.sites.build.scenery import build_scenery
from breakline.sites.build.tiny import build_tiny
from breakline.sites.check import SiteCheckError, check
from breakline.sites.config_model import config_path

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
    if not config_path(site_id).is_file():
        typer.echo(f"unknown site: {site_id}", err=True)
        raise typer.Exit(code=1)
    out = build_site(site_id, refresh=refresh, scenery=True)
    typer.echo(f"built {out}")


@site_app.command("scenery")
def scenery(
    site_id: str = typer.Argument(..., help="Site ID."),
    refresh: bool = typer.Option(False, "--refresh", help="Refetch cached raw data."),
) -> None:
    """Write sitepacks/<site_id>/web/scenery.json (trees, heights, roads, bridge, hills)."""
    if not config_path(site_id).is_file():
        typer.echo(f"unknown site: {site_id}", err=True)
        raise typer.Exit(code=1)
    out = build_scenery(site_id, refresh=refresh)
    typer.echo(f"built {out}")


@site_app.command("check")
def check_cmd(site_id: str = typer.Argument(..., help="Site ID.")) -> None:
    """Validate a site pack against the contract."""
    try:
        result = check(site_id)
    except (SiteCheckError, FileNotFoundError) as exc:
        typer.echo(f"fail: {exc}", err=True)
        raise typer.Exit(code=1)
    typer.echo(result.summary())
