"""NSGA-II baseline (IMPACTS §6)."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
from pydantic import TypeAdapter
from pymoo.algorithms.moo.nsga2 import NSGA2
from pymoo.core.problem import Problem

from breakline.baselines.common import (
    SCHEMES_PER_ROUND,
    BaselineSession,
    baseline_arm,
)
from breakline.baselines.random_search import (
    BANKS,
    KINDS,
    MAX_ATTEMPTS,
    MAX_HEIGHT_M,
    MAX_LENGTH_M,
    MIN_CREST_ABOVE_GROUND_M,
    MIN_LENGTH_M,
    _bank_lengths,
    _bank_ranges,
    _median_ground,
    cheap_checks_pass,
)
from breakline.contracts import (
    BankElement,
    Brief,
    Event,
    RunRecord,
    Scheme,
    SchemeOrigin,
    SessionEvent,
)
from breakline.schemes.compiler import MIN_LENGTH_CELLS, compile_scheme
from breakline.sites.sitepack import SitePack

SLOTS = 4
GENES_PER_SLOT = 7
N_GENES = SLOTS * GENES_PER_SLOT
FAILED_F = np.array([0.0, 10.0])
FAILED_G = np.array([1e6, 1e6, 1e6])


def _pick(gene: float, count: int) -> int:
    return min(int(gene * count), count - 1)


def _centre(gene: float, ranges: list[tuple[float, float]]) -> float | None:
    total = sum(hi - lo for lo, hi in ranges)
    if total <= 0.0:
        return None
    u = gene * total
    for lo, hi in ranges:
        if u < hi - lo:
            return lo + u
        u -= hi - lo
    return ranges[-1][1]


def _decode_element(site: SitePack, genes: np.ndarray) -> BankElement | None:
    """Decode 6 genes (kind, bank, setback, centre, length, height) to an element."""
    kind = KINDS[_pick(float(genes[0]), len(KINDS))]
    bank = BANKS[_pick(float(genes[1]), len(BANKS))]
    setbacks = site.manifest.setbacks_m
    setback_m = setbacks[_pick(float(genes[2]), len(setbacks))]
    centre = _centre(float(genes[3]), _bank_ranges(site, bank))
    if centre is None:
        return None
    bank_length = _bank_lengths(site)[bank]
    min_length = max(MIN_LENGTH_M, MIN_LENGTH_CELLS * site.manifest.grid.dx)
    length = min(
        MIN_LENGTH_M + float(genes[4]) * (MAX_LENGTH_M - MIN_LENGTH_M), bank_length
    )
    if length < min_length - 1e-9:
        return None
    # Keep the element inside the bank (the random sampler rejects and resamples).
    centre = min(max(centre, length / 2.0), bank_length - length / 2.0)
    from_ch_m = centre - length / 2.0
    to_ch_m = centre + length / 2.0
    ground = _median_ground(site, bank, setback_m, from_ch_m, to_ch_m)
    if ground is None:
        return None
    max_height = MAX_HEIGHT_M[kind]
    crest = (
        ground
        + MIN_CREST_ABOVE_GROUND_M
        + float(genes[5]) * (max_height - MIN_CREST_ABOVE_GROUND_M)
    )
    return BankElement(
        kind=kind,
        bank=bank,
        setback_m=setback_m,
        from_ch_m=from_ch_m,
        to_ch_m=to_ch_m,
        crest_m_aod=round(crest, 1),
    )


def decode_scheme(site: SitePack, genes: np.ndarray, index: int, round_: int) -> Scheme:
    """Decode 4 × 7 genes in [0, 1] to a scheme (IMPACTS §6)."""
    genes = np.asarray(genes, dtype=np.float64)
    elements: list[BankElement] = []
    for slot in range(SLOTS):
        slot_genes = genes[slot * GENES_PER_SLOT : (slot + 1) * GENES_PER_SLOT]
        if slot_genes[0] <= 0.5:
            continue
        element = _decode_element(site, slot_genes[1:])
        if element is not None:
            elements.append(element)
    return Scheme(
        scheme_id=f"x{index:04}",
        label=f"NSGA-II scheme {index}",
        bank_elements=elements,
        origin=SchemeOrigin(kind="nsga", strategist="nsga", round=round_),
    )


def _unstable(record: RunRecord) -> bool:
    """True if the engine flagged the run unstable (IMPACTS §6)."""
    if any(diagnostic.code == "unstable_run" for diagnostic in record.diagnostics):
        return True
    metrics = record.metrics
    return metrics is not None and not math.isfinite(metrics.mass_error_pct)


def objectives(record: RunRecord, brief: Brief) -> tuple[np.ndarray, np.ndarray]:
    """NSGA-II objectives (minimise) and constraints (≤ 0) for one screen run."""
    if not record.simulated or record.metrics is None or _unstable(record):
        return FAILED_F.copy(), FAILED_G.copy()
    metrics = record.metrics
    values = (
        metrics.properties_protected,
        metrics.properties_newly_flooded,
        metrics.cost_gbp,
        metrics.downstream_stage_change_m,
    )
    if not all(math.isfinite(value) for value in values):
        return FAILED_F.copy(), FAILED_G.copy()
    f1 = -(metrics.properties_protected - 3 * metrics.properties_newly_flooded)
    f2 = metrics.cost_gbp / brief.budget_gbp
    g = np.array(
        [
            metrics.properties_newly_flooded - brief.max_new_flooded_properties,
            metrics.downstream_stage_change_m - brief.max_downstream_rise_m,
            metrics.cost_gbp - brief.budget_gbp,
        ]
    )
    return np.array([f1, f2]), g


def best_feasible_score(path: Path) -> float | None:
    """Best feasible screen-window score over the session's evaluations."""
    adapter = TypeAdapter(SessionEvent)
    best: float | None = None
    for line in (path / "events.jsonl").read_bytes().splitlines():
        event = adapter.validate_json(line)
        if event.type != "run.completed" or event.round is None:
            continue
        metrics = event.record.metrics
        if metrics is None or not metrics.feasible:
            continue
        if best is None or metrics.score > best:
            best = metrics.score
    return best


