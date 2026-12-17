"""Parse proposer output into schemes and deduplicate them (AI §4)."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from breakline.ai.clients import LlmResult
from breakline.ai.prompts.strategists import get_strategist
from breakline.contracts import (
    BankElement,
    Diagnostic,
    ProposedElement,
    ProposerOutput,
    Scheme,
    SchemeOrigin,
)
from breakline.sites.sitepack import SitePack

MAX_ELEMENTS = 6
SCHEME_ID_RE = re.compile(r"r\d{2}-s\d+-\d+")


def normalise_proposer_text(raw_text: str) -> str:
    """Trim scheme elements beyond 6 in raw JSON before strict validation.

    AI §4 records "drop elements beyond 6" as parser normalisation, but the
    shared ``ProposedScheme`` contract enforces ``max_length=6``. This narrowly
    scoped input normaliser makes that rule reachable through the real provider
    validation path without loosening the contract: everything else still goes
    through strict ``ProposerOutput`` validation.
    """
    try:
        payload = json.loads(raw_text)
    except (TypeError, ValueError):
        return raw_text
    if not isinstance(payload, dict) or not isinstance(payload.get("schemes"), list):
        return raw_text
    changed = False
    for item in payload["schemes"]:
        if not isinstance(item, dict):
            continue
        elements = item.get("elements")
        if isinstance(elements, list) and len(elements) > MAX_ELEMENTS:
            item["elements"] = elements[:MAX_ELEMENTS]
            changed = True
    if not changed:
        return raw_text
    return json.dumps(payload, separators=(",", ":"), ensure_ascii=False)


def _raw_element_drops(
    raw_text: str, *, round_number: int, strategist: int, kept: int
) -> list[str]:
    try:
        payload = json.loads(raw_text)
    except (TypeError, ValueError):
        return []
    if not isinstance(payload, dict) or not isinstance(payload.get("schemes"), list):
        return []
    errors: list[str] = []
    for k, item in enumerate(payload["schemes"][:kept]):
        if isinstance(item, dict) and isinstance(item.get("elements"), list):
            count = len(item["elements"])
            if count > MAX_ELEMENTS:
                errors.append(
                    f"r{round_number:02}-s{strategist}-{k}: dropped "
                    f"{count - MAX_ELEMENTS} elements beyond {MAX_ELEMENTS}"
                )
    return errors


def _snap_setback(setback: int, allowed: Sequence[int]) -> int:
    return min(allowed, key=lambda value: (abs(value - setback), value))


def _mentioned_history_ids(rationale: str, history_ids: Sequence[str]) -> list[str]:
    known = set(history_ids)
    mentioned = dict.fromkeys(SCHEME_ID_RE.findall(rationale))
    return [scheme_id for scheme_id in mentioned if scheme_id in known]


def _normalise_elements(
    elements: Sequence[ProposedElement],
    *,
    scheme_id: str,
    site: SitePack,
    errors: list[str],
) -> list[BankElement]:
    lengths = {info.bank: info.length_m for info in site.manifest.banks}
    allowed = list(site.manifest.setbacks_m)
    result: list[BankElement] = []
    for index, element in enumerate(elements):
        setback = _snap_setback(element.setback_m, allowed)
        if setback != element.setback_m:
            errors.append(
                f"{scheme_id} element {index}: setback_m {element.setback_m} "
                f"snapped to {setback}"
            )
        length = lengths[element.bank]
        from_ch = min(max(element.from_ch_m, 0.0), length)
        if from_ch != element.from_ch_m:
            errors.append(
                f"{scheme_id} element {index}: from_ch_m {element.from_ch_m:g} "
                f"clipped to {from_ch:g}"
            )
        to_ch = min(max(element.to_ch_m, 0.0), length)
        if to_ch != element.to_ch_m:
            errors.append(
                f"{scheme_id} element {index}: to_ch_m {element.to_ch_m:g} "
                f"clipped to {to_ch:g}"
            )
        crest = round(element.crest_m_aod, 1)
        if crest != element.crest_m_aod:
            errors.append(
                f"{scheme_id} element {index}: crest_m_aod "
                f"{element.crest_m_aod:g} rounded to {crest:.1f}"
            )
        result.append(
            BankElement(
                kind=element.kind,
                bank=element.bank,
                setback_m=setback,
                from_ch_m=from_ch,
                to_ch_m=to_ch,
                crest_m_aod=crest,
            )
        )
    return result


def parse_output(
    output: ProposerOutput,
    *,
    site: SitePack,
    round_number: int,
    strategist: int,
    n: int,
    history_ids: Sequence[str] = (),
    model: str | None = None,
) -> tuple[list[Scheme], list[str]]:
    """Validate and normalise a validated ``ProposerOutput`` (AI §4).

    The shared contract allows 1-8 schemes because requests can ask for
    different counts. The requested count is enforced here: fewer schemes are
    kept and recorded (never invented); extra schemes beyond ``n`` are dropped
    and recorded.
    """
    errors: list[str] = []
    chosen = get_strategist(strategist)
    proposed = list(output.schemes)
    count = len(proposed)
    if count < n:
        errors.append(f"expected {n} schemes, got {count}")
    elif count > n:
        errors.append(f"expected {n} schemes, got {count}; dropped {count - n}")
        proposed = proposed[:n]

    schemes: list[Scheme] = []
    for k, item in enumerate(proposed):
        scheme_id = f"r{round_number:02}-s{strategist}-{k}"
        elements = list(item.elements)
        if len(elements) > MAX_ELEMENTS:
            errors.append(
                f"{scheme_id}: dropped {len(elements) - MAX_ELEMENTS} elements "
                f"beyond {MAX_ELEMENTS}"
            )
            elements = elements[:MAX_ELEMENTS]
        bank_elements = _normalise_elements(
            elements, scheme_id=scheme_id, site=site, errors=errors
        )
        parents = _mentioned_history_ids(item.rationale, history_ids)
        schemes.append(
            Scheme(
                scheme_id=scheme_id,
                label=item.label,
                bank_elements=bank_elements,
                polyline_elements=[],
                rationale=item.rationale,
                origin=SchemeOrigin(
                    kind="ai",
                    strategist=chosen.name,
                    model=model,
                    round=round_number,
                    parent_ids=parents,
                ),
            )
        )
    return schemes, errors


def parse(
    result: LlmResult,
    *,
    site: SitePack,
    round_number: int,
    strategist: int,
    n: int,
    history_ids: Sequence[str] = (),
) -> tuple[list[Scheme], list[str]]:
    """Parse a successful call's validated output into schemes and parse errors.

    Never recovers schemes from a failed call: if ``call.ok`` is false or
    ``parsed`` is None, return no schemes and leave the failure in ``call``.
    Proposer callers pass ``normalise=normalise_proposer_text`` to
    ``complete_json`` so the narrow element trim runs before strict validation.
    """
    if not result.call.ok or result.parsed is None:
        return [], []
    parsed = result.parsed
    if not isinstance(parsed, ProposerOutput):
        return [], [f"expected ProposerOutput, got {type(parsed).__name__}"]
    schemes, errors = parse_output(
        parsed,
        site=site,
        round_number=round_number,
        strategist=strategist,
        n=n,
        history_ids=history_ids,
        model=result.call.model_served,
    )
    for error in _raw_element_drops(
        result.raw_text,
        round_number=round_number,
        strategist=strategist,
        kept=len(schemes),
    ):
        scheme_id = error.split(":", 1)[0]
        already_recorded = any(
            existing.startswith(f"{scheme_id}:") and "beyond 6" in existing
            for existing in errors
        )
        if not already_recorded:
            errors.append(error)
    return schemes, errors


def canonical_bank_order(scheme: Scheme) -> list[int]:
    """Indices in the order used by canonical deduplication and evaluation."""
    return sorted(
        range(len(scheme.bank_elements)),
        key=lambda index: json.dumps(
            scheme.bank_elements[index].model_dump(),
            sort_keys=True,
            separators=(",", ":"),
        ),
    )


def canonical_key(scheme: Scheme) -> str:
    """Canonical JSON of the scheme's sorted bank elements (AI §4)."""
    elements = [
        scheme.bank_elements[i].model_dump() for i in canonical_bank_order(scheme)
    ]
    return json.dumps(elements, sort_keys=True, separators=(",", ":"))


@dataclass(frozen=True)
class Duplicate:
    scheme: Scheme
    original_id: str


def dedupe(
    schemes: Sequence[Scheme],
    evaluated: Mapping[str, str] | None = None,
) -> tuple[list[Scheme], list[Duplicate]]:
    """Split schemes into first-seen unique schemes and duplicates.

    ``evaluated`` maps canonical keys to the id of a scheme already evaluated.
    The first occurrence within ``schemes`` wins for later duplicates.
    """
    known = dict(evaluated or {})
    unique: list[Scheme] = []
    duplicates: list[Duplicate] = []
    for scheme in schemes:
        key = canonical_key(scheme)
        if key in known:
            duplicates.append(Duplicate(scheme=scheme, original_id=known[key]))
        else:
            known[key] = scheme.scheme_id
            unique.append(scheme)
    return unique, duplicates


def duplicate_diagnostic(original_id: str) -> Diagnostic:
    """The single diagnostic attached to a deduplicated run (AI §4)."""
    return Diagnostic(
        code="duplicate",
        severity="info",
        source="session",
        message=f"Duplicate of {original_id}",
    )
