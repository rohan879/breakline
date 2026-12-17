"""Feedback history block for rounds after the first (AI §3)."""

from __future__ import annotations

import json
import math
from collections.abc import Sequence
from dataclasses import dataclass

from breakline.contracts import RunRecord

TOP_N = 6
MAX_DIAGNOSTICS = 3
HISTORY_TOKEN_CAP = 2500
_SEVERITY_RANK = {"critical": 0, "warning": 1, "info": 2}


@dataclass
class _Entry:
    kind: str
    position: int
    score: float
    line: str


def _compact(payload: dict) -> str:
    return json.dumps(payload, separators=(",", ":"), ensure_ascii=False)


def _cost(value: float) -> int:
    return int(round(value))


def _top_line(record: RunRecord) -> str:
    assert record.metrics is not None
    metrics = record.metrics
    return _compact(
        {
            "id": record.run_id,
            "score": round(metrics.score, 3),
            "protected": metrics.properties_protected,
            "newly_flooded": metrics.properties_newly_flooded,
            "cost_gbp": _cost(metrics.cost_gbp),
        }
    )


def _diagnostics(record: RunRecord) -> list[dict]:
    ordered = sorted(
        enumerate(record.diagnostics),
        key=lambda item: (_SEVERITY_RANK.get(item[1].severity, 9), item[0]),
    )
    return [
        {
            "severity": diagnostic.severity,
            "code": diagnostic.code,
            "message": diagnostic.message,
        }
        for _, diagnostic in ordered[:MAX_DIAGNOSTICS]
    ]


def _last_line(record: RunRecord) -> str:
    metrics = record.metrics
    payload = None
    if metrics is not None:
        payload = {
            "score": round(metrics.score, 3),
            "protected": metrics.properties_protected,
            "newly_flooded": metrics.properties_newly_flooded,
            "cost_gbp": _cost(metrics.cost_gbp),
            "feasible": metrics.feasible,
        }
    return _compact(
        {
            "id": record.run_id,
            "label": record.scheme.label,
            "metrics": payload,
            "diagnostics": _diagnostics(record),
        }
    )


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
    return "HISTORY\n" + "\n".join(blocks)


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
