"""Baseline state and per-run metrics (IMPACTS §1–3)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import numpy as np

from breakline.contracts import Brief, Diagnostic, RunMetrics
from breakline.impacts.diagnostics import diagnostics
from breakline.impacts.economics import cost_scheme, damage_gbp
from breakline.impacts.score import feasibility, score_value
from breakline.schemes.compiler import CompiledScheme
from breakline.sites.sitepack import SitePack

if TYPE_CHECKING:
    from breakline.engine.solver import RunOutput

AFFECTED_DEPTH_M = 0.10
DEEPER_THRESHOLD_M = 0.05


@dataclass(frozen=True)
class BaselineState:
    """Computed once per (site, event, window, uplift) from the b-nothing run."""

    h_max: np.ndarray  # float32 [rows, cols]
    bld_flooded: np.ndarray  # bool [n_buildings]
    bld_depth: np.ndarray  # float32 [n_buildings], depth above ground (0 if dry)
    damage_gbp: float
    q_peak_m3s: float  # max of RunOutput.outflow_m3s
    down_stage_max_m: float


@dataclass(frozen=True)
class BuildingState:
    """Per-building flood state for one depth field (IMPACTS §2)."""

    h_b: np.ndarray  # max depth over the building's cells
    affected: np.ndarray  # h_b >= 0.10
    flooded: np.ndarray  # affected and wse > floor
    depth: np.ndarray  # max(0, wse - ground), 0 if dry


def building_state(site: SitePack, h_max: np.ndarray) -> BuildingState:
    """Compute per-building depth, affected and flooded flags from a depth field."""
    h = np.asarray(h_max, dtype=np.float64)
    z = np.asarray(site.dem, dtype=np.float64)
    ptr = site.building_cells.bld_ptr
    cells = site.building_cells.bld_cells
    n = len(ptr) - 1
    assert n == len(site.buildings)

    h_flat = h.ravel()[cells]
    counts = np.diff(ptr)
    nonempty = counts > 0
    starts = ptr[:-1][nonempty]

    h_b = np.zeros(n, dtype=np.float64)
    wse_b = np.full(n, -np.inf, dtype=np.float64)
    if starts.size:
        h_b[nonempty] = np.maximum.reduceat(h_flat, starts)
        wse_flat = np.where(
            h_flat >= AFFECTED_DEPTH_M, z.ravel()[cells] + h_flat, -np.inf
        )
        wse_b[nonempty] = np.maximum.reduceat(wse_flat, starts)

    ground = np.array([b["ground_m_aod"] for b in site.buildings], dtype=np.float64)
    floor = np.array([b["floor_m_aod"] for b in site.buildings], dtype=np.float64)

    affected = h_b >= AFFECTED_DEPTH_M
    defined = np.isfinite(wse_b)
    flooded = affected & defined & (wse_b > floor)
    depth = np.where(defined, np.maximum(0.0, wse_b - ground), 0.0)
    return BuildingState(h_b=h_b, affected=affected, flooded=flooded, depth=depth)


def flooded_building_ids(site: SitePack, h_max: np.ndarray) -> list[int]:
    """Indices of the buildings flooded by `h_max`, ascending (RunRecord.flooded_buildings)."""
    return np.flatnonzero(building_state(site, h_max).flooded).tolist()


def _q_peak(out: RunOutput) -> float:
    outflow = np.asarray(out.outflow_m3s, dtype=np.float64)
    return float(outflow.max()) if outflow.size else 0.0


def baseline_state(site: SitePack, out: RunOutput) -> BaselineState:
    """Compute the baseline state from the b-nothing run."""
    h_max = np.asarray(out.max_depth, dtype=np.float32)
    state = building_state(site, h_max)
    return BaselineState(
        h_max=h_max,
        bld_flooded=state.flooded,
        bld_depth=state.depth.astype(np.float32),
        damage_gbp=damage_gbp(site, state.depth),
        q_peak_m3s=_q_peak(out),
        down_stage_max_m=float(out.down_stage_max_m),
    )


def _rating(rating, q: float) -> float:
    # IMPACTS §3: Q <= 0 is treated as zero flow (the rating is fitted on Q > 0).
    return float(rating.z0 + rating.a * max(float(q), 0.0) ** rating.b)


def evaluate(
    site: SitePack,
    brief: Brief,
    compiled: CompiledScheme,
    out: RunOutput,
    base: BaselineState,
) -> tuple[RunMetrics, list[Diagnostic]]:
    """Evaluate one simulated, compiler-feasible run against the baseline (IMPACTS §3, §5)."""
    h = np.asarray(out.max_depth, dtype=np.float32)
    state = building_state(site, h)
    units = np.array([b["units"] for b in site.buildings], dtype=np.int64)

    protected_mask = base.bld_flooded & ~state.flooded
    newly_mask = ~base.bld_flooded & state.flooded

    priority = set(brief.priority_areas)
    in_priority = np.array(
        [b.get("area_id") in priority for b in site.buildings], dtype=bool
    )

    properties_affected = int(units[state.affected].sum())
    properties_flooded = int(units[state.flooded].sum())
    properties_protected = int(units[protected_mask].sum())
    priority_protected = int(units[protected_mask & in_priority].sum())
    properties_newly_flooded = int(units[newly_mask].sum())

    land = ~site.channel & ~compiled.footprint
    h64 = h.astype(np.float64)
    hb64 = np.asarray(base.h_max, dtype=np.float64)
    dx2 = float(site.manifest.grid.dx) ** 2
    newly_wet_area_m2 = (
        float(
            np.count_nonzero(
                land & (h64 >= AFFECTED_DEPTH_M) & (hb64 < AFFECTED_DEPTH_M)
            )
        )
        * dx2
    )
    deeper_area_m2 = (
        float(
            np.count_nonzero(
                land
                & (h64 >= AFFECTED_DEPTH_M)
                & (hb64 >= AFFECTED_DEPTH_M)
                & ((h64 - hb64) > DEEPER_THRESHOLD_M)
            )
        )
        * dx2
    )

    rating = site.manifest.rating
    if rating is not None:
        downstream_stage_change_m = _rating(rating, _q_peak(out)) - _rating(
            rating, base.q_peak_m3s
        )
    else:
        downstream_stage_change_m = float(out.down_stage_max_m) - base.down_stage_max_m

    cost = cost_scheme(site, compiled)
    damage = damage_gbp(site, state.depth)
    damage_avoided = base.damage_gbp - damage
    benefit_cost_ratio = damage_avoided / cost if cost > 0.0 else None

    within_budget, feasible = feasibility(
        cost_gbp=cost,
        properties_newly_flooded=properties_newly_flooded,
        downstream_stage_change_m=downstream_stage_change_m,
        budget_gbp=brief.budget_gbp,
        max_new_flooded_properties=brief.max_new_flooded_properties,
        max_downstream_rise_m=brief.max_downstream_rise_m,
        compiler_feasible=compiled.feasible,
    )
    score = score_value(
        properties_protected=properties_protected,
        priority_protected=priority_protected,
        properties_newly_flooded=properties_newly_flooded,
        newly_wet_area_m2=newly_wet_area_m2,
        downstream_stage_change_m=downstream_stage_change_m,
        cost_gbp=cost,
        budget_gbp=brief.budget_gbp,
    )

    metrics = RunMetrics(
        properties_affected=properties_affected,
        properties_flooded=properties_flooded,
        properties_protected=properties_protected,
        priority_protected=priority_protected,
        properties_newly_flooded=properties_newly_flooded,
        newly_wet_area_m2=newly_wet_area_m2,
        deeper_area_m2=deeper_area_m2,
        downstream_stage_change_m=downstream_stage_change_m,
        cost_gbp=cost,
        damage_gbp=damage,
        damage_avoided_gbp=damage_avoided,
        benefit_cost_ratio=benefit_cost_ratio,
        within_budget=within_budget,
        feasible=feasible,
        score=score,
        mass_error_pct=float(out.mass_error_pct),
        csi=None,
    )
    return metrics, diagnostics(site, brief, compiled, h, base, state, metrics)
