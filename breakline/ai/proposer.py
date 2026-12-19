"""Parse proposer output into schemes and deduplicate them (AI §4)."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from pydantic import BaseModel, ValidationError

from breakline.ai.canonical import canonicalise_signed_zero
from breakline.ai.clients import LlmResult
from breakline.ai.prompts.strategists import get_strategist
from breakline.contracts import (
    BankElement,
    Diagnostic,
    ProposedElement,
    ProposerOutput,
    Scheme,
    SchemeOrigin,
    TemplateElement,
)
from breakline.schemes.templates import TemplateLine, template_catalogue
from breakline.sites.sitepack import SitePack

MAX_ELEMENTS = 6
SCHEME_ID_RE = re.compile(r"r\d{2}-s\d+-\d+")


def _trim_raw_scheme(item: dict) -> bool:
    elements = item.get("elements")
    templates = item.get("template_elements")
    if (elements is not None and not isinstance(elements, list)) or (
        templates is not None and not isinstance(templates, list)
    ):
        return False
    elements_list = elements if isinstance(elements, list) else []
    templates_list = templates if isinstance(templates, list) else []
    total = len(elements_list) + len(templates_list)
    if total <= MAX_ELEMENTS:
        return False
    kept_elements = elements_list[:MAX_ELEMENTS]
    remaining = MAX_ELEMENTS - len(kept_elements)
    kept_templates = templates_list[:remaining]
    if elements is not None:
        item["elements"] = kept_elements
    if templates is not None:
        item["template_elements"] = kept_templates
    return True


def normalise_proposer_text(raw_text: str) -> str:
    """Trim combined bank/template elements beyond 6 in raw JSON before validation.

    AI §4 records "drop elements beyond 6" as parser normalisation, but the
    shared ``ProposedScheme`` contract enforces the combined 1-6 limit. This
    narrowly scoped input normaliser makes that rule reachable through the real
    provider validation path without loosening the contract: everything else
    still goes through strict ``ProposerOutput`` validation. Bank elements are
    kept before template elements, matching the scheme's index order.
    """
    try:
        payload = json.loads(raw_text)
    except (TypeError, ValueError):
        return raw_text
    if not isinstance(payload, dict) or not isinstance(payload.get("schemes"), list):
        return raw_text
    changed = False
    for item in payload["schemes"]:
        if isinstance(item, dict) and _trim_raw_scheme(item):
            changed = True
    if not changed:
        return raw_text
    return json.dumps(payload, separators=(",", ":"), ensure_ascii=False)


def _raw_element_drops(
    raw_text: str, *, round_number: int, strategist: int, considered: int
) -> list[str]:
    try:
        payload = json.loads(raw_text)
    except (TypeError, ValueError):
        return []
    if not isinstance(payload, dict) or not isinstance(payload.get("schemes"), list):
        return []
    errors: list[str] = []
    for k, item in enumerate(payload["schemes"][:considered]):
        if not isinstance(item, dict):
            continue
        elements = item.get("elements")
        templates = item.get("template_elements")
        if (elements is not None and not isinstance(elements, list)) or (
            templates is not None and not isinstance(templates, list)
        ):
            continue
        total = (len(elements) if isinstance(elements, list) else 0) + (
            len(templates) if isinstance(templates, list) else 0
        )
        if total > MAX_ELEMENTS:
            errors.append(
                f"r{round_number:02}-s{strategist}-{k}: dropped "
                f"{total - MAX_ELEMENTS} elements beyond {MAX_ELEMENTS}"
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


def _trim_combined_elements(
    elements: list[ProposedElement],
    templates: list[TemplateElement],
) -> tuple[list[ProposedElement], list[TemplateElement], int]:
    total = len(elements) + len(templates)
    if total <= MAX_ELEMENTS:
        return elements, templates, 0
    dropped = total - MAX_ELEMENTS
    kept_elements = elements[:MAX_ELEMENTS]
    remaining = MAX_ELEMENTS - len(kept_elements)
    return kept_elements, templates[:remaining], dropped


def _normalise_templates(
    templates: Sequence[TemplateElement],
    *,
    scheme_id: str,
    site: SitePack,
    catalogue: Mapping[str, TemplateLine],
    errors: list[str],
) -> list[TemplateElement] | None:
    seen: set[str] = set()
    result: list[TemplateElement] = []
    rejected = False
    for index, template in enumerate(templates):
        if getattr(template, "coords", None) is not None:
            errors.append(
                f"{scheme_id} template {index}: template coordinates are not accepted"
            )
            rejected = True
            continue
        try:
            checked = TemplateElement.model_validate(template.model_dump())
        except ValidationError as exc:
            message = exc.errors()[0].get("msg", "invalid template element")
            errors.append(f"{scheme_id} template {index}: {message}")
            rejected = True
            continue
        if checked.template_id in seen:
            errors.append(
                f"{scheme_id} template {index}: duplicate template_id "
                f"{checked.template_id!r}"
            )
            rejected = True
            continue
        seen.add(checked.template_id)
        if checked.template_id not in catalogue:
            errors.append(
                f"{scheme_id} template {index}: unknown template_id "
                f"{checked.template_id!r} for site {site.manifest.site_id}"
            )
            rejected = True
            continue
        result.append(checked)
    return None if rejected else result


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

    catalogue = (
        template_catalogue(site)
        if any(item.template_elements for item in proposed)
        else {}
    )
    schemes: list[Scheme] = []
    for k, item in enumerate(proposed):
        scheme_id = f"r{round_number:02}-s{strategist}-{k}"
        elements = list(item.elements)
        templates = list(item.template_elements)
        elements, templates, dropped = _trim_combined_elements(elements, templates)
        if dropped:
            errors.append(
                f"{scheme_id}: dropped {dropped} elements beyond {MAX_ELEMENTS}"
            )
        if not elements and not templates:
            errors.append(f"{scheme_id}: scheme has no elements")
            continue
        template_elements = _normalise_templates(
            templates,
            scheme_id=scheme_id,
            site=site,
            catalogue=catalogue,
            errors=errors,
        )
        if template_elements is None:
            continue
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
                template_elements=template_elements,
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
        considered=min(len(parsed.schemes), n),
    ):
        scheme_id = error.split(":", 1)[0]
        already_recorded = any(
            existing.startswith(f"{scheme_id}:") and "beyond 6" in existing
            for existing in errors
        )
        if not already_recorded:
            errors.append(error)
    return schemes, errors


def _canonical_dump(element: BaseModel) -> dict:
    return canonicalise_signed_zero(element.model_dump())


def _canonical_element(element: BaseModel) -> BaseModel:
    return element.model_copy(update=_canonical_dump(element))


def _canonical_order(elements: Sequence[BaseModel]) -> list[int]:
    return sorted(
        range(len(elements)),
        key=lambda index: json.dumps(
            _canonical_dump(elements[index]),
            sort_keys=True,
            separators=(",", ":"),
        ),
    )


def canonical_bank_order(scheme: Scheme) -> list[int]:
    """Indices of bank elements in canonical deduplication/evaluation order."""
    return _canonical_order(scheme.bank_elements)


def canonical_polyline_order(scheme: Scheme) -> list[int]:
    """Indices of polyline elements in canonical deduplication/evaluation order."""
    return _canonical_order(scheme.polyline_elements)


def canonical_template_order(scheme: Scheme) -> list[int]:
    """Indices of template elements in canonical deduplication/evaluation order."""
    return _canonical_order(scheme.template_elements)


def canonical_index_order(scheme: Scheme) -> list[int]:
    """Owner flattened indices in canonical bank -> polyline -> template order."""
    bank_count = len(scheme.bank_elements)
    poly_count = len(scheme.polyline_elements)
    return [
        *canonical_bank_order(scheme),
        *(bank_count + index for index in canonical_polyline_order(scheme)),
        *(
            bank_count + poly_count + index
            for index in canonical_template_order(scheme)
        ),
    ]


def canonical_scheme(scheme: Scheme) -> Scheme:
    """Copy the scheme with canonical element order and signed-zero values."""
    return scheme.model_copy(
        update={
            "bank_elements": [
                _canonical_element(scheme.bank_elements[index])
                for index in canonical_bank_order(scheme)
            ],
            "polyline_elements": [
                _canonical_element(scheme.polyline_elements[index])
                for index in canonical_polyline_order(scheme)
            ],
            "template_elements": [
                _canonical_element(scheme.template_elements[index])
                for index in canonical_template_order(scheme)
            ],
        }
    )


def canonical_key(scheme: Scheme) -> str:
    """Canonical JSON of sorted bank, polyline and template elements (AI §4)."""
    elements = [
        *[
            _canonical_dump(scheme.bank_elements[index])
            for index in canonical_bank_order(scheme)
        ],
        *[
            _canonical_dump(scheme.polyline_elements[index])
            for index in canonical_polyline_order(scheme)
        ],
        *[
            _canonical_dump(scheme.template_elements[index])
            for index in canonical_template_order(scheme)
        ],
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
