"""Feedback history block for rounds after the first (AI §3)."""

from __future__ import annotations

import json
import math
from collections.abc import Sequence
from dataclasses import dataclass

from breakline.ai.canonical import canonicalise_signed_zero
from breakline.contracts import RunRecord, Scheme

TOP_N = 6
MAX_DIAGNOSTICS = 3
HISTORY_TOKEN_CAP = 2500
_SEVERITY_RANK = {"critical": 0, "warning": 1, "info": 2}
HISTORY_LEGEND = (
    "Element summaries: templates=[[template_id,crest_raise_m],...]; "
    "banks=[[kind,bank,setback_m,from_ch_m,to_ch_m,crest_m_aod],...]; "
    "polylines=<count> (coordinates omitted); empty summaries omitted; "
    "diagnostic element_index is zero-based in bank → polyline → template "
    "element order."
)


@dataclass
class _Entry:
    kind: str
    position: int
    score: float
    line: str


def _compact(payload: dict) -> str:
    return json.dumps(
        canonicalise_signed_zero(payload),
        separators=(",", ":"),
        ensure_ascii=False,
    )


def _element_summaries(scheme: Scheme) -> dict:
    summaries: dict = {}
    if scheme.template_elements:
        summaries["templates"] = [
            [template.template_id, template.crest_raise_m]
            for template in scheme.template_elements
        ]
    if scheme.bank_elements:
        summaries["banks"] = [
            [
                bank.kind,
                bank.bank,
                bank.setback_m,
                bank.from_ch_m,
                bank.to_ch_m,
                bank.crest_m_aod,
            ]
            for bank in scheme.bank_elements
        ]
    if scheme.polyline_elements:
        summaries["polylines"] = len(scheme.polyline_elements)
    return summaries


def _cost(value: float) -> int:
    return int(round(value))


def _top_line(record: RunRecord) -> str:
    assert record.metrics is not None
    metrics = record.metrics
    payload = {
        "id": record.run_id,
        "score": round(metrics.score, 3),
        "protected": metrics.properties_protected,
        "newly_flooded": metrics.properties_newly_flooded,
        "cost_gbp": _cost(metrics.cost_gbp),
    }
    payload.update(_element_summaries(record.scheme))
    return _compact(payload)


def _diagnostics(record: RunRecord) -> list[dict]:
    ordered = sorted(
        enumerate(record.diagnostics),
        key=lambda item: (_SEVERITY_RANK.get(item[1].severity, 9), item[0]),
    )
    result: list[dict] = []
    for _, diagnostic in ordered[:MAX_DIAGNOSTICS]:
        item = {
            "severity": diagnostic.severity,
            "code": diagnostic.code,
            "message": diagnostic.message,
        }
        if diagnostic.element_index is not None:
            item["element_index"] = diagnostic.element_index
        result.append(item)
    return result


def _last_line(record: RunRecord) -> str:
    metrics = record.metrics
    metrics_payload = None
    if metrics is not None:
        metrics_payload = {
            "score": round(metrics.score, 3),
            "protected": metrics.properties_protected,
            "newly_flooded": metrics.properties_newly_flooded,
            "cost_gbp": _cost(metrics.cost_gbp),
            "feasible": metrics.feasible,
        }
    payload = {
        "id": record.run_id,
        "label": record.scheme.label,
        "metrics": metrics_payload,
        "diagnostics": _diagnostics(record),
    }
    payload.update(_element_summaries(record.scheme))
    return _compact(payload)


def _top_records(records: Sequence[RunRecord]) -> list[RunRecord]:
    feasible = [
        record
        for record in records
        if record.simulated and record.metrics is not None and record.metrics.feasible
    ]
    feasible.sort(key=lambda record: (-record.metrics.score, record.run_id))
    return feasible[:TOP_N]


def _render(top_lines: list[str], last_lines: list[str]) -> str:
    blocks: list[str] = []
    if top_lines:
        blocks.append("TOP SO FAR:\n" + "\n".join(top_lines))
    if last_lines:
        blocks.append("YOUR LAST ROUND:\n" + "\n".join(last_lines))
    if not blocks:
        return ""
    return "HISTORY\n" + "\n".join(blocks) + "\n" + HISTORY_LEGEND


def _estimate_tokens(text: str) -> int:
    return (len(text) + 3) // 4


def history_block(
    *,
    top: Sequence[RunRecord] = (),
    last_round: Sequence[RunRecord] = (),
    token_cap: int = HISTORY_TOKEN_CAP,
) -> str:
    """Render the feedback history, dropping the lowest-ranked entries first."""
    entries: list[_Entry] = []
    for position, record in enumerate(_top_records(top)):
        entries.append(_Entry("top", position, record.metrics.score, _top_line(record)))
    for position, record in enumerate(last_round):
        score = record.metrics.score if record.metrics is not None else -math.inf
        entries.append(_Entry("last", position, score, _last_line(record)))

    while entries:
        text = _render(
            [entry.line for entry in entries if entry.kind == "top"],
            [entry.line for entry in entries if entry.kind == "last"],
        )
        if _estimate_tokens(text) <= token_cap:
            return text
        worst = min(
            enumerate(entries),
            key=lambda item: (
                item[1].score,
                0 if item[1].kind == "last" else 1,
                -item[1].position,
            ),
        )[0]
        entries.pop(worst)
    return ""
