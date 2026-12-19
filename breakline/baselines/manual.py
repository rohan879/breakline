"""Manual arm: interactive submissions from a person (IMPACTS §6)."""

from __future__ import annotations

import shlex
from collections.abc import Callable, Iterable
from pathlib import Path

from breakline.baselines.common import BaselineSession, baseline_arm, scheme_key
from breakline.contracts import (
    Brief,
    Diagnostic,
    Event,
    RunRecord,
    Scheme,
    SchemeOrigin,
)
from breakline.sites.sitepack import SitePack

VERIFY_TOP = 4


def load_scheme(path: str) -> tuple[Scheme | None, str | None]:
    """Read one scheme file; return (scheme, None) or (None, parse error)."""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError as exc:
        return None, f"{path}: {exc}"
    try:
        scheme = Scheme.model_validate_json(text)
    except ValueError as exc:
        return None, f"{path}: {exc}"
    return scheme.model_copy(update={"origin": SchemeOrigin(kind="user")}), None


def _format_run(record: RunRecord) -> str:
    diagnostics = "; ".join(
        f"[{diag.severity}] {diag.code}: {diag.message}" for diag in record.diagnostics
    )
    if record.metrics is None:
        return (
            f"{record.run_id}: infeasible (not simulated); "
            f"diagnostics: {diagnostics or 'none'}"
        )
    metrics = record.metrics
    prefix = record.run_id if record.simulated else f"{record.run_id} (duplicate)"
    return (
        f"{prefix}: feasible {'yes' if metrics.feasible else 'no'}, "
        f"score {metrics.score:.3f}, "
        f"properties protected {metrics.properties_protected}, "
        f"newly flooded {metrics.properties_newly_flooded}, "
        f"cost £{metrics.cost_gbp:,.0f}; diagnostics: {diagnostics or 'none'}"
    )


def run_manual(
    site: SitePack,
    brief: Brief,
    event: Event,
    root: Path,
    lines: Iterable[str],
    *,
    participant: str | None = None,
    echo: Callable[[str], object] = print,
) -> Path:
    """Write the manual-arm session, reading submissions line by line."""
    arm = baseline_arm(
        "manual",
        rounds=0,
        schemes_per_call=1,
        verify_top=VERIFY_TOP,
    )
    title = "Manual arm" if participant is None else f"Manual arm ({participant})"
    session = BaselineSession(root, brief, arm, title, site, event)
    session.start()
    candidates: list[RunRecord] = []
    # Canonical scheme key -> the first run that evaluated it.
    assert session.screen_scheme is not None and session.screen_record is not None
    evaluated: dict[str, RunRecord] = {
        scheme_key(session.screen_scheme): session.screen_record
    }
    next_index = 0
    round_ = 0
    for raw in lines:
        line = raw.strip()
        if not line:
            continue
        if line == "done":
            break
        round_ += 1
        session.begin_round(round_)
        schemes: list[Scheme] = []
        parse_errors: list[str] = []
        for path in shlex.split(line):
            scheme, error = load_scheme(path)
            if error is not None:
                parse_errors.append(error)
                echo(f"parse error: {error}")
            elif scheme is not None:
                schemes.append(scheme)
        session.propose(round_, schemes, parse_errors=parse_errors)
        records: list[RunRecord] = []
        fresh: list[Scheme] = []
        fresh_ids: list[str] = []
        duplicates: list[tuple[Scheme, str, RunRecord]] = []
        for scheme in schemes:
            run_id = f"m{next_index:04}"
            next_index += 1
            original = evaluated.get(scheme_key(scheme))
            if original is not None:
                duplicates.append((scheme, run_id, original))
            else:
                fresh.append(scheme)
                fresh_ids.append(run_id)
        for record in session.evaluate(round_, fresh, fresh_ids):
            evaluated[scheme_key(record.scheme)] = record
            records.append(record)
            echo(_format_run(record))
        for scheme, run_id, original in duplicates:
            duplicate = RunRecord(
                run_id=run_id,
                scheme=scheme,
                event_id=event.event_id,
                window="screen",
                climate_uplift_pct=brief.climate_uplift_pct,
                simulated=False,
                metrics=original.metrics,
                element_stats=original.element_stats,
                diagnostics=[
                    Diagnostic(
                        code="duplicate",
                        severity="info",
                        source="session",
                        message=f"Duplicate of {original.run_id}",
                    )
                ],
                frames_file=original.frames_file,
                flooded_buildings=original.flooded_buildings,
            )
            duplicate = session.complete(duplicate, None, round_)
            records.append(duplicate)
            echo(_format_run(duplicate))
        candidates.extend(records)
        session.end_round(round_, records)
    shortlist = session.verify(candidates, VERIFY_TOP)
    session.finish(shortlist)
    return session.path
