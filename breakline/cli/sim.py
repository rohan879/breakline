"""Simulation, validation and verification commands (owner A)."""

from __future__ import annotations

import json
import os
import platform
import re
import socket
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import typer

from breakline.cli._common import not_implemented
from breakline.config import get_settings
from breakline.contracts import Scheme, WindowName
from breakline.engine.batch import simulate_batch
from breakline.engine.solver import EngineError, engine_version, simulate
from breakline.schemes.compiler import CompiledScheme, compile_scheme
from breakline.sites.sitepack import SitePack, load
from breakline.validation.robust import robust_session
from breakline.validation.validate import validate_site
from breakline.validation.verify import SessionFormatError, verify_session

sim_app = typer.Typer(help="Run simulations and engine checks.")

REPO_ROOT = Path(__file__).resolve().parents[2]
RESULTS_DIR = REPO_ROOT / "bench" / "results"
WET_DEPTH_M = 0.10


def _load_site_or_exit(site_id: str) -> SitePack:
    try:
        return load(site_id)
    except FileNotFoundError:
        typer.echo(f"unknown site: {site_id}", err=True)
        raise typer.Exit(code=1)


def _event_or_exit(site: SitePack, event_id: str):
    if event_id not in site.events:
        available = ", ".join(site.manifest.events)
        typer.echo(f"unknown event: {event_id} (available: {available})", err=True)
        raise typer.Exit(code=1)
    return site.events[event_id]


def _window_or_exit(window: str) -> WindowName:
    if window not in ("screen", "full"):
        typer.echo(f"unknown window: {window} (screen or full)", err=True)
        raise typer.Exit(code=2)
    return window  # type: ignore[return-value]


def _host_slug() -> str:
    slug = re.sub(r"[^A-Za-z0-9_.-]+", "_", socket.gethostname()).strip("_")
    return slug or "host"


def _cpu_model() -> str:
    try:
        if sys.platform == "darwin":
            return subprocess.check_output(
                ["sysctl", "-n", "machdep.cpu.brand_string"], text=True
            ).strip()
        for line in Path("/proc/cpuinfo").read_text(encoding="utf-8").splitlines():
            if line.lower().startswith("model name"):
                return line.split(":", 1)[1].strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return platform.processor() or "unknown"


def _echo_run(
    site: SitePack,
    event_id: str,
    window: WindowName,
    uplift: float,
    out,
    label: str,
) -> None:
    wet = int(np.count_nonzero(~site.channel & (out.max_depth >= WET_DEPTH_M)))
    parts = [
        f"max depth {float(out.max_depth.max()):.3f} m",
        f"wet cells {wet}",
        f"downstream stage max {out.down_stage_max_m:.3f} m",
        f"mass error {out.mass_error_pct:.4f} %",
        f"wall {out.wall_s:.3f} s",
        f"unstable {'yes' if out.unstable else 'no'}",
    ]
    try:
        from breakline.impacts.metrics import building_state
    except ImportError:
        pass
    else:
        units = np.array([b["units"] for b in site.buildings], dtype=np.int64)
        state = building_state(site, out.max_depth)
        parts.append(f"properties affected {int(units[state.affected].sum())}")
        parts.append(f"properties flooded {int(units[state.flooded].sum())}")
    typer.echo(
        f"{label} ({event_id}, {window}, uplift {uplift:g}%): " + ", ".join(parts)
    )


