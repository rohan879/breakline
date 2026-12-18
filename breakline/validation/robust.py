"""Rank stability of a session's top schemes under parameter perturbation.

ENGINE §7, EVALUATION §2.3. The session's top k feasible screen runs plus
b-nothing are re-run on the screen window under the 27 perturbations of
manning n, bed offset and inflow scale; impacts are recomputed with the
perturbed b-nothing run as the baseline. Schemes are ranked per perturbation
with ``rank_key`` (feasible, then score) and the ``_screen_top`` canonical-key
tie-break, not by protected count.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from statistics import median

from scipy.stats import kendalltau

from breakline.ai.proposer import canonical_key
from breakline.contracts import Brief, RunMetrics, RunRecord
from breakline.engine.batch import simulate_batch
from breakline.engine.solver import DEFAULT_FRAMES, ParamOverrides, RunOutput
from breakline.impacts.metrics import baseline_state, evaluate
from breakline.impacts.score import rank_key
from breakline.schemes.compiler import compile_scheme
from breakline.sites.sitepack import load
from breakline.validation.verify import load_session

WINDOW = "screen"
MANNING_NS = (0.030, 0.035, 0.040)
BED_DELTAS_M = (-0.4, 0.0, 0.4)
INFLOW_SCALES = (0.9, 1.0, 1.1)
NOMINAL_MANNING_N = 0.035


def perturbations() -> tuple[ParamOverrides, ...]:
    return tuple(
        ParamOverrides(manning_n=n, bed_delta_m=d, inflow_scale=s)
        for n in MANNING_NS
        for d in BED_DELTAS_M
        for s in INFLOW_SCALES
    )


def _perturbation_dict(overrides: ParamOverrides) -> dict:
    return {
        "manning_n": overrides.manning_n,
        "bed_delta_m": overrides.bed_delta_m,
        "inflow_scale": overrides.inflow_scale,
    }


PERTURBATIONS = perturbations()
NOMINAL_INDEX = next(
    index
    for index, item in enumerate(PERTURBATIONS)
    if item.manning_n == NOMINAL_MANNING_N
    and item.bed_delta_m == 0.0
    and item.inflow_scale == 1.0
)


@dataclass(frozen=True)
class _Ranked:
    """Just enough of a RunRecord for rank_key."""

    metrics: RunMetrics
    simulated: bool = True


def _order(
    run_ids: list[str], canonical: dict[str, str], row: dict[str, RunMetrics]
) -> list[str]:
    """Descending rank_key order, ties broken by canonical key (as _screen_top)."""
    ordered = sorted(run_ids, key=lambda run_id: canonical[run_id])
    ordered.sort(key=lambda run_id: rank_key(_Ranked(row[run_id])), reverse=True)
    return ordered


def summarise(
    run_ids: list[str],
    canonical: dict[str, str],
    rows: list[dict[str, RunMetrics]],
    nominal_index: int,
) -> dict:
    """Per-scheme protected min/median/max, top-stays-first share, tau median."""
    nominal_order = _order(run_ids, canonical, rows[nominal_index])
    top = nominal_order[0]
    nominal_positions = [nominal_order.index(run_id) for run_id in run_ids]

    stays_first = 0
    taus: list[float] = []
    for row in rows:
        order = _order(run_ids, canonical, row)
        if order[0] == top:
            stays_first += 1
        if len(run_ids) < 2:
            taus.append(1.0)
        else:
            positions = [order.index(run_id) for run_id in run_ids]
            taus.append(float(kendalltau(nominal_positions, positions).statistic))

    schemes = []
    for run_id in run_ids:
        values = [row[run_id].properties_protected for row in rows]
        schemes.append(
            {
                "run_id": run_id,
                "protected_min": min(values),
                "protected_median": median(values),
                "protected_max": max(values),
            }
        )
    return {
        "top_stays_first_share": stays_first / len(rows),
        "kendall_tau_median": median(taus),
        "schemes": schemes,
    }


def _top_schemes(records: list[RunRecord], top: int) -> list[RunRecord]:
    """The session's top feasible screen runs, ordered as the session ranks them."""
    feasible = [
        record
        for record in records
        if record.window == WINDOW
        and record.run_id != "b-nothing"
        and record.simulated
        and record.metrics is not None
        and record.metrics.feasible
    ]
    feasible.sort(key=lambda r: (-r.metrics.score, canonical_key(r.scheme)))
    return feasible[:top]


