"""Evidence summary and Markdown report generation (EVALUATION §4-8)."""

from __future__ import annotations

import json
import math
import subprocess
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from statistics import median
from typing import Any

from breakline.ai.proposer import canonical_key
from breakline.bench.harness import (
    BenchConfig,
    benchmark_cell,
    load_completed_sessions,
    load_config,
)
from breakline.contracts import EvidenceSummary, RunRecord, SessionEvent, SessionInfo

REPO_ROOT = Path(__file__).resolve().parents[2]
RESULTS_DIR = REPO_ROOT / "bench" / "results"
USER_VALUE_DIR = REPO_ROOT / "bench" / "user_value"
EVIDENCE_DIR = REPO_ROOT / "web" / "public" / "evidence"
REPLAYS_DIR = REPO_ROOT / "web" / "public" / "replays"

SPEED_ARMS = ("ultrafast", "standard", "frontier")
SPEED_SEEDS = frozenset({0, 1, 2})
C3_OPPONENTS = ("random", "nsga")
DUPLICATE_PREFIX = "Duplicate of "

CLAIMS = (
    (
        "C1",
        "The simulator reproduces the recorded November 2000 flood at Bewdley "
        "(CSI ≥ 0.60)",
    ),
    ("C2", "16 schemes are simulated in ≤ 3 s on an 8-core laptop"),
    (
        "C3",
        "With simulator feedback, the AI finds better feasible schemes than random "
        "search and NSGA-II at the same 128-simulation budget",
    ),
    (
        "C4",
        "Ultra-fast reaches the same score ≥ 2× sooner than standard Fireworks and "
        "≥ 3× sooner than Claude Opus 5.5",
    ),
    (
        "C5",
        "Every number on screen is re-simulated by `breakline verify` from committed logs",
    ),
    (
        "C6",
        "The top schemes keep their rank under roughness, bed and inflow uncertainty "
        "(robustness share reported)",
    ),
    (
        "C7",
        "In a team-run trial (two team members, not practising flood engineers), "
        "Breakline found an equal or better full-window-verified scheme with less "
        "active human time than manual exploration with the same simulator",
    ),
)


@dataclass
class SessionAnalysis:
    info: SessionInfo
    events: list[SessionEvent]
    brief_id: str
    arm: str
    seed: int
    model: str
    screen_runs: list[tuple[float, RunRecord]]
    best_at: dict[str, float | None]
    verified_best: float | None
    valid_rate: float
    repair_rate: float | None
    usd: float
    sims: int
    session_length_s: float
    llm_s_per_round: float | None
    tok_s: float | None
    ttft_s: float | None
    first_feasible_t: float | None
    time_to_target_s: float | None = None


@dataclass
class C3Comparison:
    brief_id: str
    opponent: str
    verdict: str
    uf_best128: float | None
    opp_best128: float | None
    uf_verified: float | None
    opp_verified: float | None
    wins: int
    pairs: int


@dataclass
class ReportData:
    summary: EvidenceSummary
    analyses: list[SessionAnalysis]
    c3: dict[str, Any]
    c4: dict[str, Any]
    c7: dict[str, Any]
    user_value_rows: list[dict]
    speed_analyses: dict[tuple[str, int], SessionAnalysis] = field(default_factory=dict)
    original_b2: str = ""


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _display_score(value: float | None) -> float | None:
    if value is None or not math.isfinite(value):
        return None
    return value


def _score_median(values: Sequence[float | None]) -> float:
    if not values:
        return -math.inf
    return float(
        median([-math.inf if value is None else float(value) for value in values])
    )


def _optional_median(values: Sequence[float | None]) -> float | None:
    numbers = [float(value) for value in values if value is not None]
    return float(median(numbers)) if numbers else None