@sim_app.command("run")
def run(
    site_id: str = typer.Argument(..., help="Site ID."),
    event: str = typer.Option(..., "--event", help="Event ID."),
    window: str = typer.Option("screen", "--window", help="screen or full."),
    scheme: Path | None = typer.Option(None, "--scheme", help="Scheme JSON file."),
    uplift: float = typer.Option(0.0, "--uplift", help="Climate uplift percent."),
    out: Path | None = typer.Option(None, "--out", help="Output .blf.gz file."),
) -> None:
    """Run one simulation."""
    if out is not None:
        # The frame codec lands in P1-A3.
        not_implemented()
    site = _load_site_or_exit(site_id)
    ev = _event_or_exit(site, event)
    window = _window_or_exit(window)

    compiled: CompiledScheme | None = None
    if scheme is not None:
        try:
            scheme_model = Scheme.model_validate(
                json.loads(scheme.read_text(encoding="utf-8"))
            )
        except (OSError, ValueError) as exc:
            typer.echo(f"cannot read scheme {scheme}: {exc}", err=True)
            raise typer.Exit(code=1)
        compiled = compile_scheme(site, scheme_model)
        for diag in compiled.diagnostics:
            typer.echo(f"diagnostic [{diag.severity}] {diag.code}: {diag.message}")

    try:
        base = simulate(site, ev, window, uplift_pct=uplift)
    except (EngineError, ValueError) as exc:
        typer.echo(f"engine error: {exc}", err=True)
        raise typer.Exit(code=1)
    _echo_run(site, event, window, uplift, base, "b-nothing")

    if compiled is None:
        return
    try:
        run_out = simulate(site, ev, window, dem=compiled.dem, uplift_pct=uplift)
    except (EngineError, ValueError) as exc:
        typer.echo(f"engine error: {exc}", err=True)
        raise typer.Exit(code=1)
    _echo_run(site, event, window, uplift, run_out, "scheme")

    try:
        from breakline.impacts.economics import cost_scheme
        from breakline.impacts.metrics import building_state
    except ImportError:
        return
    units = np.array([b["units"] for b in site.buildings], dtype=np.int64)
    base_state = building_state(site, base.max_depth)
    run_state = building_state(site, run_out.max_depth)
    protected = int(units[base_state.flooded & ~run_state.flooded].sum())
    newly = int(units[~base_state.flooded & run_state.flooded].sum())
    cost = cost_scheme(site, compiled)
    typer.echo(
        f"scheme {compiled.scheme_id}: properties protected {protected}, "
        f"newly flooded {newly}, cost £{cost:,.0f}, "
        f"feasible {'yes' if compiled.feasible else 'no'}"
    )


@sim_app.command("bench")
def bench(
    site_id: str = typer.Argument(..., help="Site ID."),
    n: int = typer.Option(16, "--n", help="Number of schemes."),
    window: str = typer.Option("screen", "--window", help="screen or full."),
    reps: int = typer.Option(5, "--reps", help="Repetitions."),
) -> None:
    """Measure engine timing."""
    if n < 1 or reps < 1:
        typer.echo("--n and --reps must be >= 1", err=True)
        raise typer.Exit(code=2)
    window = _window_or_exit(window)
    site = _load_site_or_exit(site_id)
    ev = site.events[site.manifest.default_event]
    dems = [site.dem] * n

    batch_s: list[float] = []
    for _ in range(reps):
        t0 = time.perf_counter()
        try:
            outs = simulate_batch(site, ev, window, dems)
        except (EngineError, ValueError) as exc:
            typer.echo(f"engine error: {exc}", err=True)
            raise typer.Exit(code=1)
        batch_s.append(time.perf_counter() - t0)
        if any(out.unstable for out in outs):
            typer.echo("unstable run in benchmark", err=True)
            raise typer.Exit(code=1)

    median_s = float(np.median(batch_s))
    p95_s = float(np.percentile(batch_s, 95))
    host = _host_slug()
    doc = {
        "site_id": site_id,
        "host": host,
        "window": window,
        "n": n,
        "reps": reps,
        "cpu_model": _cpu_model(),
        "cores": os.cpu_count(),
        "os": platform.platform(),
        "engine_version": engine_version(),
        "sim_workers": get_settings().sim_workers,
        "batch_s": batch_s,
        "median_s": median_s,
        "p95_s": p95_s,
    }
    path = RESULTS_DIR / f"engine_{site_id}_{host}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    typer.echo(
        f"{site_id} {window} n={n} reps={reps}: "
        f"median {median_s:.3f} s, p95 {p95_s:.3f} s"
    )
    typer.echo(f"wrote {path}")


