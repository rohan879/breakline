"""Hybrid baseline: NSGA-II seeded with round 1 of an AI session (IMPACTS §6)."""

from __future__ import annotations

from pathlib import Path

import numpy as np
from pydantic import TypeAdapter

from breakline.baselines import nsga
from breakline.baselines.common import SCHEMES_PER_ROUND
from breakline.baselines.random_search import (
    BANKS,
    KINDS,
    MAX_HEIGHT_M,
    MAX_LENGTH_M,
    MIN_CREST_ABOVE_GROUND_M,
    MIN_LENGTH_M,
    _bank_lengths,
    _bank_ranges,
    _median_ground,
)
from breakline.contracts import (
    BankElement,
    Brief,
    Event,
    Scheme,
    SessionEvent,
    SessionInfo,
    TemplateElement,
)
from breakline.schemes.templates import (
    CREST_RAISES_M,
    TemplateLine,
    template_catalogue,
)
from breakline.sites.sitepack import SitePack

INACTIVE_GENE = 0.5
ACTIVE_GENE = 0.75
ROUNDTRIP_TOL = 1e-6


def _bin_gene(index: int, count: int) -> float:
    """A gene in [0, 1] that ``nsga._pick`` maps to ``index`` of ``count`` bins."""
    return (index + 0.5) / count


def _nearest(value: float, choices: tuple[float, ...] | list[int]) -> float:
    """The choice nearest to ``value`` (the smaller one on a tie)."""
    return min(choices, key=lambda choice: (abs(choice - value), choice))


def _clamp(value: float) -> float:
    return min(max(value, 0.0), 1.0)


def _encode_template(
    template: TemplateElement, template_ids: list[str]
) -> np.ndarray | None:
    if template.template_id not in template_ids:
        return None
    raise_ = _nearest(template.crest_raise_m, CREST_RAISES_M)
    genes = np.full(nsga.GENES_PER_SLOT, INACTIVE_GENE)
    genes[0] = ACTIVE_GENE
    genes[1] = _bin_gene(len(KINDS), len(KINDS) + 1)  # kind bin: template
    genes[2] = _bin_gene(template_ids.index(template.template_id), len(template_ids))
    genes[3] = _bin_gene(CREST_RAISES_M.index(raise_), len(CREST_RAISES_M))
    return genes


def _nearest_centre(
    centre: float, ranges: list[tuple[float, float]]
) -> tuple[float, float]:
    """Nearest point of the ranges to ``centre`` and its gene (the earlier range on a tie)."""
    total = sum(hi - lo for lo, hi in ranges)
    best: tuple[float, float, float] | None = None
    offset = 0.0
    for lo, hi in ranges:
        point = min(max(centre, lo), hi)
        distance = abs(point - centre)
        if best is None or distance < best[0]:
            best = (distance, point, offset + (point - lo))
        offset += hi - lo
    assert best is not None
    _, point, u = best
    return point, _clamp(u / total)


def _encode_bank(
    site: SitePack, element: BankElement, kind_bins: int
) -> np.ndarray | None:
    if element.kind not in KINDS:
        return None
    setbacks = site.manifest.setbacks_m
    setback = int(_nearest(element.setback_m, setbacks))
    bank_length = _bank_lengths(site)[element.bank]
    length = element.to_ch_m - element.from_ch_m
    length_gene = _clamp((length - MIN_LENGTH_M) / (MAX_LENGTH_M - MIN_LENGTH_M))
    decoded_length = min(
        MIN_LENGTH_M + length_gene * (MAX_LENGTH_M - MIN_LENGTH_M), bank_length
    )
    centre = (element.from_ch_m + element.to_ch_m) / 2.0
    ranges = _bank_ranges(site, element.bank)
    if sum(hi - lo for lo, hi in ranges) <= 0.0:
        centre_gene = INACTIVE_GENE
        decoded_centre = centre
    else:
        point, centre_gene = _nearest_centre(centre, ranges)
        decoded_centre = min(
            max(point, decoded_length / 2.0), bank_length - decoded_length / 2.0
        )
    # Ground over the range the decoder will use.
    from_ch = decoded_centre - decoded_length / 2.0
    to_ch = decoded_centre + decoded_length / 2.0
    ground = _median_ground(site, element.bank, setback, from_ch, to_ch)
    if ground is None:
        ground = _median_ground(site, element.bank, setback, 0.0, bank_length)
    if ground is None:
        ground = 0.0
    max_height = MAX_HEIGHT_M[element.kind]
    height_gene = _clamp(
        (element.crest_m_aod - ground - MIN_CREST_ABOVE_GROUND_M)
        / (max_height - MIN_CREST_ABOVE_GROUND_M)
    )
    genes = np.empty(nsga.GENES_PER_SLOT)
    genes[0] = ACTIVE_GENE
    genes[1] = _bin_gene(KINDS.index(element.kind), kind_bins)
    genes[2] = _bin_gene(BANKS.index(element.bank), len(BANKS))
    genes[3] = _bin_gene(setbacks.index(setback), len(setbacks))
    genes[4] = centre_gene
    genes[5] = length_gene
    genes[6] = height_gene
    return genes