def _median_censored(values: Sequence[float | None]) -> tuple[float | None, bool]:
    """Median of times where None is censored (+inf). Returns (value, censored)."""
    if not values:
        return None, True
    ordered = sorted(
        values, key=lambda value: (value is None, 0.0 if value is None else value)
    )
    count = len(ordered)
    if count % 2:
        middle = ordered[count // 2]
        return (None, True) if middle is None else (float(middle), False)
    left = ordered[count // 2 - 1]
    right = ordered[count // 2]
    if left is None or right is None:
        return None, True
    return (float(left) + float(right)) / 2.0, False


def _is_duplicate(record: RunRecord) -> bool:
    return any(diagnostic.code == "duplicate" for diagnostic in record.diagnostics)


def _is_screen_scheme_run(record: RunRecord) -> bool:
    return (
        record.window == "screen"
        and record.simulated
        and record.run_id != "b-nothing"
        and not record.run_id.startswith("v-")
        and not _is_duplicate(record)
    )


def _is_verified_run(record: RunRecord) -> bool:
    return (
        record.window == "full"
        and record.simulated
        and record.run_id.startswith("v-")
        and record.run_id != "v-b-nothing"
        and not _is_duplicate(record)
    )


def _is_valid_compile(diagnostics: Sequence) -> bool:
    return not any(
        diagnostic.source == "compiler" and diagnostic.severity == "critical"
        for diagnostic in diagnostics
    )


def _original_record(record: RunRecord, by_id: Mapping[str, RunRecord]) -> RunRecord:
    seen: set[str] = set()
    while _is_duplicate(record) and record.run_id not in seen:
        seen.add(record.run_id)
        message = next(
            (d.message for d in record.diagnostics if d.code == "duplicate"), ""
        )
        if not message.startswith(DUPLICATE_PREFIX):
            break
        original = by_id.get(message[len(DUPLICATE_PREFIX) :])
        if original is None:
            break
        record = original
    return record


def _match_record(
    scheme,
    round_number: int | None,
    by_id: Mapping[str, RunRecord],
    by_round: Mapping[int | None, list[RunRecord]],
) -> RunRecord | None:
    candidates = by_round.get(round_number, [])
    direct = by_id.get(scheme.scheme_id)
    if (
        direct is not None
        and direct.scheme.scheme_id == scheme.scheme_id
        and any(record is direct for record in candidates)
    ):
        return direct
    for record in candidates:
        if record.scheme == scheme:
            return record
    key = canonical_key(scheme)
    for record in candidates:
        if canonical_key(record.scheme) == key:
            return record
    for record in by_id.values():
        if canonical_key(record.scheme) == key:
            return record
    return None


def _proposal_diagnostics(
    events: Sequence[SessionEvent],
    by_id: Mapping[str, RunRecord],
    by_round: Mapping[int | None, list[RunRecord]],
) -> list[tuple[int | None, str, list]]:
    result: list[tuple[int | None, str, list]] = []
    for event in events:
        if event.type != "proposals.received":
            continue
        diagnostics = []
        for scheme in event.schemes:
            record = _match_record(scheme, event.round, by_id, by_round)
            if record is None:
                diagnostics.append(None)
            else:
                diagnostics.append(_original_record(record, by_id).diagnostics)
        result.append((event.round, event.strategist, diagnostics))
    return result


def _analyse_session(
    info: SessionInfo, events: list[SessionEvent], brief_id: str
) -> SessionAnalysis:
    records = [event.record for event in events if event.type == "run.completed"]
    by_id = {record.run_id: record for record in records}
    by_round: dict[int | None, list[RunRecord]] = {}
    for event in events:
        if event.type == "run.completed":
            by_round.setdefault(event.round, []).append(event.record)

    started_t = next(
        (event.t for event in events if event.type == "session.started"), 0.0
    )
    terminal = next(
        (event for event in reversed(events) if event.type == "session.completed"),
        None,
    )
    end_t = (
        terminal.t if terminal is not None else (events[-1].t if events else started_t)
    )
    session_length_s = max(0.0, end_t - started_t)

    screen_runs = [
        (event.t - started_t, event.record)
        for event in events
        if event.type == "run.completed" and _is_screen_scheme_run(event.record)
    ]
    sims = len(screen_runs)
    best_at: dict[str, float | None] = {}
    running_best: float | None = None
    for index, (_t, record) in enumerate(screen_runs, start=1):
        metrics = record.metrics
        if metrics is not None and metrics.feasible:
            running_best = (
                metrics.score
                if running_best is None
                else max(running_best, metrics.score)
            )
        for threshold in (32, 64, 128):
            if index == threshold:
                best_at[str(threshold)] = running_best
    for threshold in (32, 64, 128):
        best_at.setdefault(str(threshold), running_best)

    verified_scores = [
        event.record.metrics.score
        for event in events
        if event.type == "run.completed"
        and _is_verified_run(event.record)
        and event.record.metrics is not None
        and event.record.metrics.feasible
    ]
    verified_best = max(verified_scores) if verified_scores else None

    first_feasible_t = next(
        (
            t_rel
            for t_rel, record in screen_runs
            if record.metrics is not None and record.metrics.feasible
        ),
        None,
    )

    proposal_diagnostics = _proposal_diagnostics(events, by_id, by_round)
    total_proposals = sum(len(diags) for _, _, diags in proposal_diagnostics)
    valid_proposals = sum(
        1
        for _, _, diags in proposal_diagnostics
        for diag_list in diags
        if diag_list is not None and _is_valid_compile(diag_list)
    )
    valid_rate = valid_proposals / total_proposals if total_proposals else 0.0

    repair_rate: float | None = None
    if info.arm.provider in ("fireworks", "anthropic"):
        codes_by_round: dict[tuple[int | None, str], set[str]] = {}
        for round_number, strategist, diags in proposal_diagnostics:
            bucket = codes_by_round.setdefault((round_number, strategist), set())
            for diag_list in diags:
                if diag_list is None:
                    continue
                bucket.update(
                    diagnostic.code
                    for diagnostic in diag_list
                    if diagnostic.severity == "critical"
                )
        strategists = sorted({strategist for _, strategist in codes_by_round})
        numerator = 0
        denominator = 0
        for strategist in strategists:
            rounds = sorted(
                round_number
                for round_number, name in codes_by_round
                if name == strategist and round_number is not None
            )
            for round_number in rounds:
                next_key = (round_number + 1, strategist)
                if next_key not in codes_by_round:
                    continue
                current = codes_by_round[(round_number, strategist)]
                following = codes_by_round[next_key]
                numerator += len(current - following)
                denominator += len(current)
        if denominator:
            repair_rate = numerator / denominator

    usd = (
        sum(float(value) for value in terminal.totals.cost_usd.values())
        if terminal is not None
        else 0.0
    )

    round_llm = [
        event.round_llm_s for event in events if event.type == "round.completed"
    ]
    llm_s_per_round = float(median(round_llm)) if round_llm else None

    calls = [
        event.call
        for event in events
        if event.type == "proposals.received" and event.call is not None
    ]
    tok_values = [
        call.tokens_out / (call.latency_s - call.ttft_s)
        for call in calls
        if call.ttft_s is not None
        and call.latency_s is not None
        and call.latency_s > call.ttft_s
    ]
    tok_s = float(median(tok_values)) if tok_values else None
    ttft_values = [call.ttft_s for call in calls if call.ttft_s is not None]
    ttft_s = float(median(ttft_values)) if ttft_values else None

    return SessionAnalysis(
        info=info,
        events=events,
        brief_id=brief_id,
        arm=info.arm.arm_id,
        seed=info.arm.seed,
        model=info.arm.proposer_model or "",
        screen_runs=screen_runs,
        best_at=best_at,
        verified_best=verified_best,
        valid_rate=valid_rate,
        repair_rate=repair_rate,
        usd=usd,
        sims=sims,
        session_length_s=session_length_s,
        llm_s_per_round=llm_s_per_round,
        tok_s=tok_s,
        ttft_s=ttft_s,
        first_feasible_t=first_feasible_t,
    )


def _load_validation_rows(results_dir: Path) -> list[dict]:
    rows: list[dict] = []
    for path in sorted(results_dir.glob("validation_*.json")):
        doc = _read_json(path)
        site_id = doc.get("site_id")
        windows = doc.get("windows", {})
        window_order = [name for name in ("screen", "full") if name in windows]
        window_order += sorted(name for name in windows if name not in window_order)
        for window in window_order:
            for item in windows[window].get("events", []):
                rows.append(
                    {
                        "site_id": site_id,
                        "event_id": item.get("event_id"),
                        "window": window,
                        "csi": item.get("csi"),
                        "hit_rate": item.get("hit_rate"),
                        "far": item.get("false_alarm_ratio"),
                        "bias": item.get("bias"),
                        "gauge_peak_error_m": item.get("gauge_peak_error_m"),
                        "mass_error_pct": item.get("mass_error_pct"),
                        "plane_csi": item.get("plane_csi"),
                        "image": item.get("overlay_png"),
                    }
                )
    rows.sort(
        key=lambda row: (
            row["site_id"] or "",
            row["event_id"] or "",
            row["window"] or "",
        )
    )
    return rows


def _load_engine_rows(results_dir: Path) -> list[dict]:
    rows: list[dict] = []
    for path in sorted(results_dir.glob("engine_*.json")):
        doc = _read_json(path)
        rows.append(
            {
                "site_id": doc.get("site_id"),
                "host": doc.get("host"),
                "cpu": doc.get("cpu_model"),
                "cores": doc.get("cores"),
                "n": doc.get("n"),
                "window": doc.get("window"),
                "median_s": doc.get("median_s"),
                "p95_s": doc.get("p95_s"),
            }
        )
    rows.sort(
        key=lambda row: (
            row["site_id"] or "",
            row["host"] or "",
            row["window"] or "",
            row["n"] if isinstance(row["n"], int) else 0,
        )
    )
    return rows


def _normalise_llm_micro(doc: Any) -> list[dict]:
    if isinstance(doc, dict):
        for key in ("models", "rows", "results"):
            if isinstance(doc.get(key), list):
                doc = doc[key]
                break
        else:
            items = []
            for model, payload in sorted(doc.items()):
                if isinstance(payload, dict):
                    items.append({"model": model, **payload})
            doc = items
    if not isinstance(doc, list):
        return []
    if all(isinstance(item, dict) and "ttft_s_median" in item for item in doc):
        rows = []
        for item in doc:
            rows.append(
                {
                    "model": item.get("model"),
                    "n": item.get("n"),
                    "ttft_s_median": item.get("ttft_s_median"),
                    "tok_s_median": item.get("tok_s_median"),
                    "latency_s_median": item.get("latency_s_median"),
                }
            )
        return sorted(rows, key=lambda row: row["model"] or "")
    grouped: dict[str, list[dict]] = {}
    for item in doc:
        if isinstance(item, dict) and item.get("model"):
            grouped.setdefault(str(item["model"]), []).append(item)
    rows = []
    for model in sorted(grouped):
        items = grouped[model]
        ttft = _optional_median(
            [item.get("ttft_s") for item in items if item.get("ttft_s") is not None]
        )
        tok = _optional_median(
            [
                item.get("tokens_per_s")
                for item in items
                if item.get("tokens_per_s") is not None
            ]
        )
        latency = _optional_median(
            [
                item.get("latency_s")
                for item in items
                if item.get("latency_s") is not None
            ]
        )
        rows.append(
            {
                "model": model,
                "n": len(items),
                "ttft_s_median": ttft,
                "tok_s_median": tok,
                "latency_s_median": latency,
            }
        )
    return rows


def _load_llm_micro(results_dir: Path) -> list[dict]:
    path = results_dir / "llm_micro.json"
    if not path.is_file():
        return []
    return _normalise_llm_micro(_read_json(path))


def _load_robustness_rows(results_dir: Path) -> list[dict]:
    rows: list[dict] = []
    for path in sorted(results_dir.glob("robust_*.json")):
        doc = _read_json(path)
        rows.append(
            {
                "session_id": doc.get("session_id"),
                "top_stays_first_share": doc.get("top_stays_first_share"),
                "kendall_tau_median": doc.get("kendall_tau_median"),
                "schemes": [
                    {
                        "run_id": item.get("run_id"),
                        "protected_min": item.get("protected_min"),
                        "protected_median": item.get("protected_median"),
                        "protected_max": item.get("protected_max"),
                    }
                    for item in doc.get("schemes", [])
                ],
            }
        )
    rows.sort(key=lambda row: row["session_id"] or "")
    return rows


def _load_verification_rows(results_dir: Path) -> list[dict]:
    rows: list[dict] = []
    for path in sorted(results_dir.glob("verify_*.json")):
        doc = _read_json(path)
        rows.append(
            {
                "session_id": doc.get("session_id"),
                "runs": doc.get("runs"),
                "mismatches": doc.get("mismatches"),
                "ok": doc.get("ok"),
            }
        )
    rows.sort(key=lambda row: row["session_id"] or "")
    return rows


def _load_user_value_records(user_value_dir: Path) -> list[tuple[Path, dict]]:
    if not user_value_dir.is_dir():
        return []
    records: list[tuple[Path, dict]] = []
    for path in sorted(user_value_dir.glob("*.json")):
        doc = _read_json(path)
        if not isinstance(doc, dict):
            continue
        if "participant" not in doc:
            continue
        if "manual" not in doc or "breakline" not in doc:
            raise ValueError(f"malformed user-value record {path}")
        records.append((path, doc))
    records.sort(key=lambda item: (str(item[1].get("participant", "")), item[0].name))
    return records


def _load_config_for_report(
    results_dir: Path, config_path: Path | None
) -> BenchConfig | None:
    if config_path is not None:
        return load_config(config_path)
    candidate = results_dir.parent / "configs" / "ai_contribution.yaml"
    if candidate.is_file():
        return load_config(candidate)
    return None


def _best128(row: Mapping[str, Any]) -> float | None:
    best_at = row.get("best_at") or {}
    value = best_at.get("128")
    return None if value is None else float(value)


def _compare_c3(rows: Sequence[dict], brief_id: str, opponent: str) -> C3Comparison:
    uf_rows = sorted(
        (
            row
            for row in rows
            if row["brief_id"] == brief_id and row["arm"] == "ultrafast"
        ),
        key=lambda row: row["seed"],
    )
    opp_rows = sorted(
        (row for row in rows if row["brief_id"] == brief_id and row["arm"] == opponent),
        key=lambda row: row["seed"],
    )
    uf_best_med = _score_median([_best128(row) for row in uf_rows])
    opp_best_med = _score_median([_best128(row) for row in opp_rows])
    uf_ver_med = _score_median([row.get("verified_best") for row in uf_rows])
    opp_ver_med = _score_median([row.get("verified_best") for row in opp_rows])
    uf_by_seed = {row["seed"]: _best128(row) for row in uf_rows}
    opp_by_seed = {row["seed"]: _best128(row) for row in opp_rows}
    paired = sorted(set(uf_by_seed) & set(opp_by_seed))
    wins = sum(
        1
        for seed in paired
        if (-math.inf if uf_by_seed[seed] is None else uf_by_seed[seed])
        > (-math.inf if opp_by_seed[seed] is None else opp_by_seed[seed])
    )
    if not uf_rows or not opp_rows or len(paired) < 3:
        verdict = "pending"
    else:
        screening = uf_best_med > opp_best_med and wins >= 2
        full = uf_ver_med > opp_ver_med
        if screening and full:
            verdict = "beats"
        elif screening and not full:
            verdict = "screening only"
        else:
            verdict = "loses"
    return C3Comparison(
        brief_id=brief_id,
        opponent=opponent,
        verdict=verdict,
        uf_best128=_display_score(uf_best_med),
        opp_best128=_display_score(opp_best_med),
        uf_verified=_display_score(uf_ver_med),
        opp_verified=_display_score(opp_ver_med),
        wins=wins,
        pairs=len(paired),
    )


def _fmt(value: float | None, digits: int = 4) -> str:
    if value is None:
        return "none"
    return f"{value:.{digits}f}"


def _fmt_pct(value: float | None) -> str:
    if value is None:
        return "n/a"
    return f"{value * 100:.1f}%"


def _fmt_rate(value: float | None) -> str:
    if value is None:
        return "n/a"
    return f"{value:.3f}"


def _fmt_usd(value: float | None) -> str:
    if value is None:
        return "n/a"
    return f"${value:.4f}"


def _fmt_min(value: float | None) -> str:
    if value is None:
        return "not reached"
    return f"{value:.2f}"


def _fmt_bool(value: bool | None) -> str:
    if value is None:
        return "pending"
    return "yes" if value else "no"


def _c3_analysis(rows: Sequence[dict], brief_ids: Sequence[str]) -> dict[str, Any]:
    comparisons = [
        _compare_c3(rows, brief_id, opponent)
        for brief_id in brief_ids
        for opponent in C3_OPPONENTS
    ]
    feedback = [_compare_c3(rows, brief_id, "oneshot") for brief_id in brief_ids]
    by_key = {(item.brief_id, item.opponent): item for item in comparisons}
    wins_both = 0
    fully_evaluated = 0
    for brief_id in brief_ids:
        random_cmp = by_key[(brief_id, "random")]
        nsga_cmp = by_key[(brief_id, "nsga")]
        if random_cmp.verdict == "beats" and nsga_cmp.verdict == "beats":
            wins_both += 1
        if random_cmp.verdict != "pending" and nsga_cmp.verdict != "pending":
            fully_evaluated += 1
    if not brief_ids:
        holds: bool | None = None
    elif wins_both >= 2:
        holds = True
    elif len(brief_ids) >= 3 and fully_evaluated == len(brief_ids) and wins_both < 2:
        holds = False
    elif (
        len(brief_ids) >= 3
        and fully_evaluated >= 2
        and wins_both + (len(brief_ids) - fully_evaluated) < 2
    ):
        holds = False
    else:
        holds = None
    parts = []
    for brief_id in brief_ids:
        for opponent in C3_OPPONENTS:
            item = by_key[(brief_id, opponent)]
            parts.append(
                f"{brief_id} vs {opponent}: {item.verdict} "
                f"(best@128 {_fmt(item.uf_best128)} vs {_fmt(item.opp_best128)}, "
                f"verified_best {_fmt(item.uf_verified)} vs {_fmt(item.opp_verified)}, "
                f"wins {item.wins}/{item.pairs})"
            )
    if holds is None:
        verdict_text = "C3 pending"
    elif holds:
        verdict_text = "C3 holds"
    else:
        verdict_text = "C3 does not hold"
    numbers = "; ".join(parts) + ("; " if parts else "") + verdict_text
    return {
        "comparisons": comparisons,
        "feedback": feedback,
        "by_key": by_key,
        "wins_both": wins_both,
        "fully_evaluated": fully_evaluated,
        "holds": holds,
        "numbers": numbers,
    }


def _speedup_against(
    arm_median: float | None,
    arm_censored: bool,
    arm_length: float | None,
    uf_median: float | None,
    uf_censored: bool,
) -> tuple[float | None, bool, str]:
    if uf_censored:
        if arm_censored:
            return None, True, "not reached (both)"
        return 0.0, False, "0.00x"
    if uf_median is None:
        return None, True, "pending"
    if uf_median <= 0.0:
        return math.inf, False, "infinity"
    if arm_censored:
        if arm_length is None:
            return None, True, "pending"
        lower = arm_length / uf_median
        return lower, True, f"≥ {lower:.2f}x"
    if arm_median is None:
        return None, True, "pending"
    return arm_median / uf_median, False, f"{arm_median / uf_median:.2f}x"


def _c4_analysis(
    speed_rows: Sequence[dict],
    speed_analyses: Mapping[tuple[str, int], SessionAnalysis],
    target_score: float | None,
) -> dict[str, Any]:
    by_arm: dict[str, list[dict]] = {arm: [] for arm in SPEED_ARMS}
    for row in speed_rows:
        if row["arm"] in SPEED_ARMS and row["seed"] in SPEED_SEEDS:
            by_arm[row["arm"]].append(row)
    arm_details: dict[str, dict[str, Any]] = {}
    for arm in SPEED_ARMS:
        rows = sorted(by_arm.get(arm, []), key=lambda row: row["seed"])
        times = [row.get("time_to_target_s") for row in rows]
        med_time, censored = _median_censored(times)
        lengths = [
            speed_analyses[(arm, row["seed"])].session_length_s
            for row in rows
            if (arm, row["seed"]) in speed_analyses
        ]
        med_length = float(median(lengths)) if lengths else None
        arm_details[arm] = {
            "rows": rows,
            "count": len(rows),
            "median_time": med_time,
            "censored": censored,
            "median_session_length": med_length,
        }
    uf = arm_details["ultrafast"]
    for arm in SPEED_ARMS:
        detail = arm_details[arm]
        if arm == "ultrafast":
            speedup, speedup_censored, display = 1.0, False, "1.00x"
            if detail["censored"]:
                speedup, speedup_censored, display = None, True, "not reached"
        else:
            speedup, speedup_censored, display = _speedup_against(
                detail["median_time"],
                detail["censored"],
                detail["median_session_length"],
                uf["median_time"],
                uf["censored"],
            )
        detail["speedup"] = speedup
        detail["speedup_censored"] = speedup_censored
        detail["speedup_display"] = display

    complete = all(
        {row["seed"] for row in by_arm[arm]} == SPEED_SEEDS for arm in SPEED_ARMS
    )
    if not complete or target_score is None:
        holds: bool | None = None
    else:
        standard = arm_details["standard"]["speedup"]
        frontier = arm_details["frontier"]["speedup"]
        holds = (
            standard is not None
            and standard >= 2.0
            and frontier is not None
            and frontier >= 3.0
        )
    parts = []
    for arm in ("standard", "frontier"):
        detail = arm_details[arm]
        if detail["count"] == 0:
            parts.append(f"{arm}: pending")
            continue
        censored = " (censored)" if detail["censored"] else ""
        parts.append(
            f"{arm}: {detail['speedup_display']}{censored} "
            f"(median time {_fmt(detail['median_time'], 2)} s, "
            f"session {_fmt(detail['median_session_length'], 2)} s)"
        )
    verdict = (
        "pending" if holds is None else ("C4 holds" if holds else "C4 does not hold")
    )
    numbers = f"target {_fmt(target_score, 4)}; " + "; ".join(parts) + f"; {verdict}"
    return {
        "target_score": target_score,
        "arms": arm_details,
        "holds": holds,
        "numbers": numbers,
    }


def _manual_metrics(analysis: SessionAnalysis) -> dict[str, Any]:
    started_t = next(
        (event.t for event in analysis.events if event.type == "session.started"),
        0.0,
    )
    verification_start = next(
        (
            event.t - started_t
            for event in analysis.events
            if event.type == "verification.started"
        ),
        None,
    )
    active_s = (
        verification_start
        if verification_start is not None
        else analysis.session_length_s
    )
    submissions = sum(
        len(event.schemes)
        for event in analysis.events
        if event.type == "proposals.received"
    )
    return {
        "active_min": active_s / 60.0,
        "elapsed_min": analysis.session_length_s / 60.0,
        "configs_evaluated": analysis.sims,
        "first_feasible_min": (
            None
            if analysis.first_feasible_t is None
            else analysis.first_feasible_t / 60.0
        ),
        "best_screen": analysis.best_at.get("128"),
        "verified_best": analysis.verified_best,
        "interventions": submissions,
    }


def _match_manual_t(
    analysis: SessionAnalysis, manual_best: float | None
) -> float | None:
    if manual_best is None:
        return None
    for t_rel, record in analysis.screen_runs:
        metrics = record.metrics
        if metrics is not None and metrics.feasible and metrics.score >= manual_best:
            return t_rel
    return None


def _build_user_value_rows(
    records: Sequence[tuple[Path, dict]],
    analyses_by_id: Mapping[str, SessionAnalysis],
) -> tuple[list[dict], dict[str, Any]]:
    rows: list[dict] = []
    participant_rows: dict[str, dict[str, dict]] = {}
    used_sessions: set[str] = set()
    for path, record in records:
        participant = str(record.get("participant"))
        role = str(record.get("role", "team"))
        brief_id = str(record.get("brief_id", ""))
        manual_id = str(record.get("manual", {}).get("session_id", ""))
        breakline_id = str(record.get("breakline", {}).get("session_id", ""))
        pair_ids = {manual_id, breakline_id}
        if len(pair_ids) != 2 or pair_ids & used_sessions:
            raise ValueError(f"{path}: user-value evidence reuses a session ID")
        if role in participant_rows.get(participant, {}):
            raise ValueError(f"{path}: duplicate participant record for {participant}")
        used_sessions.update(pair_ids)
        if manual_id not in analyses_by_id:
            raise ValueError(
                f"{path}: manual session {manual_id!r} is not in bench/results/sessions"
            )
        if breakline_id not in analyses_by_id:
            raise ValueError(
                f"{path}: breakline session {breakline_id!r} is not in bench/results/sessions"
            )
        manual_analysis = analyses_by_id[manual_id]
        breakline_analysis = analyses_by_id[breakline_id]
        if manual_analysis.arm != "manual":
            raise ValueError(f"{path}: {manual_id!r} must use the manual arm")
        if breakline_analysis.arm != "ultrafast":
            raise ValueError(f"{path}: {breakline_id!r} must use the ultrafast arm")
        if manual_analysis.info.brief != breakline_analysis.info.brief:
            raise ValueError(f"{path}: manual and Breakline session briefs differ")
        manual = _manual_metrics(manual_analysis)
        manual_row = {
            "participant": participant,
            "role": role,
            "brief_id": brief_id,
            "arm": "manual",
            "session_id": manual_id,
            **manual,
            "match_manual_min": None,
        }
        rows.append(manual_row)

        breakline_record = record.get("breakline", {})
        try:
            brief_entry_s = float(breakline_record["brief_entry_s"])
            intervention_s = float(breakline_record["intervention_s"])
            review_s = float(breakline_record["review_s"])
            elapsed_s = float(breakline_record["elapsed_s"])
            interventions = int(breakline_record["interventions"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"{path}: malformed breakline record: {exc}") from exc
        first_feasible_s = breakline_analysis.first_feasible_t
        match_t = _match_manual_t(breakline_analysis, manual["best_screen"])
        breakline_row = {
            "participant": participant,
            "role": role,
            "brief_id": brief_id,
            "arm": "breakline",
            "session_id": breakline_id,
            "active_min": (brief_entry_s + intervention_s + review_s) / 60.0,
            "elapsed_min": elapsed_s / 60.0,
            "configs_evaluated": breakline_analysis.sims,
            "first_feasible_min": (
                None
                if first_feasible_s is None
                else (brief_entry_s + first_feasible_s) / 60.0
            ),
            "best_screen": breakline_analysis.best_at.get("128"),
            "verified_best": breakline_analysis.verified_best,
            "interventions": interventions,
            "match_manual_min": (
                None if match_t is None else (brief_entry_s + match_t) / 60.0
            ),
        }
        rows.append(breakline_row)
        participant_rows.setdefault(participant, {})[role] = {
            "manual": manual_row,
            "breakline": breakline_row,
        }

    team_holds: dict[str, bool] = {}
    details: dict[str, dict[str, Any]] = {}
    for participant, by_role in sorted(participant_rows.items()):
        for role, pair in by_role.items():
            if role != "team":
                continue
            manual_row = pair["manual"]
            breakline_row = pair["breakline"]
            manual_verified = manual_row["verified_best"]
            breakline_verified = breakline_row["verified_best"]
            if breakline_verified is None:
                quality_ok = False
            elif manual_verified is None:
                quality_ok = True
            else:
                quality_ok = breakline_verified >= manual_verified
            time_ok = breakline_row["active_min"] < manual_row["active_min"]
            holds = quality_ok and time_ok
            team_holds[participant] = holds
            details[participant] = {
                "holds": holds,
                "manual": manual_row,
                "breakline": breakline_row,
                "manual_wins_quality": (
                    manual_verified is not None
                    and breakline_verified is not None
                    and manual_verified > breakline_verified
                ),
            }
    required = {"P1", "P2"}
    if required <= set(team_holds):
        c7_holds: bool | None = all(team_holds[item] for item in sorted(required))
    else:
        c7_holds = None
    if not rows:
        numbers = "pending"
    else:
        parts = []
        for participant in sorted(details):
            item = details[participant]
            manual_row = item["manual"]
            breakline_row = item["breakline"]
            parts.append(
                f"{participant}: breakline verified_best "
                f"{_fmt(breakline_row['verified_best'])} vs manual "
                f"{_fmt(manual_row['verified_best'])}, active "
                f"{breakline_row['active_min']:.2f} vs {manual_row['active_min']:.2f} min "
                f"({'holds' if item['holds'] else 'does not hold'}"
                + (", manual wins on quality" if item["manual_wins_quality"] else "")
                + ")"
            )
        verdict = (
            "C7 pending"
            if c7_holds is None
            else ("C7 holds" if c7_holds else "C7 does not hold")
        )
        numbers = "; ".join(parts) + f"; {verdict}"
    return rows, {
        "participants": details,
        "team_holds": team_holds,
        "holds": c7_holds,
        "numbers": numbers,
        "team_count": len(team_holds),
    }


def _validation_claim(rows: Sequence[dict]) -> tuple[bool | None, str]:
    row = next(
        (
            item
            for item in rows
            if item["site_id"] == "bewdley"
            and item["event_id"] == "nov2000"
            and item["window"] == "full"
        ),
        None,
    )
    if row is None:
        return None, "pending"
    csi = row.get("csi")
    if csi is None:
        return None, "bewdley nov2000 full CSI none (threshold 0.60)"
    return csi >= 0.60, f"bewdley nov2000 full CSI {csi:.4f} (threshold 0.60)"


def _engine_claim(rows: Sequence[dict]) -> tuple[bool | None, str]:
    candidates = [
        row for row in rows if row.get("n") == 16 and row.get("window") == "screen"
    ]
    if not candidates:
        return None, "pending"
    qualifying = [
        row
        for row in candidates
        if isinstance(row.get("cores"), int) and row["cores"] >= 8
    ]
    if not qualifying:
        return None, "pending (no 8+ core measurement)"
    best = min(
        qualifying,
        key=lambda row: (
            float(row["median_s"])
            if isinstance(row.get("median_s"), (int, float))
            else math.inf
        ),
    )
    median_s = best.get("median_s")
    if not isinstance(median_s, (int, float)):
        return None, "pending"
    holds = any(
        isinstance(row.get("median_s"), (int, float)) and row["median_s"] <= 3.0
        for row in qualifying
    )
    return (
        holds,
        f"best 16x screen median {median_s:.3f} s on {best.get('host')} "
        f"({best.get('cpu')}, {best.get('cores')} cores); target <= 3.0 s",
    )


def _verification_claim(
    rows: Sequence[dict], replays_dir: Path | None
) -> tuple[bool | None, str]:
    if not rows:
        return None, "pending"
    mismatches = sum(int(row.get("mismatches") or 0) for row in rows)
    all_ok = all(
        row.get("ok") is True and int(row.get("mismatches") or 0) == 0 for row in rows
    )
    missing: list[str] = []
    if replays_dir is not None and (replays_dir / "sessions").is_dir():
        verified_ids = {str(row.get("session_id")) for row in rows}
        replay_ids = {
            path.name
            for path in (replays_dir / "sessions").iterdir()
            if path.is_dir() and (path / "session.json").is_file()
        }
        missing = sorted(replay_ids - verified_ids)
        if missing:
            all_ok = False
    numbers = f"{len(rows)} verification reports, {mismatches} mismatches"
    if missing:
        numbers += f"; {len(missing)} unverified replay sessions"
    return all_ok, numbers


def _robustness_claim(rows: Sequence[dict]) -> tuple[bool | None, str]:
    if not rows:
        return None, "pending"
    parts = []
    for row in rows:
        share = row.get("top_stays_first_share")
        tau = row.get("kendall_tau_median")
        parts.append(
            f"{row.get('session_id')}: top stays first "
            f"{_fmt_pct(share if isinstance(share, (int, float)) else None)}, "
            f"median tau {_fmt(tau if isinstance(tau, (int, float)) else None, 3)}"
        )
    return None, "; ".join(parts)


def build_report(
    results_dir: Path = RESULTS_DIR,
    user_value_dir: Path = USER_VALUE_DIR,
    *,
    config_path: Path | None = None,
    replays_dir: Path | None = None,
    git_sha: str | None = None,
    generated_utc: str | None = None,
) -> ReportData:
    """Read committed benchmark files and compute the evidence summary."""
    results_dir = Path(results_dir)
    user_value_dir = Path(user_value_dir)
    config = _load_config_for_report(results_dir, config_path)
    records = _load_user_value_records(user_value_dir)
    status_file = user_value_dir / "status.json"
    status = _read_json(status_file) if status_file.is_file() else {}
    cancelled = status.get("status") == "not measured"
    if cancelled and (records or status.get("participants") != 0):
        raise ValueError("Cancelled trial cannot have participant records")
    history = results_dir / "b2_original.md"
    trial_briefs = {
        str(record[arm].get("session_id", "")): str(record.get("brief_id", ""))
        for _, record in records
        for arm in ("manual", "breakline")
    }
    analyses_by_id: dict[str, SessionAnalysis] = {}
    benchmark: list[SessionAnalysis] = []
    for info, _path, events in load_completed_sessions(results_dir / "sessions"):
        if info.session_id in trial_briefs:
            analyses_by_id[info.session_id] = _analyse_session(
                info, events, trial_briefs[info.session_id]
            )
        elif (cell := benchmark_cell(info, events, config)) is not None:
            benchmark.append(_analyse_session(info, events, cell.brief_id))
    user_value_rows, c7 = _build_user_value_rows(records, analyses_by_id)
    if cancelled:
        c7.update(numbers="not measured", reason=status["reason"])

    deduped: dict[tuple[str, str, int], SessionAnalysis] = {}
    for analysis in benchmark:
        key = (analysis.brief_id, analysis.arm, analysis.seed)
        current = deduped.get(key)
        if current is None or (
            analysis.info.created_utc,
            analysis.info.session_id,
        ) > (current.info.created_utc, current.info.session_id):
            deduped[key] = analysis
    benchmark = sorted(
        deduped.values(),
        key=lambda item: (item.brief_id, item.arm, item.seed, item.info.session_id),
    )

    validation = _load_validation_rows(results_dir)
    engine = _load_engine_rows(results_dir)
    llm_micro = _load_llm_micro(results_dir)
    robustness = _load_robustness_rows(results_dir)
    verification = _load_verification_rows(results_dir)
    cost_calibration_path = results_dir / "cost_calibration.json"
    cost_calibration = (
        _read_json(cost_calibration_path) if cost_calibration_path.is_file() else None
    )
    hydraulic_path = results_dir / "hydraulic_checks.json"
    hydraulic_checks = _read_json(hydraulic_path) if hydraulic_path.is_file() else []

    ai_rows = [
        {
            "brief_id": analysis.brief_id,
            "arm": analysis.arm,
            "seed": analysis.seed,
            "simulations": analysis.sims,
            "best_at": {
                "32": analysis.best_at.get("32"),
                "64": analysis.best_at.get("64"),
                "128": analysis.best_at.get("128"),
            },
            "verified_best": analysis.verified_best,
            "valid_rate": analysis.valid_rate,
            "repair_rate": analysis.repair_rate,
            "usd": analysis.usd,
            "session_id": analysis.info.session_id,
        }
        for analysis in benchmark
    ]

    b1 = [analysis for analysis in benchmark if analysis.brief_id == "B1"]
    best128_values = [
        analysis.best_at["128"]
        for analysis in b1
        if analysis.best_at.get("128") is not None
    ]
    best = max(best128_values, default=None)
    target_score = best - 0.1 * abs(best) if best is not None else None
    speed_analyses: dict[tuple[str, int], SessionAnalysis] = {}
    speed_rows: list[dict] = []
    for analysis in b1:
        if analysis.arm not in SPEED_ARMS:
            continue
        time_to_target = None
        if target_score is not None:
            for t_rel, record in analysis.screen_runs:
                metrics = record.metrics
                if (
                    metrics is not None
                    and metrics.feasible
                    and metrics.score >= target_score
                ):
                    time_to_target = t_rel
                    break
        analysis.time_to_target_s = time_to_target
        speed_analyses[(analysis.arm, analysis.seed)] = analysis
        speed_rows.append(
            {
                "brief_id": "B1",
                "arm": analysis.arm,
                "seed": analysis.seed,
                "model": analysis.model,
                "hardware": analysis.info.hardware,
                "time_to_target_s": time_to_target,
                "target_score": target_score,
                "llm_s_per_round": analysis.llm_s_per_round,
                "tok_s": analysis.tok_s,
                "ttft_s": analysis.ttft_s,
            }
        )
    speed_rows.sort(key=lambda row: (SPEED_ARMS.index(row["arm"]), row["seed"]))

    if config is not None:
        brief_ids = list(config.briefs)
    else:
        brief_ids = sorted({row["brief_id"] for row in ai_rows})
    c3 = _c3_analysis(ai_rows, brief_ids)
    c4 = _c4_analysis(speed_rows, speed_analyses, target_score)

    c1_holds, c1_numbers = _validation_claim(validation)
    c2_holds, c2_numbers = _engine_claim(engine)
    c5_holds, c5_numbers = _verification_claim(verification, replays_dir)
    c6_holds, c6_numbers = _robustness_claim(robustness)
    claim_values = {
        "C1": (c1_holds, c1_numbers),
        "C2": (c2_holds, c2_numbers),
        "C3": (c3["holds"], c3["numbers"]),
        "C4": (c4["holds"], c4["numbers"]),
        "C5": (c5_holds, c5_numbers),
        "C6": (c6_holds, c6_numbers),
        "C7": (c7["holds"], c7["numbers"]),
    }
    claims = [
        {
            "id": claim_id,
            "text": text,
            "holds": claim_values[claim_id][0],
            "numbers": claim_values[claim_id][1],
        }
        for claim_id, text in CLAIMS
    ]

    if git_sha is None:
        git_sha = _git_sha()
    if generated_utc is None:
        generated_utc = datetime.now(UTC).isoformat().replace("+00:00", "Z")
    summary = EvidenceSummary(
        generated_utc=generated_utc,
        git_sha=git_sha,
        validation=validation,
        engine=engine,
        ai_contribution=ai_rows,
        speed=speed_rows,
        llm_micro=llm_micro,
        robustness=robustness,
        verification=verification,
        cost_calibration=cost_calibration,
        hydraulic_checks=hydraulic_checks,
        user_value=user_value_rows,
        claims=claims,
    )
    return ReportData(
        summary=summary,
        analyses=benchmark,
        c3=c3,
        c4=c4,
        c7=c7,
        user_value_rows=user_value_rows,
        speed_analyses=speed_analyses,
        original_b2=history.read_text(encoding="utf-8").strip()
        if history.is_file()
        else "",
    )


def _git_sha() -> str:
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "HEAD"],
            cwd=REPO_ROOT,
            stderr=subprocess.DEVNULL,
            text=True,
        ).strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def _md_table(headers: Sequence[str], rows: Sequence[Sequence[object]]) -> str:
    def cell(value: object) -> str:
        return str(value).replace("|", "\\|").replace("\n", " ")

    lines = [
        "| " + " | ".join(cell(item) for item in headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in rows:
        lines.append("| " + " | ".join(cell(item) for item in row) + " |")
    return "\n".join(lines)


def _claim_display(claim: Mapping[str, Any], robustness_present: bool) -> str:
    if claim["id"] == "C7" and claim["numbers"] == "not measured":
        return "not measured"
    if claim["id"] == "C6" and claim["holds"] is None:
        return "n/a (no threshold)" if robustness_present else "pending"
    return _fmt_bool(claim["holds"])


def _render_c3(report: ReportData) -> list[str]:
    summary = report.summary
    lines = ["## AI contribution (C3)", ""]
    if not summary.ai_contribution:
        lines.append("pending")
        lines.append("")
    else:
        rows = [
            [
                row["brief_id"],
                row["arm"],
                row["seed"],
                row["simulations"],
                _fmt(row["best_at"].get("32")),
                _fmt(row["best_at"].get("64")),
                _fmt(row["best_at"].get("128")),
                _fmt(row["verified_best"]),
                _fmt_rate(row["valid_rate"]),
                _fmt_rate(row["repair_rate"]),
                _fmt_usd(row["usd"]),
                row["session_id"],
            ]
            for row in summary.ai_contribution
        ]
        lines.append(
            _md_table(
                [
                    "Brief",
                    "Arm",
                    "Seed",
                    "Simulations",
                    "best@32",
                    "best@64",
                    "best@128",
                    "verified_best",
                    "valid_rate",
                    "repair_rate",
                    "USD",
                    "session",
                ],
                rows,
            )
        )
        lines.append("")
    lines.append(
        "C3 rule: ultrafast beats an arm on a brief when its median `best@128` "
        "over 3 seeds is greater, it wins at least 2 of the 3 same-seed pairs, "
        "and its median `verified_best` (full window) is also greater. A "
        "screening win that does not hold on the full window is reported as "
        '"screening only" and does not count.'
    )
    lines.append("")
    comparison_rows = []
    for item in [*report.c3["comparisons"], *report.c3["feedback"]]:
        comparison_rows.append(
            [
                item.brief_id,
                item.opponent,
                _fmt(item.uf_best128),
                _fmt(item.opp_best128),
                f"{item.wins}/{item.pairs}",
                _fmt(item.uf_verified),
                _fmt(item.opp_verified),
                item.verdict,
            ]
        )
    lines.append(
        _md_table(
            [
                "Brief",
                "Opponent",
                "ultrafast best@128 median",
                "opponent best@128 median",
                "wins",
                "ultrafast verified_best median",
                "opponent verified_best median",
                "verdict",
            ],
            comparison_rows,
        )
    )
    lines.append("")
    lines.append(f"C3: **{_fmt_bool(report.c3['holds'])}**")
    lines.append("")
    lines.append("Effect of feedback (`oneshot` against `ultrafast`):")
    for item in report.c3["feedback"]:
        lines.append(
            f"- {item.brief_id}: ultrafast {item.verdict} oneshot "
            f"(best@128 {_fmt(item.uf_best128)} vs {_fmt(item.opp_best128)}; "
            f"verified_best {_fmt(item.uf_verified)} vs {_fmt(item.opp_verified)}; "
            f"wins {item.wins}/{item.pairs})"
        )
    lines.append("")
    lines.append(
        "No p-values are reported: 3 seeds is small. If C3 fails, the "
        "sample-efficiency view below (`best@32`, `best@64`, repair rate) is "
        'the fallback evidence and the pitch changes to "explainable, fast to '
        'a good answer".'
    )
    lines.append("")
    sample_rows = []
    for brief_id in list(
        dict.fromkeys(row["brief_id"] for row in summary.ai_contribution)
    ):
        for arm in sorted({row["arm"] for row in summary.ai_contribution}):
            rows = [
                row
                for row in summary.ai_contribution
                if row["brief_id"] == brief_id and row["arm"] == arm
            ]
            if not rows:
                continue
            sample_rows.append(
                [
                    brief_id,
                    arm,
                    _fmt(
                        _display_score(
                            _score_median([row["best_at"].get("32") for row in rows])
                        )
                    ),
                    _fmt(
                        _display_score(
                            _score_median([row["best_at"].get("64") for row in rows])
                        )
                    ),
                    _fmt(
                        _display_score(
                            _score_median([row["best_at"].get("128") for row in rows])
                        )
                    ),
                    _fmt_rate(_optional_median([row["valid_rate"] for row in rows])),
                    _fmt_rate(_optional_median([row["repair_rate"] for row in rows])),
                ]
            )
    if report.c3["holds"] is False:
        lines.append(
            "C3 failed: report the sample-efficiency view (`best@32`, `best@64`, "
            "diagnostic repair rate and the explanations) and change the pitch."
        )
        lines.append("")
    if sample_rows:
        lines.append("Sample-efficiency view:")
        lines.append("")
        lines.append(
            _md_table(
                [
                    "Brief",
                    "Arm",
                    "median best@32",
                    "median best@64",
                    "median best@128",
                    "median valid_rate",
                    "median repair_rate",
                ],
                sample_rows,
            )
        )
        lines.append("")
    return lines


def _hardware_label(hardware: Mapping | None) -> str:
    if hardware is None:
        return "not recorded"
    cpu = hardware["cpu"] or "CPU unknown"
    cores = hardware["cores"]
    count = f"{cores} logical CPUs" if cores is not None else "CPU count unknown"
    return f"{cpu}, {count}, {hardware['os']}"


def _render_speed(report: ReportData) -> list[str]:
    summary = report.summary
    lines = ["## Speed (C4)", ""]
    if not summary.speed:
        lines.append("pending")
        lines.append("")
    else:
        rows = [
            [
                row["brief_id"],
                row["arm"],
                row["seed"],
                row["model"],
                _hardware_label(row["hardware"]),
                _fmt(row["time_to_target_s"], 2)
                if row["time_to_target_s"] is not None
                else ("pending" if row["target_score"] is None else "not reached"),
                _fmt(row["target_score"]),
                _fmt(row["llm_s_per_round"], 2),
                _fmt(row["tok_s"], 1),
                _fmt(row["ttft_s"], 3),
            ]
            for row in summary.speed
        ]
        lines.append(
            _md_table(
                [
                    "Brief",
                    "Arm",
                    "Seed",
                    "Model",
                    "Hardware",
                    "time_to_target_s",
                    "target_score",
                    "llm_s_per_round",
                    "tok_s",
                    "ttft_s",
                ],
                rows,
            )
        )
        lines.append("")
        speed_rows = []
        for arm in SPEED_ARMS:
            detail = report.c4["arms"][arm]
            speed_rows.append(
                [
                    arm,
                    "; ".join(
                        dict.fromkeys(
                            _hardware_label(row["hardware"]) for row in detail["rows"]
                        )
                    )
                    or "pending",
                    _fmt(detail["median_time"], 2)
                    if not detail["censored"]
                    else "not reached (censored)",
                    _fmt(detail["median_session_length"], 2),
                    detail["speedup_display"],
                ]
            )
        lines.append(
            _md_table(
                [
                    "Arm",
                    "Hardware",
                    "median time_to_target_s",
                    "median session length (s)",
                    "speedup vs ultrafast",
                ],
                speed_rows,
            )
        )
        lines.append("")
    lines.append(
        "Target: `best - 0.1 * abs(best)` using the highest feasible B1 `best@128`. "
        "C4 rule: `speedup(X) = median time_to_target(X) / median "
        "time_to_target(ultrafast)`; a censored median is +inf and is reported "
        "as a lower bound using the session length. C4 holds when "
        "speedup(standard) >= 2 and speedup(frontier) >= 3."
    )
    lines.append("")
    lines.append(f"C4: **{_fmt_bool(report.c4['holds'])}**")
    lines.append("")
    lines.append("LLM microbenchmark:")
    lines.append("")
    if summary.llm_micro:
        lines.append(
            _md_table(
                [
                    "Model",
                    "n",
                    "TTFT median (s)",
                    "tok/s median",
                    "latency median (s)",
                ],
                [
                    [
                        row["model"],
                        row["n"],
                        _fmt(row["ttft_s_median"], 3),
                        _fmt(row["tok_s_median"], 1),
                        _fmt(row["latency_s_median"], 3),
                    ]
                    for row in summary.llm_micro
                ],
            )
        )
    else:
        lines.append("pending")
    lines.append("")
    return lines


def render_report(report: ReportData) -> str:
    summary = report.summary
    lines: list[str] = [
        "# Breakline benchmark report",
        "",
        f"- generated_utc: {summary.generated_utc}",
        f"- git_sha: {summary.git_sha}",
        "",
        "## Claims",
        "",
        _md_table(
            ["Claim", "Holds", "Numbers"],
            [
                [
                    claim["id"],
                    _claim_display(claim, bool(summary.robustness)),
                    claim["numbers"],
                ]
                for claim in summary.claims
            ],
        ),
        "",
        "## Validation",
        "",
    ]
    if summary.validation:
        lines.append(
            _md_table(
                [
                    "Site",
                    "Event",
                    "Window",
                    "CSI",
                    "Hit rate",
                    "FAR",
                    "Bias",
                    "Gauge peak error (m)",
                    "Mass error (%)",
                    "Plane CSI",
                    "Image",
                ],
                [
                    [
                        row["site_id"],
                        row["event_id"],
                        row["window"],
                        _fmt(row["csi"]),
                        _fmt(row["hit_rate"]),
                        _fmt(row["far"]),
                        _fmt(row["bias"]),
                        _fmt(row["gauge_peak_error_m"]),
                        _fmt(row["mass_error_pct"], 4),
                        _fmt(row["plane_csi"]),
                        row["image"],
                    ]
                    for row in summary.validation
                ],
            )
        )
    else:
        lines.append("pending")
    lines += ["", "## Engine speed", ""]
    if summary.engine:
        lines.append(
            _md_table(
                [
                    "Site",
                    "Host",
                    "CPU",
                    "Cores",
                    "n",
                    "Window",
                    "Median (s)",
                    "p95 (s)",
                ],
                [
                    [
                        row["site_id"],
                        row["host"],
                        row["cpu"],
                        row["cores"],
                        row["n"],
                        row["window"],
                        _fmt(row["median_s"], 3),
                        _fmt(row["p95_s"], 3),
                    ]
                    for row in summary.engine
                ],
            )
        )
    else:
        lines.append("pending")
    lines.append("")
    lines += _render_c3(report)
    if report.original_b2:
        lines += ["", report.original_b2, ""]
    lines += _render_speed(report)

    lines += ["## Robustness", ""]
    if summary.robustness:
        lines.append(
            _md_table(
                ["Session", "Top stays first", "Median Kendall tau", "Schemes"],
                [
                    [
                        row["session_id"],
                        _fmt_pct(row["top_stays_first_share"]),
                        _fmt(row["kendall_tau_median"], 3),
                        ", ".join(
                            f"{item['run_id']}: {item['protected_min']}-"
                            f"{item['protected_max']} (median {item['protected_median']})"
                            for item in row["schemes"]
                        ),
                    ]
                    for row in summary.robustness
                ],
            )
        )
    else:
        lines.append("pending")
    lines += ["", "## Verification", ""]
    if summary.verification:
        lines.append(
            _md_table(
                ["Session", "Runs", "Mismatches", "OK"],
                [
                    [
                        row["session_id"],
                        row["runs"],
                        row["mismatches"],
                        _fmt_bool(row["ok"]),
                    ]
                    for row in summary.verification
                ],
            )
        )
    else:
        lines.append("pending")
    lines += ["", "## Cost", ""]
    if summary.cost_calibration is None:
        lines.append("Cost calibration: pending")
    else:
        calibration = summary.cost_calibration
        computed = calibration.get("computed_gbp")
        reference = calibration.get("reference_gbp")
        computed_text = (
            f"£{computed:,.0f}" if isinstance(computed, (int, float)) else "n/a"
        )
        reference_text = (
            f"£{reference:,.0f}" if isinstance(reference, (int, float)) else "n/a"
        )
        lines.append(
            f"Cost calibration: computed {computed_text} vs reference "
            f"{reference_text} (factor {calibration.get('factor')}, within "
            f"{calibration.get('within')})"
        )
    lines.append("")
    if summary.ai_contribution:
        arms = sorted({row["arm"] for row in summary.ai_contribution})
        cost_rows = []
        for arm in arms:
            rows = [row for row in summary.ai_contribution if row["arm"] == arm]
            values = [float(row["usd"]) for row in rows]
            cost_rows.append(
                [
                    arm,
                    len(rows),
                    _fmt_usd(sum(values)),
                    _fmt_usd(_optional_median(values)),
                ]
            )
        lines.append(
            _md_table(["Arm", "Sessions", "Total USD", "Median USD"], cost_rows)
        )
    else:
        lines.append("LLM cost by arm: pending")
    lines += ["", "## Hydraulic checks", ""]
    if summary.hydraulic_checks:
        lines.append(
            _md_table(
                ["Check", "Event", "Value", "Reference", "Note"],
                [
                    [
                        row.get("check"),
                        row.get("event_id"),
                        row.get("value"),
                        row.get("reference"),
                        row.get("note"),
                    ]
                    for row in summary.hydraulic_checks
                ],
            )
        )
    else:
        lines.append("pending")
    lines += ["", "## User value (C7)", ""]
    if report.c7["numbers"] == "not measured":
        lines.append(
            f"{report.c7['reason']} The trial had 0 participants. No time or quality comparison was made."
        )
    elif not summary.user_value:
        lines.append("pending")
    else:
        lines.append(
            "Team-run trial: "
            f"{report.c7['team_count']} team members, not practising flood "
            "engineers; same simulator in both arms. The manual arm ran first, "
            "which slightly favours Breakline; professional rows are separate "
            "and never pooled."
        )
        lines.append("")
        lines.append(
            _md_table(
                [
                    "Participant",
                    "Role",
                    "Brief",
                    "Arm",
                    "Session",
                    "Active min",
                    "Elapsed min",
                    "Configs evaluated",
                    "First feasible min",
                    "Best screen",
                    "verified_best",
                    "Interventions",
                    "Match manual min",
                ],
                [
                    [
                        row["participant"],
                        row["role"],
                        row["brief_id"],
                        row["arm"],
                        row["session_id"],
                        _fmt(row["active_min"], 2),
                        _fmt(row["elapsed_min"], 2),
                        row["configs_evaluated"],
                        _fmt_min(row["first_feasible_min"]),
                        _fmt(row["best_screen"]),
                        _fmt(row["verified_best"]),
                        row["interventions"],
                        _fmt_min(row["match_manual_min"]),
                    ]
                    for row in summary.user_value
                ],
            )
        )
        lines.append("")
        for participant in sorted(report.c7["participants"]):
            item = report.c7["participants"][participant]
            line = f"- {participant}: {'holds' if item['holds'] else 'does not hold'}"
            if item["manual_wins_quality"]:
                line += " (manual arm wins on quality)"
            lines.append(line)
    lines.append("")
    c7_claim = next(claim for claim in summary.claims if claim["id"] == "C7")
    lines.append(f"C7: **{_claim_display(c7_claim, bool(summary.robustness))}**")
    lines += [
        "",
        "## Reproducibility",
        "",
        "Generated by `uv run breakline bench report` from committed files. "
        "Running it twice on the same committed files gives identical output "
        "except `generated_utc` and `git_sha`. LLM outputs cannot be "
        "regenerated exactly; `verify` covers the simulation and scoring of "
        "every logged scheme, not the proposals.",
        "",
    ]
    return "\n".join(lines)


def write_report(
    results_dir: Path = RESULTS_DIR,
    user_value_dir: Path = USER_VALUE_DIR,
    evidence_dir: Path | None = EVIDENCE_DIR,
    *,
    config_path: Path | None = None,
    replays_dir: Path | None = None,
    git_sha: str | None = None,
    generated_utc: str | None = None,
) -> ReportData:
    """Write summary.json, REPORT.md and the evidence-page copy."""
    results_dir = Path(results_dir)
    report = build_report(
        results_dir,
        user_value_dir,
        config_path=config_path,
        replays_dir=replays_dir,
        git_sha=git_sha,
        generated_utc=generated_utc,
    )
    summary_text = (
        json.dumps(report.summary.model_dump(), indent=2, allow_nan=False) + "\n"
    )
    results_dir.mkdir(parents=True, exist_ok=True)
    (results_dir / "summary.json").write_text(summary_text, encoding="utf-8")
    (results_dir / "REPORT.md").write_text(render_report(report), encoding="utf-8")
    if evidence_dir is not None:
        evidence_dir = Path(evidence_dir)
        evidence_dir.mkdir(parents=True, exist_ok=True)
        (evidence_dir / "summary.json").write_text(summary_text, encoding="utf-8")
    return report
