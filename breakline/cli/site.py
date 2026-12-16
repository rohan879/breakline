"""Site-pack commands (owner B)."""

from __future__ import annotations

import typer

from breakline.cli._common import not_implemented

site_app = typer.Typer(help="Build and check site packs.")


@site_app.command("build")
def build(
    site_id: str = typer.Argument(..., help="Site ID."),
    refresh: bool = typer.Option(False, "--refresh", help="Refetch cached raw data."),
) -> None:
    """Fetch raw data and write sitepacks/<site_id>/."""
    not_implemented()


@site_app.command("check")
def check(site_id: str = typer.Argument(..., help="Site ID.")) -> None:
    """Validate a site pack against the contract."""
    not_implemented()