def _same_elements(left: Scheme, right: Scheme) -> bool:
    """True if two schemes have the same elements (floats within 1e-6)."""
    if left.polyline_elements or right.polyline_elements:
        return False
    if len(left.bank_elements) != len(right.bank_elements):
        return False
    for a, b in zip(left.bank_elements, right.bank_elements, strict=True):
        if (a.kind, a.bank, a.setback_m) != (b.kind, b.bank, b.setback_m):
            return False
        for field in ("from_ch_m", "to_ch_m", "crest_m_aod"):
            if abs(getattr(a, field) - getattr(b, field)) > ROUNDTRIP_TOL:
                return False
    if len(left.template_elements) != len(right.template_elements):
        return False
    for a, b in zip(left.template_elements, right.template_elements, strict=True):
        if (a.template_id, a.crest_raise_m) != (b.template_id, b.crest_raise_m):
            return False
    return True


def encode_scheme(site: SitePack, scheme: Scheme) -> np.ndarray | None:
    """Encode an AI scheme into a 4 × 7 NSGA-II gene row, or None.

    Values outside the gene space are projected: the setback and template raise
    snap to the nearest allowed value, the centre to the nearest area range, and
    the length, centre and height genes clamp to [0, 1]. None is returned only
    for polyline elements, more than four elements, or an unknown kind or
    template_id.
    """
    if scheme.polyline_elements:
        return None
    catalogue: dict[str, TemplateLine] = template_catalogue(site)
    template_ids = sorted(catalogue)
    elements: list[BankElement | TemplateElement] = [
        *scheme.bank_elements,
        *scheme.template_elements,
    ]
    if len(elements) > nsga.SLOTS:
        return None
    kind_bins = len(KINDS) + 1 if catalogue else len(KINDS)
    slot_genes: list[np.ndarray] = []
    for element in elements:
        if isinstance(element, TemplateElement):
            if not catalogue:
                return None
            genes = _encode_template(element, template_ids)
        else:
            genes = _encode_bank(site, element, kind_bins)
        if genes is None:
            return None
        slot_genes.append(genes)
    row = np.full(nsga.N_GENES, INACTIVE_GENE)
    for slot, genes in enumerate(slot_genes):
        row[slot * nsga.GENES_PER_SLOT : (slot + 1) * nsga.GENES_PER_SLOT] = genes
    return row


def classify_scheme(site: SitePack, scheme: Scheme) -> str:
    """'unencodable', 'exact' (row decodes back to the same elements) or 'projected'."""
    row = encode_scheme(site, scheme)
    if row is None:
        return "unencodable"
    if _same_elements(nsga.decode_scheme(site, row, 0, 1), scheme):
        return "exact"
    return "projected"


def seed_population(
    site: SitePack, schemes: list[Scheme], rng: np.random.Generator, pop_size: int
) -> np.ndarray:
    """Initial population: encoded schemes in order, then random rows to pop_size."""
    rows: list[np.ndarray] = []
    for scheme in schemes:
        row = encode_scheme(site, scheme)
        if row is None or any(np.array_equal(row, seen) for seen in rows):
            continue
        rows.append(row)
        if len(rows) == pop_size:
            break
    while len(rows) < pop_size:
        row = rng.random(nsga.N_GENES)
        if not any(np.array_equal(row, seen) for seen in rows):
            rows.append(row)
    return np.vstack(rows)


def load_round1_schemes(session_dir: Path) -> list[Scheme]:
    """Round 1 proposals of a session, in event order."""
    events_path = session_dir / "events.jsonl"
    if not events_path.is_file():
        raise FileNotFoundError(f"no session events at {events_path}")
    adapter = TypeAdapter(SessionEvent)
    schemes: list[Scheme] = []
    for line in events_path.read_bytes().splitlines():
        event = adapter.validate_json(line)
        if event.type == "proposals.received" and event.round == 1:
            schemes.extend(event.schemes)
    if not schemes:
        raise ValueError(f"{session_dir} has no round 1 proposals")
    return schemes


def run_hybrid(
    site: SitePack,
    brief: Brief,
    event: Event,
    root: Path,
    from_session: Path,
    *,
    sims: int = 128,
    seed: int = 0,
) -> Path:
    """Write the NSGA-II baseline seeded with an AI session's round 1."""
    if sims < SCHEMES_PER_ROUND or sims % SCHEMES_PER_ROUND != 0:
        raise ValueError(f"sims must be a positive multiple of {SCHEMES_PER_ROUND}")
    info = SessionInfo.model_validate_json((from_session / "session.json").read_bytes())
    if info.brief != brief:
        raise ValueError(f"{from_session} was run with a different brief")
    if info.arm.seed != seed:
        raise ValueError(
            f"{from_session} was run with seed {info.arm.seed}, not {seed}"
        )
    schemes = load_round1_schemes(from_session)
    initial = seed_population(
        site, schemes, np.random.default_rng(seed), SCHEMES_PER_ROUND
    )
    return nsga.run_nsga(
        site,
        brief,
        event,
        root,
        sims=sims,
        seed=seed,
        arm_id="hybrid",
        initial=initial,
    )
