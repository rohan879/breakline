"""Random search baseline (IMPACTS §6)."""

from __future__ import annotations

import json
import random
import statistics
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple

from breakline.baselines.common import (
    SCHEMES_PER_ROUND,
    BaselineSession,
    baseline_arm,
)
from breakline.contracts import (
    Bank,
    BankElement,
    Brief,
    ElementKind,
    Event,
    Scheme,
    SchemeOrigin,
    TemplateElement,
)
from breakline.schemes.compiler import (
    MAX_ELEMENTS,
    MAX_HEIGHT_M,
    MIN_LENGTH_CELLS,
    compile_scheme,
)
from breakline.schemes.templates import (
    CREST_RAISES_M,
    TemplateLine,
    template_catalogue,
)
from breakline.sites.sitepack import SitePack

KINDS: tuple[ElementKind, ...] = ("wall", "embankment", "demountable")
BANKS: tuple[Bank, ...] = ("left", "right")
CENTRE_SPREAD_M = 100.0
MIN_LENGTH_M = 48.0
MAX_LENGTH_M = 600.0
MIN_CREST_ABOVE_GROUND_M = 0.3
MAX_ATTEMPTS = 5000
TEMPLATE_PROBABILITY = 0.5


class SampledScheme(NamedTuple):
    """A sampled scheme and how many attempts it took (IMPACTS §6)."""

    scheme: Scheme
    attempts: int


def _bank_lengths(site: SitePack) -> dict[Bank, float]:
    return {info.bank: info.length_m for info in site.manifest.banks}


def _bank_ranges(site: SitePack, bank: Bank) -> list[tuple[float, float]]:
    """Union of the areas' chainage ranges on a bank, ±100 m, clipped to the bank."""
    length = _bank_lengths(site)[bank]
    intervals = []
    for area in site.manifest.areas:
        if area.bank != bank:
            continue
        lo, hi = area.chainage_m
        lo = max(0.0, lo - CENTRE_SPREAD_M)
        hi = min(length, hi + CENTRE_SPREAD_M)
        if lo < hi:
            intervals.append((lo, hi))
    merged: list[tuple[float, float]] = []
    for lo, hi in sorted(intervals):
        if merged and lo <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], hi))
        else:
            merged.append((lo, hi))
    return merged


def _sample_centre(
    rng: random.Random, ranges: list[tuple[float, float]]
) -> float | None:
    total = sum(hi - lo for lo, hi in ranges)
    if total <= 0.0:
        return None
    u = rng.uniform(0.0, total)
    for lo, hi in ranges:
        if u < hi - lo:
            return lo + u
        u -= hi - lo
    return ranges[-1][1]


def _median_ground(
    site: SitePack, bank: Bank, setback_m: int, from_ch_m: float, to_ch_m: float
) -> float | None:
    profile = site.profiles.profiles[bank][str(setback_m)]
    step = site.profiles.step_m
    values = [
        value
        for index, value in enumerate(profile)
        if value is not None and from_ch_m - 1e-9 <= index * step <= to_ch_m + 1e-9
    ]
    if not values:
        return None
    return float(statistics.median(values))


def _sample_element(rng: random.Random, site: SitePack) -> BankElement:
    """Sample one bank element, rejecting and resampling cheap-check failures."""
    grid = site.manifest.grid
    min_length = MIN_LENGTH_CELLS * grid.dx
    for _ in range(MAX_ATTEMPTS):
        kind = rng.choice(KINDS)
        bank = rng.choice(BANKS)
        setback_m = rng.choice(site.manifest.setbacks_m)
        centre = _sample_centre(rng, _bank_ranges(site, bank))
        if centre is None:
            continue
        bank_length = _bank_lengths(site)[bank]
        length = min(rng.uniform(MIN_LENGTH_M, MAX_LENGTH_M), bank_length)
        from_ch_m = centre - length / 2.0
        to_ch_m = centre + length / 2.0
        if from_ch_m < 0.0 or to_ch_m > bank_length:
            continue
        if to_ch_m - from_ch_m < min_length - 1e-9:
            continue
        ground = _median_ground(site, bank, setback_m, from_ch_m, to_ch_m)
        if ground is None:
            continue
        crest = ground + rng.uniform(MIN_CREST_ABOVE_GROUND_M, MAX_HEIGHT_M[kind])
        return BankElement(
            kind=kind,
            bank=bank,
            setback_m=setback_m,
            from_ch_m=from_ch_m,
            to_ch_m=to_ch_m,
            crest_m_aod=round(crest, 1),
        )
    raise RuntimeError("could not sample a compiler-valid bank element")


def _inside_bbox(site: SitePack, x: float, y: float) -> bool:
    grid = site.manifest.grid
    x_max = grid.x0 + grid.cols * grid.dx
    y_min = grid.y_top - grid.rows * grid.dx
    return grid.x0 <= x <= x_max and y_min <= y <= grid.y_top