def robust_session(session_dir: Path, top: int = 4) -> dict:
    """Re-run the session's top schemes under the 27 perturbations (screen)."""
    info, events = load_session(session_dir)
    site = load(info.site_id)
    if site.manifest.manning_n != NOMINAL_MANNING_N:
        raise ValueError(
            f"site {info.site_id} manning_n {site.manifest.manning_n} is not the "
            f"nominal {NOMINAL_MANNING_N}; the perturbation grid assumes it"
        )
    brief: Brief = info.brief
    if brief.event_id not in site.events:
        raise ValueError(f"unknown event: {brief.event_id}")
    event = site.events[brief.event_id]

    records = [
        event_item.record for event_item in events if event_item.type == "run.completed"
    ]
    chosen = _top_schemes(records, top)
    if not chosen:
        raise ValueError("session has no feasible simulated screen runs")
    compiled = [compile_scheme(site, record.scheme) for record in chosen]
    run_ids = [record.run_id for record in chosen]
    canonical = {record.run_id: canonical_key(record.scheme) for record in chosen}

    rows: list[dict[str, RunMetrics]] = []
    per_perturbation: list[dict] = []
    for overrides in PERTURBATIONS:
        # Index 0 is the perturbed b-nothing run that supplies the baseline.
        outputs: list[RunOutput] = simulate_batch(
            site,
            event,
            WINDOW,
            [None, *(item.dem for item in compiled)],
            uplift_pct=brief.climate_uplift_pct,
            # Same frame sampling as the session pipeline, so the outflow peak matches.
            n_frames=DEFAULT_FRAMES[WINDOW],
            overrides=overrides,
        )
        base_out = outputs[0]
        if base_out.unstable:
            raise ValueError(
                f"unstable baseline run for perturbation "
                f"{_perturbation_dict(overrides)}"
            )
        base = baseline_state(site, base_out)
        row: dict[str, RunMetrics] = {}
        for run_id, item, out in zip(run_ids, compiled, outputs[1:], strict=True):
            if out.unstable:
                raise ValueError(
                    f"unstable run {run_id} for perturbation "
                    f"{_perturbation_dict(overrides)}"
                )
            metrics, _diagnostics = evaluate(site, brief, item, out, base)
            row[run_id] = metrics
        rows.append(row)
        per_perturbation.append(
            {
                **_perturbation_dict(overrides),
                "protected": {
                    run_id: metrics.properties_protected
                    for run_id, metrics in row.items()
                },
                "ranking": _order(run_ids, canonical, row),
            }
        )

    summary = summarise(run_ids, canonical, rows, NOMINAL_INDEX)
    by_id = {item["run_id"]: item for item in summary["schemes"]}
    schemes = [
        {
            **by_id[run_id],
            "scheme_id": record.scheme.scheme_id,
            "protected_nominal": rows[NOMINAL_INDEX][run_id].properties_protected,
        }
        for run_id, record in zip(run_ids, chosen, strict=True)
    ]
    return {
        "session_id": info.session_id,
        "site_id": info.site_id,
        "event_id": brief.event_id,
        "window": WINDOW,
        "climate_uplift_pct": brief.climate_uplift_pct,
        "top": top,
        "perturbations": [_perturbation_dict(item) for item in PERTURBATIONS],
        "top_stays_first_share": summary["top_stays_first_share"],
        "kendall_tau_median": summary["kendall_tau_median"],
        "schemes": schemes,
        "per_perturbation": per_perturbation,
    }
