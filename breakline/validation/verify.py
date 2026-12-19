"""Re-simulate every logged run and compare with the recorded results (ENGINE §7)."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
from pydantic import TypeAdapter

from breakline.ai.proposer import canonical_key
from breakline.contracts import (
    Brief,
    Diagnostic,
    RunMetrics,
    RunRecord,
    SessionEvent,
    SessionInfo,
    WindowName,
)
from breakline.engine import frames
from breakline.engine.solver import DEFAULT_FRAMES, EngineError, simulate
from breakline.impacts.metrics import (
    BaselineState,
    baseline_state,
    building_state,
    evaluate,
    flooded_building_ids,
)
from breakline.schemes.compiler import compile_scheme
from breakline.sites.sitepack import SitePack, load

WET_DEPTH_M = 0.10
MIN_IOU = 0.99
MAX_BUILDING_CHANGE_FRACTION = 0.01
# damage_avoided_gbp is a difference of two large damage values, so cross-build
# float noise scales with damage_gbp rather than with the difference itself.
DAMAGE_SCALE_TOL_FRACTION = 1e-3

COUNT_FIELDS = (
    "properties_affected",
    "properties_flooded",
    "properties_protected",
    "priority_protected",
    "properties_newly_flooded",
)
BOOL_FIELDS = ("within_budget", "feasible")
FLOAT_FIELDS = (
    "newly_wet_area_m2",
    "deeper_area_m2",
    "downstream_stage_change_m",
    "cost_gbp",
    "damage_gbp",
    "damage_avoided_gbp",
    "benefit_cost_ratio",
    "score",
    "mass_error_pct",
    "csi",
)

_EVENT = TypeAdapter(SessionEvent)


class SessionFormatError(ValueError):
    """The directory is not a readable session or replay."""


def load_session(session_dir: Path) -> tuple[SessionInfo, list[SessionEvent]]:
    info_path = session_dir / "session.json"
    events_path = session_dir / "events.jsonl"
    if not info_path.is_file() or not events_path.is_file():
        raise SessionFormatError(
            f"not a session or replay directory: {session_dir} "
            "(expected session.json and events.jsonl)"
        )
    try:
        info = SessionInfo.model_validate_json(info_path.read_bytes())
        events = [
            _EVENT.validate_json(line)
            for line in events_path.read_bytes().splitlines()
            if line.strip()
        ]
    except ValueError as exc:
        raise SessionFormatError(f"cannot read session {session_dir}: {exc}") from exc
    return info, events


def _diag_key(diag: Diagnostic) -> tuple:
    return (diag.code, diag.severity, diag.source, diag.element_index)


def _compare_diagnostics(
    recorded: list[Diagnostic], recompiled: list[Diagnostic]
) -> list[str]:
    recorded_keys = [_diag_key(d) for d in recorded]
    recompiled_keys = [_diag_key(d) for d in recompiled]
    if recorded_keys == recompiled_keys:
        return []
    return [
        f"diagnostics differ: recorded {recorded_keys}, recompiled {recompiled_keys}"
    ]


def _float_tolerance(recorded: RunMetrics, name: str, recorded_value: float) -> float:
    tolerance = max(0.01, 0.01 * abs(recorded_value))
    damage_tolerance = DAMAGE_SCALE_TOL_FRACTION * abs(recorded.damage_gbp)
    if name == "damage_avoided_gbp":
        tolerance = max(tolerance, damage_tolerance)
    elif name == "benefit_cost_ratio" and recorded.cost_gbp > 0:
        tolerance = max(tolerance, damage_tolerance / recorded.cost_gbp)
    return tolerance


def _float_within_tolerance(
    recorded: RunMetrics, name: str, recorded_value: float, recomputed_value: float
) -> bool:
    if math.isnan(recorded_value) or math.isnan(recomputed_value):
        return math.isnan(recorded_value) and math.isnan(recomputed_value)
    if not (math.isfinite(recorded_value) and math.isfinite(recomputed_value)):
        return recorded_value == recomputed_value
    tolerance = _float_tolerance(recorded, name, recorded_value)
    return abs(recomputed_value - recorded_value) <= tolerance


def _compare_metrics(recorded: RunMetrics, recomputed: RunMetrics) -> list[str]:
    problems: list[str] = []
    for name in COUNT_FIELDS:
        old = getattr(recorded, name)
        new = getattr(recomputed, name)
        if abs(new - old) > max(2.0, 0.02 * abs(old)):
            problems.append(f"{name}: recorded {old}, recomputed {new}")
    for name in BOOL_FIELDS:
        old = getattr(recorded, name)
        new = getattr(recomputed, name)
        if old != new:
            problems.append(f"{name}: recorded {old}, recomputed {new}")
    for name in FLOAT_FIELDS:
        old = getattr(recorded, name)
        new = getattr(recomputed, name)
        if old is None or new is None:
            if old != new:
                problems.append(f"{name}: recorded {old}, recomputed {new}")
        elif not _float_within_tolerance(recorded, name, old, new):
            problems.append(f"{name}: recorded {old}, recomputed {new}")
    return problems


def _frames_path(session_dir: Path, frames_file: str) -> Path:
    root = session_dir.resolve()
    path = (session_dir / frames_file).resolve()
    if not path.is_relative_to(root):
        raise ValueError(f"frames file escapes the session directory: {frames_file}")
    return path


def _compare_frames(
    site: SitePack, session_dir: Path, record: RunRecord, out_max_depth: np.ndarray
) -> list[str]:
    if record.frames_file is None:
        return []
    path = _frames_path(session_dir, record.frames_file)
    if not path.is_file():
        return [f"frames file is missing: {record.frames_file}"]
    header, _frames, stored_q, _footprint = frames.decode(path.read_bytes())
    grid = site.manifest.grid
    if (header.rows, header.cols) != (grid.rows, grid.cols):
        return [
            f"frames grid {(header.rows, header.cols)} does not match site "
            f"{(grid.rows, grid.cols)}"
        ]
    stored_depth = stored_q.astype(np.float64) * header.depth_step_m
    stored_wet = stored_depth >= WET_DEPTH_M - 1e-9
    # Quantise the re-simulated depth the same way as the stored frames so the
    # comparison does not depend on which side of the 0.10 m threshold rounding
    # places a shallow cell.
    sim_q = frames.quantise(out_max_depth, header.depth_step_m)
    sim_wet = sim_q.astype(np.float64) * header.depth_step_m >= WET_DEPTH_M - 1e-9
    union = int(np.count_nonzero(stored_wet | sim_wet))
    iou = 1.0 if union == 0 else int(np.count_nonzero(stored_wet & sim_wet)) / union
    problems: list[str] = []
    if iou < MIN_IOU:
        problems.append(f"max-depth wet IoU {iou:.4f} is below {MIN_IOU}")
    stored_state = building_state(site, stored_depth)
    sim_depth = sim_q.astype(np.float64) * header.depth_step_m
    sim_state = building_state(site, sim_depth)
    changed = int(np.count_nonzero(stored_state.flooded != sim_state.flooded))
    total = int(stored_state.flooded.size)
    if total and changed / total > MAX_BUILDING_CHANGE_FRACTION:
        problems.append(
            f"{changed} of {total} buildings changed flooded status "
            f"(limit {MAX_BUILDING_CHANGE_FRACTION:.0%})"
        )
    return problems


def _baseline(
    site: SitePack,
    event_id: str,
    window: WindowName,
    uplift_pct: float,
    cache: dict[tuple[str, str, float], BaselineState],
) -> BaselineState:
    key = (event_id, window, float(uplift_pct))
    if key not in cache:
        # Same frame sampling as the session pipeline, so the outflow peak matches.
        out = simulate(
            site,
            site.events[event_id],
            window,
            uplift_pct=uplift_pct,
            n_frames=DEFAULT_FRAMES[window],
        )
        if out.unstable:
            raise EngineError(f"unstable baseline run for {event_id} ({window})")
        cache[key] = baseline_state(site, out)
    return cache[key]


def _verify_record(
    site: SitePack,
    session_dir: Path,
    brief: Brief,
    record: RunRecord,
    baselines: dict[tuple[str, str, float], BaselineState],
) -> list[str]:
    if record.event_id not in site.events:
        return [f"unknown event: {record.event_id}"]
    compiled = compile_scheme(site, record.scheme)
    if not record.simulated:
        return _compare_diagnostics(record.diagnostics, compiled.diagnostics)

    problems: list[str] = []
    if not compiled.feasible:
        problems.append(
            "recompiled scheme is infeasible: "
            + ", ".join(
                d.code for d in compiled.diagnostics if d.severity == "critical"
            )
        )
        return problems
    if record.metrics is None:
        return ["simulated run has no recorded metrics"]
    try:
        base = _baseline(
            site, record.event_id, record.window, record.climate_uplift_pct, baselines
        )
        out = simulate(
            site,
            site.events[record.event_id],
            record.window,
            dem=compiled.dem,
            uplift_pct=record.climate_uplift_pct,
            n_frames=DEFAULT_FRAMES[record.window],
        )
    except (EngineError, ValueError) as exc:
        return [f"re-simulation failed: {exc}"]
    if out.unstable:
        return ["re-simulation is unstable"]
    recomputed, _diagnostics = evaluate(site, brief, compiled, out, base)
    problems.extend(_compare_metrics(record.metrics, recomputed))
    if record.flooded_buildings is not None and record.flooded_buildings != (
        flooded_building_ids(site, out.max_depth)
    ):
        problems.append("flooded_buildings differ from the re-simulation")
    problems.extend(_compare_frames(site, session_dir, record, out.max_depth))
    return problems


DUPLICATE_PREFIX = "Duplicate of "


def _is_duplicate(record: RunRecord) -> bool:
    return any(d.code == "duplicate" for d in record.diagnostics)


def _verify_duplicate(
    site: SitePack, record: RunRecord, earlier: dict[str, RunRecord]
) -> list[str]:
    """A duplicate reuses an earlier evaluation of the same scheme (AI §4)."""
    if record.simulated or len(record.diagnostics) != 1:
        return ["duplicate must be unsimulated with exactly one diagnostic"]
    diag = record.diagnostics[0]
    if (diag.severity, diag.source) != ("info", "session") or not (
        diag.message.startswith(DUPLICATE_PREFIX)
    ):
        return [f"malformed duplicate diagnostic: {diag.message!r}"]
    original_id = diag.message.removeprefix(DUPLICATE_PREFIX)
    original = earlier.get(original_id)
    if original is None:
        return [f"original {original_id} is not recorded before the duplicate"]
    if _is_duplicate(original):
        return [f"original {original_id} is itself a duplicate"]

    problems: list[str] = []
    for name in (
        "event_id",
        "window",
        "climate_uplift_pct",
        "metrics",
        "frames_file",
        "flooded_buildings",
    ):
        if getattr(record, name) != getattr(original, name):
            problems.append(f"{name} differs from original {original_id}")
    if canonical_key(record.scheme) != canonical_key(original.scheme):
        problems.append(f"canonical scheme differs from original {original_id}")
    mine = compile_scheme(site, record.scheme)
    theirs = compile_scheme(site, original.scheme)
    if not (
        np.array_equal(mine.dem, theirs.dem)
        and np.array_equal(mine.footprint, theirs.footprint)
    ):
        problems.append(f"compiled DEM differs from original {original_id}")
    return problems


def verify_session(session_dir: Path) -> dict:
    """Re-simulate every recorded run in a session or replay directory."""
    info, events = load_session(session_dir)
    site = load(info.site_id)
    baselines: dict[tuple[str, str, float], BaselineState] = {}
    earlier: dict[str, RunRecord] = {}
    details = []
    for event in events:
        if event.type != "run.completed":
            continue
        record = event.record
        if _is_duplicate(record):
            problems = _verify_duplicate(site, record, earlier)
        else:
            problems = _verify_record(site, session_dir, info.brief, record, baselines)
        earlier[record.run_id] = record
        details.append(
            {
                "run_id": record.run_id,
                "ok": not problems,
                "problems": problems,
            }
        )
    mismatches = sum(1 for item in details if not item["ok"])
    return {
        "session_id": info.session_id,
        "runs": len(details),
        "mismatches": mismatches,
        "ok": mismatches == 0,
        "details": details,
    }