def run_nsga(
    site: SitePack,
    brief: Brief,
    event: Event,
    root: Path,
    *,
    sims: int = 128,
    seed: int = 0,
) -> Path:
    """Write the seeded NSGA-II baseline session; returns its directory."""
    if sims < SCHEMES_PER_ROUND or sims % SCHEMES_PER_ROUND != 0:
        raise ValueError(f"sims must be a positive multiple of {SCHEMES_PER_ROUND}")
    generations = sims // SCHEMES_PER_ROUND
    arm = baseline_arm(
        "nsga",
        rounds=generations,
        schemes_per_call=SCHEMES_PER_ROUND,
        verify_top=4,
        seed=seed,
    )
    session = BaselineSession(
        root, brief, arm, f"NSGA-II baseline (seed {seed})", site, event
    )
    problem = Problem(n_var=N_GENES, n_obj=2, n_ieq_constr=3, xl=0.0, xu=1.0)
    algorithm = NSGA2(pop_size=SCHEMES_PER_ROUND, eliminate_duplicates=True)
    algorithm.setup(
        problem, termination=("n_gen", generations), seed=seed, verbose=False
    )
    rng = np.random.default_rng(seed)
    session.start()
    candidates: list[RunRecord] = []
    index = 0
    for round_ in range(1, generations + 1):
        population = algorithm.ask()
        genes = np.asarray(population.get("X"), dtype=np.float64)
        repaired = np.empty_like(genes)
        schemes: list[Scheme] = []
        for i in range(len(genes)):
            row = genes[i]
            for _ in range(MAX_ATTEMPTS):
                scheme = decode_scheme(site, row, index + i, round_)
                if (
                    scheme.bank_elements
                    and cheap_checks_pass(site, scheme)
                    and compile_scheme(site, scheme).feasible
                ):
                    break
                row = rng.random(N_GENES)
            repaired[i] = row
            schemes.append(scheme)
        # The accepted rows replace the drawn genes so offspring inherit them.
        population.set("X", repaired)
        session.begin_round(round_)
        session.propose(round_, schemes)
        records = session.run_schemes(
            round_, schemes, [scheme.scheme_id for scheme in schemes]
        )
        # Runs finish out of proposal order; align outcomes with the population rows.
        by_id = {record.run_id: record for record in records}
        outcomes = [objectives(by_id[scheme.scheme_id], brief) for scheme in schemes]
        population.set("F", np.vstack([f for f, _ in outcomes]))
        population.set("G", np.vstack([g for _, g in outcomes]))
        algorithm.tell(infills=population)
        candidates.extend(records)
        session.end_round(round_, records)
        index += len(schemes)
    shortlist = session.verify(candidates, arm.verify_top)
    session.finish(shortlist)
    return session.path
