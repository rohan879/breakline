"""NSGA-II baseline (IMPACTS §6)."""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple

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
    bank_element_ok,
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
    TemplateElement,
)
from breakline.schemes.compiler import MIN_LENGTH_CELLS, compile_scheme
from breakline.schemes.templates import (
    CREST_RAISES_M,
    TemplateLine,
    template_catalogue,
)
from breakline.sites.sitepack import SitePack

SLOTS = 4
GENES_PER_SLOT = 7
N_GENES = SLOTS * GENES_PER_SLOT
N_RAISE_BINS = len(CREST_RAISES_M)
FAILED_F = np.array([0.0, 10.0])
FAILED_G = np.array([1e6, 1e6, 1e6])


class _Slot(NamedTuple):
    """One decoded slot: kind is None for an inactive slot."""

    kind: str | None
    element: BankElement | TemplateElement | None
    failing: bool


class RepairedRow(NamedTuple):
    """A repaired row, its decoded scheme and whether the resampling cap was hit."""

    row: np.ndarray
    scheme: Scheme
    exhausted: bool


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


def _decode_element(
    site: SitePack,
    genes: np.ndarray,
    catalogue: dict[str, TemplateLine],
) -> BankElement | TemplateElement | None:
    """Decode 6 genes (kind, bank, setback, centre, length, height) to an element."""
    kind_bins = len(KINDS) + 1 if catalogue else len(KINDS)
    kind_bin = _pick(float(genes[0]), kind_bins)
    if kind_bin == len(KINDS):
        template_ids = sorted(catalogue)
        return TemplateElement(
            template_id=template_ids[_pick(float(genes[1]), len(template_ids))],
            crest_raise_m=CREST_RAISES_M[_pick(float(genes[2]), N_RAISE_BINS)],
        )
    kind = KINDS[kind_bin]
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


def _decode_slots(
    site: SitePack, genes: np.ndarray, catalogue: dict[str, TemplateLine]
) -> list[_Slot]:
    """Decode every slot; a repeated template or a failed bank decode is failing."""
    genes = np.asarray(genes, dtype=np.float64)
    seen_templates: set[str] = set()
    slots: list[_Slot] = []
    for slot in range(SLOTS):
        slot_genes = genes[slot * GENES_PER_SLOT : (slot + 1) * GENES_PER_SLOT]
        if slot_genes[0] <= 0.5:
            slots.append(_Slot(None, None, False))
            continue
        element = _decode_element(site, slot_genes[1:], catalogue)
        if element is None:
            slots.append(_Slot("bank", None, True))
        elif isinstance(element, TemplateElement):
            duplicate = element.template_id in seen_templates
            if not duplicate:
                seen_templates.add(element.template_id)
            slots.append(_Slot("template", element, duplicate))
        else:
            slots.append(_Slot("bank", element, False))
    return slots


def _scheme_from_slots(
    slots: list[_Slot], index: int, round_: int, strategist: str = "nsga"
) -> Scheme:
    bank_elements = [
        slot.element
        for slot in slots
        if slot.kind == "bank" and isinstance(slot.element, BankElement)
    ]
    template_elements = [
        slot.element
        for slot in slots
        if slot.kind == "template"
        and not slot.failing
        and isinstance(slot.element, TemplateElement)
    ]
    return Scheme(
        scheme_id=f"x{index:04}",
        label=f"NSGA-II scheme {index}",
        bank_elements=bank_elements,
        template_elements=template_elements,
        origin=SchemeOrigin(kind="nsga", strategist=strategist, round=round_),
    )


def decode_scheme(
    site: SitePack,
    genes: np.ndarray,
    index: int,
    round_: int,
    strategist: str = "nsga",
) -> Scheme:
    """Decode 4 × 7 genes in [0, 1] to a scheme (IMPACTS §6).

    Slots that fail to decode and repeated-template slots are omitted; the
    repair loop redraws them before a scheme is proposed.
    """
    catalogue = template_catalogue(site)
    return _scheme_from_slots(
        _decode_slots(site, genes, catalogue), index, round_, strategist
    )


def _check_row(
    site: SitePack,
    row: np.ndarray,
    catalogue: dict[str, TemplateLine],
    index: int,
    round_: int,
    rng: np.random.Generator,
    strategist: str = "nsga",
) -> tuple[Scheme | None, set[int] | None]:
    """Return (accepted scheme, None) or (None, failing slots).

    ``(None, None)`` means the failure cannot be attributed to slots, so the
    caller redraws the whole row.
    """
    slots = _decode_slots(site, row, catalogue)
    active = [i for i, slot in enumerate(slots) if slot.kind is not None]
    if not active:
        return None, {int(rng.integers(SLOTS))}
    failing = {i for i, slot in enumerate(slots) if slot.failing}
    scheme = _scheme_from_slots(slots, index, round_, strategist)
    if not scheme.bank_elements and not scheme.template_elements:
        return None, failing or set(active)
    if not cheap_checks_pass(site, scheme):
        bad = {
            i
            for i, slot in enumerate(slots)
            if slot.kind == "bank"
            and isinstance(slot.element, BankElement)
            and not bank_element_ok(site, slot.element)
        }
        return None, failing | bad if bad else failing | set(active)
    compiled = compile_scheme(site, scheme)
    critical = [d for d in compiled.diagnostics if d.severity == "critical"]
    if not critical and not failing:
        return scheme, None
    # Compiler order is bank elements, then polyline elements, then templates;
    # baselines have no polylines, and template diagnostics are warnings only.
    bank_slots = [
        i
        for i, slot in enumerate(slots)
        if slot.kind == "bank" and slot.element is not None
    ]
    for diagnostic in critical:
        if diagnostic.element_index is None or diagnostic.element_index >= len(
            bank_slots
        ):
            return None, None
        failing.add(bank_slots[diagnostic.element_index])
    if not failing:
        return None, None
    return None, failing


