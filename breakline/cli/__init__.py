"""Breakline command-line interface."""

from __future__ import annotations

import typer

from breakline.cli import baseline as baseline_cli
from breakline.cli import bench as bench_cli
from breakline.cli import session as session_cli
from breakline.cli import sim as sim_cli
from breakline.cli import site as site_cli

app = typer.Typer(help="Breakline command-line interface.", no_args_is_help=True)
app.add_typer(site_cli.site_app, name="site")
app.add_typer(sim_cli.sim_app, name="sim")
app.add_typer(bench_cli.bench_app, name="bench")
app.add_typer(session_cli.session_app, name="session")
app.command(name="validate")(sim_cli.validate)
app.command(name="robust")(sim_cli.robust)
app.command(name="verify")(sim_cli.verify)
app.command(name="baseline")(baseline_cli.baseline)
app.command(name="serve")(session_cli.serve)
app.command(name="export")(session_cli.export)
