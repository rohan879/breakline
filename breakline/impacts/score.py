"""Score, feasibility and ranking (IMPACTS §5)."""

from __future__ import annotations

import math

from breakline.contracts import RunRecord


def score_value(
    *,
    properties_protected: int,
    priority_protected: int,
    properties_newly_flooded: int,
    newly_wet_area_m2: float,
    downstream_stage_change_m: float,
    cost_gbp: float,
    budget_gbp: float,
) -> float:
    """Session score: P − 3·newly_flooded − newly_wet/5000 − 50·max(0, rise) − cost/budget."""
    protected = properties_protected + priority_protected  # priority areas count twice
    return (
        protected
        - 3.0 * properties_newly_flooded
        - newly_wet_area_m2 / 5000.0
        - 50.0 * max(0.0, downstream_stage_change_m)
        - cost_gbp / budget_gbp
    )


def feasibility(
    *,
    cost_gbp: float,
    properties_newly_flooded: int,
    downstream_stage_change_m: float,
    budget_gbp: float,
    max_new_flooded_properties: int,
    max_downstream_rise_m: float,
    compiler_feasible: bool,
) -> tuple[bool, bool]:
    """Return (within_budget, feasible) per IMPACTS §5."""
    within_budget = cost_gbp <= budget_gbp
    feasible = (
        within_budget
        and properties_newly_flooded <= max_new_flooded_properties
        and downstream_stage_change_m <= max_downstream_rise_m
        and compiler_feasible
    )
    return within_budget, feasible


def rank_key(rec: RunRecord) -> tuple[bool, bool, float]:
    """Sort key for descending order: simulated, then feasible, then score."""
    if rec.metrics is None:
        return (rec.simulated, False, -math.inf)
    return (rec.simulated, rec.metrics.feasible, rec.metrics.score)