def _repair_row(
    site: SitePack,
    row: np.ndarray,
    catalogue: dict[str, TemplateLine],
    index: int,
    round_: int,
    rng: np.random.Generator,
    strategist: str = "nsga",
) -> RepairedRow:
    """Redraw only the failing slots until the row compiles cleanly (IMPACTS §6).

    On exhaustion the last decoded scheme is still returned for the session,
    with ``exhausted`` set so the row gets the failed objectives.
    """
    row = np.asarray(row, dtype=np.float64).copy()
    for _ in range(MAX_ATTEMPTS):
        scheme, failing = _check_row(
            site, row, catalogue, index, round_, rng, strategist
        )
        if scheme is not None:
            return RepairedRow(row, scheme, False)
        if failing is None:
            row = rng.random(N_GENES)
            continue
        slots = _decode_slots(site, row, catalogue)
        for slot in sorted(failing):
            start = slot * GENES_PER_SLOT
            if slots[slot].kind == "template":
                # A duplicate template redraws only its selector gene.
                row[start + 2] = rng.random()
            else:
                # Keep the kind gene: a bank slot stays a bank slot.
                values = rng.random(GENES_PER_SLOT - 1)
                row[start] = values[0]
                row[start + 2 : start + GENES_PER_SLOT] = values[1:]
    return RepairedRow(row, decode_scheme(site, row, index, round_, strategist), True)


def _unstable(record: RunRecord) -> bool:
    """True if the engine flagged the run unstable (IMPACTS §6)."""
    if any(diagnostic.code == "unstable_run" for diagnostic in record.diagnostics):
        return True
    metrics = record.metrics
    return metrics is not None and not math.isfinite(metrics.mass_error_pct)


def objectives(
    record: RunRecord, brief: Brief, *, exhausted: bool = False
) -> tuple[np.ndarray, np.ndarray]:
    """NSGA-II objectives (minimise) and constraints (≤ 0) for one screen run."""
    if exhausted or not record.simulated or record.metrics is None or _unstable(record):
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
    arm_id: str = "nsga",
    initial: np.ndarray | None = None,
    session: BaselineSession | None = None,
    cancelled: Callable[[], bool] = lambda: False,
) -> Path:
    """Write the seeded NSGA-II baseline session; returns its directory.

    ``initial`` is an optional (pop_size, N_GENES) seeded initial population
    (the hybrid arm, IMPACTS §6); ``arm_id`` is the arm recorded in the session.
    """
    if sims < SCHEMES_PER_ROUND or sims % SCHEMES_PER_ROUND != 0:
        raise ValueError(f"sims must be a positive multiple of {SCHEMES_PER_ROUND}")
    generations = sims // SCHEMES_PER_ROUND
    arm = baseline_arm(
        arm_id,
        rounds=generations,
        schemes_per_call=SCHEMES_PER_ROUND,
        verify_top=4,
        seed=seed,
    )
    title = f"{'Hybrid' if arm_id == 'hybrid' else 'NSGA-II'} baseline (seed {seed})"
    standalone = session is None
    if session is None:
        session = BaselineSession(root, brief, arm, title, site, event)
    problem = Problem(n_var=N_GENES, n_obj=2, n_ieq_constr=3, xl=0.0, xu=1.0)
    if initial is None:
        algorithm = NSGA2(pop_size=SCHEMES_PER_ROUND, eliminate_duplicates=True)
    else:
        algorithm = NSGA2(
            pop_size=SCHEMES_PER_ROUND, sampling=initial, eliminate_duplicates=True
        )
    algorithm.setup(
        problem, termination=("n_gen", generations), seed=seed, verbose=False
    )
    rng = np.random.default_rng(seed)
    catalogue = template_catalogue(site)
    if standalone:
        session.start()
    candidates: list[RunRecord] = []
    index = 0
    for round_ in range(1, generations + 1):
        if cancelled():
            return session.finish_cancelled()
        population = algorithm.ask()
        genes = np.asarray(population.get("X"), dtype=np.float64)
        repaired = [
            _repair_row(site, genes[i], catalogue, index + i, round_, rng, arm_id)
            for i in range(len(genes))
        ]
        schemes = [item.scheme for item in repaired]
        # The accepted rows replace the drawn genes so offspring inherit them.
        population.set("X", np.vstack([item.row for item in repaired]))
        session.begin_round(round_)
        session.propose(round_, schemes)
        records = session.run_schemes(
            round_, schemes, [scheme.scheme_id for scheme in schemes]
        )
        # Runs finish out of proposal order; align outcomes with the population rows.
        by_id = {record.run_id: record for record in records}
        outcomes = [
            objectives(by_id[scheme.scheme_id], brief, exhausted=item.exhausted)
            for item, scheme in zip(repaired, schemes, strict=True)
        ]
        population.set("F", np.vstack([f for f, _ in outcomes]))
        population.set("G", np.vstack([g for _, g in outcomes]))
        algorithm.tell(infills=population)
        candidates.extend(records)
        session.end_round(round_, records)
        index += len(schemes)
    if cancelled():
        return session.finish_cancelled()
    shortlist = session.verify(candidates, arm.verify_top)
    session.finish(shortlist)
    return session.path