def bank_element_ok(site: SitePack, element: BankElement) -> bool:
    """True if one bank element passes compiler steps 1–2 (ENGINE §6)."""
    grid = site.manifest.grid
    bank_lengths = _bank_lengths(site)
    min_length = MIN_LENGTH_CELLS * grid.dx
    if element.setback_m not in site.manifest.setbacks_m:
        return False
    if not (0.0 <= element.from_ch_m < element.to_ch_m <= bank_lengths[element.bank]):
        return False
    if element.to_ch_m - element.from_ch_m < min_length - 1e-9:
        return False
    return True


def cheap_checks_pass(site: SitePack, scheme: Scheme) -> bool:
    """True if the scheme passes compiler steps 1–2 (ENGINE §6)."""
    elements = [*scheme.bank_elements, *scheme.polyline_elements]
    if len(elements) + len(scheme.template_elements) > MAX_ELEMENTS:
        return False
    for element in elements:
        if isinstance(element, BankElement):
            if not bank_element_ok(site, element):
                return False
        else:
            for x, y in element.coords:
                if not _inside_bbox(site, x, y):
                    return False
    return True


def _compiles_clean(site: SitePack, scheme: Scheme) -> bool:
    """True if the scheme compiles with no critical diagnostic (ENGINE §6)."""
    return compile_scheme(site, scheme).feasible


def _sample_scheme(
    site: SitePack,
    rng: random.Random,
    index: int,
    round_: int,
    catalogue: dict[str, TemplateLine],
) -> SampledScheme:
    """Sample one scheme, rejecting and resampling until it compiles cleanly."""
    # The element mix is fixed per scheme, so rejection never changes an
    # element's type (template vs bank). An empty catalogue draws nothing here,
    # so the tiny stream is unchanged.
    if catalogue:
        n_templates = (
            0
            if rng.random() < TEMPLATE_PROBABILITY
            else rng.randint(1, min(4, len(catalogue)))
        )
    else:
        n_templates = 0
    template_ids = list(catalogue)
    for attempt in range(1, MAX_ATTEMPTS + 1):
        if n_templates:
            templates = [
                TemplateElement(
                    template_id=template_id,
                    crest_raise_m=rng.choice(CREST_RAISES_M),
                )
                for template_id in rng.sample(template_ids, n_templates)
            ]
            bank_count = rng.randint(0, 4 - n_templates)
        else:
            templates = []
            bank_count = rng.randint(1, 4)
        elements = [_sample_element(rng, site) for _ in range(bank_count)]
        scheme = Scheme(
            scheme_id=f"x{index:04}",
            label=f"Random scheme {index}",
            bank_elements=elements,
            template_elements=templates,
            origin=SchemeOrigin(kind="random", strategist="random", round=round_),
        )
        if cheap_checks_pass(site, scheme) and _compiles_clean(site, scheme):
            return SampledScheme(scheme, attempt)
    raise RuntimeError("could not sample a compiler-valid scheme")


def sample_schemes(site: SitePack, sims: int, seed: int) -> list[SampledScheme]:
    """Sample ``sims`` schemes, in proposal order, deterministic for a seed."""
    rng = random.Random(seed)
    catalogue = template_catalogue(site)
    return [
        _sample_scheme(site, rng, index, index // SCHEMES_PER_ROUND + 1, catalogue)
        for index in range(sims)
    ]


def run_random(
    site: SitePack,
    brief: Brief,
    event: Event,
    root: Path,
    *,
    sims: int = 128,
    seed: int = 0,
    session: BaselineSession | None = None,
    cancelled: Callable[[], bool] = lambda: False,
) -> Path:
    """Write the seeded random-search baseline session; returns its directory."""
    sampled = sample_schemes(site, sims, seed)
    schemes = [item.scheme for item in sampled]
    rounds = (sims + SCHEMES_PER_ROUND - 1) // SCHEMES_PER_ROUND
    arm = baseline_arm(
        "random",
        rounds=rounds,
        schemes_per_call=SCHEMES_PER_ROUND,
        verify_top=4,
        seed=seed,
    )
    if session is None:
        session = BaselineSession(
            root, brief, arm, f"Random baseline (seed {seed})", site, event
        )
        session.start()
    candidates = []
    for round_ in range(1, rounds + 1):
        if cancelled():
            return session.finish_cancelled()
        start = (round_ - 1) * SCHEMES_PER_ROUND
        chunk = schemes[start : start + SCHEMES_PER_ROUND]
        session.begin_round(round_)
        session.propose(round_, chunk)
        records = session.run_schemes(
            round_, chunk, [scheme.scheme_id for scheme in chunk]
        )
        candidates.extend(records)
        session.end_round(round_, records)
    if cancelled():
        return session.finish_cancelled()
    shortlist = session.verify(candidates, arm.verify_top)
    attempts = [
        {"scheme_id": item.scheme.scheme_id, "attempts": item.attempts}
        for item in sampled
    ]
    sampler = {
        "seed": seed,
        "sims": sims,
        "schemes": attempts,
        "total_attempts": sum(item["attempts"] for item in attempts),
    }
    (session.path / "sampler.json").write_text(
        json.dumps(sampler, indent=1) + "\n", encoding="utf-8"
    )
    session.finish(shortlist)
    return session.path