def validate(
    site_id: str = typer.Argument(..., help="Site ID."),
    window: str = typer.Option("full", "--window", help="screen or full."),
) -> None:
    """Validate the engine against recorded outlines."""
    window_name = _window_or_exit(window)
    site = _load_site_or_exit(site_id)
    try:
        report = validate_site(site, window_name)
    except (EngineError, ValueError, OSError) as exc:
        typer.echo(f"validation error: {exc}", err=True)
        raise typer.Exit(code=1)

    for item in report["windows"][window_name]["events"]:
        gauge_error = item["gauge_peak_error_m"]
        gauge_text = "n/a" if gauge_error is None else f"{gauge_error:+.3f} m"
        typer.echo(
            f"{item['event_id']} ({window_name}): CSI {item['csi']:.4f}, "
            f"hit rate {item['hit_rate']:.4f}, "
            f"false alarm ratio {item['false_alarm_ratio']:.4f}, "
            f"bias {item['bias']:.4f}, gauge peak error {gauge_text}, "
            f"mass error {item['mass_error_pct']:.4f} %, "
            f"plane CSI {item['plane_csi']:.4f}"
        )
    typer.echo(f"wrote {RESULTS_DIR / f'validation_{site_id}.json'}")

    primary = report["primary_event"]
    if primary is not None and window_name == "full":
        primary_result = next(
            item
            for item in report["windows"]["full"]["events"]
            if item["event_id"] == primary
        )
        if primary_result["csi"] is None or primary_result["csi"] < 0.60:
            typer.echo(
                f"validation failed: {primary} full-window CSI is below 0.60",
                err=True,
            )
            raise typer.Exit(code=1)
    if primary is not None and {"screen", "full"} <= set(report["windows"]):
        by_window = {
            name: next(
                item
                for item in report["windows"][name]["events"]
                if item["event_id"] == primary
            )
            for name in ("screen", "full")
        }
        if by_window["screen"]["csi"] < by_window["full"]["csi"] - 0.05:
            typer.echo(
                "screen CSI is more than 0.05 below full CSI; "
                "member B must set screen_hours: 9 and rebuild the pack",
                err=True,
            )


def robust(
    session_dir: Path = typer.Argument(..., help="Session directory."),
    top: int = typer.Option(4, "--top", help="Number of top runs."),
    out: Path | None = typer.Option(None, "--out", help="Output JSON file."),
) -> None:
    """Rank stability under parameter perturbation."""
    try:
        report = robust_session(session_dir, top=top)
    except (SessionFormatError, FileNotFoundError, EngineError, ValueError) as exc:
        typer.echo(f"robust error: {exc}", err=True)
        raise typer.Exit(code=2)
    for item in report["schemes"]:
        typer.echo(
            f"{item['run_id']}: protected {item['protected_min']}–"
            f"{item['protected_max']} (median {item['protected_median']})"
        )
    typer.echo(
        f"{report['session_id']}: top scheme stays first in "
        f"{report['top_stays_first_share']:.1%} of {len(report['perturbations'])} "
        f"perturbations, median Kendall tau {report['kendall_tau_median']:.3f}"
    )
    path = (
        out if out is not None else RESULTS_DIR / f"robust_{report['session_id']}.json"
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8"
    )
    typer.echo(f"wrote {path}")


def verify(
    session_dir: Path = typer.Argument(..., help="Session directory or replay."),
    out: Path | None = typer.Option(None, "--out", help="Output JSON file."),
) -> None:
    """Re-simulate every run in a session or replay."""
    try:
        report = verify_session(session_dir)
    except (SessionFormatError, FileNotFoundError, EngineError, ValueError) as exc:
        typer.echo(f"verify error: {exc}", err=True)
        raise typer.Exit(code=2)

    rows = [("run_id", "status", "detail")] + [
        (
            item["run_id"],
            "ok" if item["ok"] else "MISMATCH",
            "; ".join(item["problems"]),
        )
        for item in report["details"]
    ]
    width = max(len(row[0]) for row in rows)
    for run_id, status, detail in rows:
        line = f"{run_id:<{width}}  {status:<8}  {detail}".rstrip()
        typer.echo(line)
    typer.echo(
        f"{report['session_id']}: {report['runs']} runs, "
        f"{report['mismatches']} mismatches"
    )
    if out is not None:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(
            json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8"
        )
        typer.echo(f"wrote {out}")
    if not report["ok"]:
        raise typer.Exit(code=1)
