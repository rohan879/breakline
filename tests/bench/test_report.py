"""Tests for benchmark evidence reporting (EVALUATION §4-8)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import TypeAdapter

from breakline.bench import harness
from breakline.bench.report import (
    _c3_analysis,
    build_report,
    render_report,
    write_report,
)
from breakline.contracts import (
    ArmConfig,
    Brief,
    Diagnostic,
    EvidenceSummary,
    LlmCall,
    ProposalsReceived,
    RoundCompleted,
    RoundStarted,
    RunCompleted,
    RunMetrics,
    RunRecord,
    Scheme,
    SchemeOrigin,
    SessionCompleted,
    SessionEvent,
    SessionInfo,
    SessionStarted,
    SessionTotals,
    VerificationStarted,
)

ROOT = Path(__file__).resolve().parents[2]
EVENT = TypeAdapter(SessionEvent)
TINY_BRIEF = Brief(
    site_id="tiny",
    event_id="synth",
    budget_gbp=2_000_000,
    priority_areas=["east"],
)


def _metrics(score: float, *, feasible: bool = True, protected: int = 0) -> RunMetrics:
    return RunMetrics(
        properties_affected=0,
        properties_flooded=0,
        properties_protected=protected,
        priority_protected=0,
        properties_newly_flooded=0,
        newly_wet_area_m2=0.0,
        deeper_area_m2=0.0,
        downstream_stage_change_m=0.0,
        cost_gbp=1000.0,
        damage_gbp=0.0,
        damage_avoided_gbp=0.0,
        benefit_cost_ratio=None,
        within_budget=True,
        feasible=feasible,
        score=score,
        mass_error_pct=0.0,
    )


def _scheme(scheme_id: str, kind: str = "random") -> Scheme:
    return Scheme(
        scheme_id=scheme_id,
        label=scheme_id,
        origin=SchemeOrigin(kind=kind),
    )


def _record(
    run_id: str,
    *,
    window: str,
    score: float | None,
    feasible: bool = True,
    scheme_id: str | None = None,
    simulated: bool = True,
    diagnostics: list[Diagnostic] | None = None,
) -> RunRecord:
    return RunRecord(
        run_id=run_id,
        scheme=_scheme(scheme_id or run_id),
        event_id="synth",
        window=window,
        simulated=simulated,
        metrics=None if score is None else _metrics(score, feasible=feasible),
        diagnostics=diagnostics or [],
    )


def _info(
    session_id: str,
    *,
    brief: Brief = TINY_BRIEF,
    arm_id: str,
    seed: int = 0,
    provider: str = "none",
    proposer_model: str | None = None,
    title: str | None = None,
    rounds: int = 1,
) -> SessionInfo:
    arm = ArmConfig(
        arm_id=arm_id,
        provider=provider,
        proposer_model=proposer_model,
        feedback=False,
        escalation=False,
        max_session_usd=0.0,
        rounds=rounds,
        strategists=1,
        schemes_per_call=16,
        verify_top=4,
        seed=seed,
    )
    return SessionInfo(
        session_id=session_id,
        created_utc="2026-12-20T00:00:00Z",
        site_id=brief.site_id,
        brief=brief,
        arm=arm,
        status="completed",
        title=title if title is not None else f"bench:test:B1:{arm_id}:{seed}",
    )


def _write_session(
    results_dir: Path,
    info: SessionInfo,
    timeline: list[tuple[float, object]],
    *,
    cost_usd: dict[str, float] | None = None,
) -> Path:
    directory = results_dir / "sessions" / info.session_id
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "session.json").write_text(
        info.model_dump_json(indent=2) + "\n", encoding="utf-8"
    )
    lines = []
    round_count = sum(event.type == "round.completed" for _, event in timeline)
    run_count = sum(event.type == "run.completed" for _, event in timeline)
    for seq, (t, event) in enumerate(timeline):
        if event.type == "session.completed":
            event = event.model_copy(
                update={
                    "totals": event.totals.model_copy(
                        update={"rounds": round_count, "runs": run_count}
                    )
                }
            )
        stamped = event.model_copy(update={"seq": seq, "t": t})
        lines.append(EVENT.dump_json(stamped).decode())
    (directory / "events.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return directory


def _started(info: SessionInfo) -> SessionStarted:
    return SessionStarted(seq=0, t=0.0, session=info)


def _run(round_number: int | None, record: RunRecord) -> RunCompleted:
    return RunCompleted(seq=0, t=0.0, round=round_number, record=record)


def _proposals(
    round_number: int,
    strategist: str,
    schemes: list[Scheme],
    *,
    call: LlmCall | None = None,
) -> ProposalsReceived:
    return ProposalsReceived(
        seq=0,
        t=0.0,
        round=round_number,
        strategist=strategist,
        call=call,
        schemes=schemes,
        parse_errors=[],
    )


def _round_done(round_number: int, llm_s: float = 1.0) -> RoundCompleted:
    return RoundCompleted(
        seq=0,
        t=0.0,
        round=round_number,
        best_run_id=None,
        best_score=None,
        round_llm_s=llm_s,
        round_sim_s=0.0,
    )


def _verification(run_ids: list[str]) -> VerificationStarted:
    return VerificationStarted(seq=0, t=0.0, run_ids=run_ids)


def _completed(cost_usd: dict[str, float] | None = None) -> SessionCompleted:
    return SessionCompleted(
        seq=0,
        t=0.0,
        shortlist=[],
        totals=SessionTotals(
            runs=0,
            rounds=1,
            llm_calls=0,
            llm_s=0.0,
            sim_s=0.0,
            tokens_in=0,
            tokens_out=0,
            cost_usd=cost_usd or {},
        ),
    )


def _basic_timeline(
    info: SessionInfo,
    screen: list[tuple[float, str, float, bool]],
    verified: list[tuple[float, str, float]],
    *,
    round_llm_s: float = 1.0,
    call: LlmCall | None = None,
    cost_usd: dict[str, float] | None = None,
    end_t: float | None = None,
    verification_started_t: float | None = None,
) -> list[tuple[float, object]]:
    timeline: list[tuple[float, object]] = [
        (0.0, _started(info)),
        (0.01, _run(None, _record("b-nothing", window="screen", score=0.0))),
    ]
    schemes = [
        _scheme(run_id, "ai" if info.arm.provider != "none" else "random")
        for _, run_id, _, _ in screen
    ]
    for index, (t, run_id, score, feasible) in enumerate(screen):
        round_number = index // 16 + 1
        if index % 16 == 0:
            round_schemes = schemes[index : index + 16]
            timeline.append(
                (max(0.02, t - 0.02), RoundStarted(seq=0, t=0.0, round=round_number))
            )
            timeline.append(
                (
                    max(0.02, t - 0.02),
                    _proposals(round_number, info.arm.arm_id, round_schemes, call=call),
                )
            )
        scheme_id = schemes[index].scheme_id
        timeline.append(
            (
                t,
                _run(
                    round_number,
                    _record(
                        run_id,
                        window="screen",
                        score=score,
                        feasible=feasible,
                        scheme_id=scheme_id,
                    ),
                ),
            )
        )
        if index % 16 == 15 or index == len(screen) - 1:
            timeline.append((t + 0.001, _round_done(round_number, round_llm_s)))
    last_t = timeline[-1][0]
    verify_t = (
        verification_started_t if verification_started_t is not None else last_t + 1.0
    )
    full_ids = [
        run_id if run_id.startswith("v-") else f"v-{run_id}"
        for _, run_id, _ in verified
    ]
    timeline.append((verify_t, _verification(["v-b-nothing", *full_ids])))
    timeline.append(
        (verify_t + 0.001, _run(None, _record("v-b-nothing", window="full", score=0.0)))
    )
    for index, (t, run_id, score) in enumerate(verified):
        full_id = full_ids[index]
        timeline.append(
            (
                max(verify_t + 0.002, t),
                _run(
                    None,
                    _record(
                        full_id,
                        window="full",
                        score=score,
                        scheme_id=full_id.removeprefix("v-"),
                    ),
                ),
            )
        )
    finish_t = end_t if end_t is not None else max(verify_t + 2.0, last_t + 2.0)
    timeline.append((finish_t, _completed(cost_usd)))
    return timeline


def _write_validation(results_dir: Path) -> None:
    doc = {
        "site_id": "bewdley",
        "primary_event": "nov2000",
        "windows": {
            "screen": {
                "events": [
                    {
                        "event_id": "nov2000",
                        "csi": 0.82,
                        "hit_rate": 0.98,
                        "false_alarm_ratio": 0.16,
                        "bias": 1.17,
                        "gauge_peak_error_m": 0.45,
                        "mass_error_pct": 0.02,
                        "plane_csi": 0.85,
                        "overlay_png": "evidence/validation_bewdley_nov2000.png",
                    }
                ]
            },
            "full": {
                "events": [
                    {
                        "event_id": "nov2000",
                        "csi": 0.82,
                        "hit_rate": 0.98,
                        "false_alarm_ratio": 0.16,
                        "bias": 1.17,
                        "gauge_peak_error_m": 0.45,
                        "mass_error_pct": 0.0002,
                        "plane_csi": 0.85,
                        "overlay_png": "evidence/validation_bewdley_nov2000.png",
                    }
                ]
            },
        },
    }
    (results_dir / "validation_bewdley.json").write_text(
        json.dumps(doc, indent=2) + "\n", encoding="utf-8"
    )


def _write_auxiliary_results(results_dir: Path) -> None:
    (results_dir / "engine_bewdley_host.json").write_text(
        json.dumps(
            {
                "site_id": "bewdley",
                "host": "host",
                "cpu_model": "Test CPU",
                "cores": 8,
                "n": 16,
                "window": "screen",
                "median_s": 3.34,
                "p95_s": 3.4,
            }
        ),
        encoding="utf-8",
    )
    (results_dir / "cost_calibration.json").write_text(
        json.dumps(
            {
                "computed_gbp": 20_100_000.0,
                "reference_gbp": 29_000_000.0,
                "factor": 6.0,
                "within": True,
            }
        ),
        encoding="utf-8",
    )
    (results_dir / "hydraulic_checks.json").write_text(
        json.dumps(
            [
                {
                    "check": "ea_before_2010",
                    "event_id": "nov2000",
                    "value": 81,
                    "reference": 174,
                    "note": "synthetic",
                }
            ]
        ),
        encoding="utf-8",
    )
    (results_dir / "llm_micro.json").write_text(
        json.dumps(
            [
                {
                    "model": "model-a",
                    "n": 10,
                    "ttft_s_median": 0.5,
                    "tok_s_median": 900.0,
                    "latency_s_median": 2.0,
                }
            ]
        ),
        encoding="utf-8",
    )
    (results_dir / "robust_session-1.json").write_text(
        json.dumps(
            {
                "session_id": "session-1",
                "top_stays_first_share": 0.75,
                "kendall_tau_median": 0.9,
                "schemes": [
                    {
                        "run_id": "x0000",
                        "protected_min": 1,
                        "protected_median": 2,
                        "protected_max": 3,
                        "extra": "ignored",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    (results_dir / "verify_session-1.json").write_text(
        json.dumps(
            {
                "session_id": "session-1",
                "runs": 5,
                "mismatches": 0,
                "ok": True,
                "details": [],
            }
        ),
        encoding="utf-8",
    )


def test_report_reads_all_sections_and_marks_missing_user_value_pending(
    tmp_path: Path,
) -> None:
    results = tmp_path / "results"
    results.mkdir()
    _write_validation(results)
    _write_auxiliary_results(results)
    evidence = tmp_path / "evidence"

    report = write_report(
        results,
        tmp_path / "user_value",
        evidence,
        git_sha="abc123",
        generated_utc="2026-12-20T00:00:00Z",
    )
    summary = EvidenceSummary.model_validate_json(
        (results / "summary.json").read_bytes()
    )
    assert summary.generated_utc == "2026-12-20T00:00:00Z"
    assert summary.git_sha == "abc123"
    assert summary.validation[0]["far"] == 0.16
    assert summary.validation[0]["image"] == "evidence/validation_bewdley_nov2000.png"
    assert summary.engine[0]["cpu"] == "Test CPU"
    assert summary.llm_micro == [
        {
            "model": "model-a",
            "n": 10,
            "ttft_s_median": 0.5,
            "tok_s_median": 900.0,
            "latency_s_median": 2.0,
        }
    ]
    assert summary.robustness[0]["schemes"] == [
        {
            "run_id": "x0000",
            "protected_min": 1,
            "protected_median": 2,
            "protected_max": 3,
        }
    ]
    assert summary.verification == [
        {"session_id": "session-1", "runs": 5, "mismatches": 0, "ok": True}
    ]
    assert summary.cost_calibration == {
        "computed_gbp": 20_100_000.0,
        "reference_gbp": 29_000_000.0,
        "factor": 6.0,
        "within": True,
    }
    assert summary.hydraulic_checks[0]["check"] == "ea_before_2010"
    assert summary.user_value == []
    claims = {claim["id"]: claim for claim in summary.claims}
    assert claims["C1"]["holds"] is True
    assert claims["C2"]["holds"] is False
    assert claims["C3"]["holds"] is None
    assert claims["C4"]["holds"] is None
    assert claims["C5"]["holds"] is True
    assert claims["C6"]["holds"] is None
    assert claims["C6"]["numbers"] != "pending"
    assert claims["C7"]["holds"] is None
    assert claims["C7"]["numbers"] == "pending"
    assert (evidence / "summary.json").read_bytes() == (
        results / "summary.json"
    ).read_bytes()
    markdown = (results / "REPORT.md").read_text(encoding="utf-8")
    assert "best@128" in markdown and "verified_best" in markdown
    assert "User value (C7)\n\npending" in markdown
    assert "C3: **pending**" in markdown
    assert report.summary == summary


def test_best_at_tracks_simulation_count_and_skips_non_scheme_runs(
    tmp_path: Path,
) -> None:
    results = tmp_path / "results"
    info = _info(
        "ai-1", arm_id="ultrafast", provider="fireworks", proposer_model="m", rounds=8
    )
    screen: list[tuple[float, str, float, bool]] = []
    scores = [0.1] * 32 + [0.2] * 32 + [0.3] * 64
    for index, score in enumerate(scores):
        screen.append((float(index + 1), f"r{index:03}", score, True))
    # An infeasible high score must not raise best@N.
    screen[40] = (41.0, "r040", 99.0, False)
    timeline = _basic_timeline(
        info,
        screen,
        [(127.0, "r127", 0.5)],
        call=None,
        cost_usd={"fireworks": 0.25},
    )
    _write_session(results, info, timeline, cost_usd={"fireworks": 0.25})

    report = build_report(results, tmp_path / "user_value", git_sha="x")
    row = report.summary.ai_contribution[0]
    assert row["best_at"] == {"32": 0.1, "64": 0.2, "128": 0.3}
    assert row["simulations"] == 128
    assert report.summary.speed[0]["hardware"] is None
    assert "not recorded" in render_report(report)
    assert row["verified_best"] == 0.5
    assert row["valid_rate"] == 1.0
    assert row["repair_rate"] is None
    assert row["usd"] == 0.25
    assert row["session_id"] == "ai-1"

    short_info = _info(
        "ai-short", arm_id="ultrafast", seed=1, provider="fireworks", proposer_model="m"
    )
    short_screen = [(float(i + 1), f"s{i:02}", 0.05 * i, True) for i in range(10)]
    _write_session(
        results,
        short_info,
        _basic_timeline(short_info, short_screen, [], cost_usd={}),
    )
    report = build_report(results, tmp_path / "user_value", git_sha="x")
    short_row = next(
        row for row in report.summary.ai_contribution if row["session_id"] == "ai-short"
    )
    expected = 0.05 * 9
    assert short_row["simulations"] == 10
    assert short_row["best_at"] == {"32": expected, "64": expected, "128": expected}


def test_valid_rate_and_repair_rate_use_critical_codes(tmp_path: Path) -> None:
    results = tmp_path / "results"
    info = _info(
        "ai-rates",
        arm_id="ultrafast",
        provider="fireworks",
        proposer_model="m",
        rounds=2,
    )
    code_a = Diagnostic(
        code="crosses_building",
        severity="critical",
        source="compiler",
        message="A",
    )
    code_b = Diagnostic(
        code="overtopped",
        severity="critical",
        source="impacts",
        message="B",
    )
    scheme0 = _scheme("r01-s0-0", "ai")
    scheme1 = _scheme("r01-s0-1", "ai")
    scheme2 = _scheme("r01-s0-2", "ai")
    scheme3 = _scheme("r02-s0-0", "ai")
    scheme4 = _scheme("r02-s0-1", "ai")
    scheme5 = _scheme("r02-s0-2", "ai")
    timeline = [
        (0.0, _started(info)),
        (0.01, _run(None, _record("b-nothing", window="screen", score=0.0))),
        (0.1, RoundStarted(seq=0, t=0.0, round=1)),
        (0.1, _proposals(1, "direct", [scheme0, scheme1, scheme2])),
        (
            0.2,
            _run(
                1,
                _record(
                    "r01-s0-0",
                    window="screen",
                    score=None,
                    simulated=False,
                    diagnostics=[code_a],
                ),
            ),
        ),
        (
            0.3,
            _run(
                1,
                _record(
                    "r01-s0-1",
                    window="screen",
                    score=0.2,
                    diagnostics=[code_b],
                ),
            ),
        ),
        (0.4, _run(1, _record("r01-s0-2", window="screen", score=0.3))),
        (0.5, _round_done(1)),
        (0.6, RoundStarted(seq=0, t=0.0, round=2)),
        (0.6, _proposals(2, "direct", [scheme3, scheme4, scheme5])),
        (
            0.7,
            _run(
                2,
                _record(
                    "r02-s0-0",
                    window="screen",
                    score=None,
                    simulated=False,
                    diagnostics=[code_a],
                ),
            ),
        ),
        (0.8, _run(2, _record("r02-s0-1", window="screen", score=0.4))),
        (0.9, _run(2, _record("r02-s0-2", window="screen", score=0.5))),
        (1.0, _round_done(2)),
        (1.1, _verification(["v-b-nothing", "v-r02-s0-2"])),
        (1.11, _run(None, _record("v-b-nothing", window="full", score=0.0))),
        (1.2, _run(None, _record("v-r02-s0-2", window="full", score=0.6))),
        (2.0, _completed({})),
    ]
    _write_session(results, info, timeline)

    report = build_report(results, tmp_path / "user_value", git_sha="x")
    row = report.summary.ai_contribution[0]
    assert row["valid_rate"] == pytest.approx(4 / 6)
    # Round 1 critical codes {crosses_building, overtopped}; round 2 has only
    # crosses_building, so 1 of 2 codes is absent in round 2.
    assert row["repair_rate"] == pytest.approx(0.5)

    baseline = _info("random-rates", arm_id="random", seed=1)
    _write_session(
        results,
        baseline,
        _basic_timeline(
            baseline,
            [(1.0, "x0000", 0.1, True), (2.0, "x0001", 0.2, True)],
            [],
        ),
    )
    report = build_report(results, tmp_path / "user_value", git_sha="x")
    baseline_row = next(
        row
        for row in report.summary.ai_contribution
        if row["session_id"] == "random-rates"
    )
    assert baseline_row["valid_rate"] == 1.0
    assert baseline_row["repair_rate"] is None


def _row(
    brief_id: str, arm: str, seed: int, best128: float | None, verified: float | None
) -> dict:
    return {
        "brief_id": brief_id,
        "arm": arm,
        "seed": seed,
        "best_at": {"32": best128, "64": best128, "128": best128},
        "verified_best": verified,
        "valid_rate": 1.0,
        "repair_rate": 0.5 if arm == "ultrafast" else None,
        "usd": 0.0,
        "session_id": f"{brief_id}-{arm}-{seed}",
    }


def test_c3_rule_includes_full_window_condition() -> None:
    rows = []
    for seed in (0, 1, 2):
        for brief_id, uf_best, uf_verified, random_best, nsga_best in [
            ("B1", 0.8, 0.85, 0.5, 0.6),
            ("B2", 0.7, 0.75, 0.4, 0.5),
            ("B3", 0.3, 0.35, 0.4, 0.2),
        ]:
            rows.append(_row(brief_id, "ultrafast", seed, uf_best, uf_verified))
            rows.append(_row(brief_id, "random", seed, random_best, random_best))
            rows.append(_row(brief_id, "nsga", seed, nsga_best, nsga_best))
            rows.append(_row(brief_id, "oneshot", seed, 0.5, 0.5))
    analysis = _c3_analysis(rows, ["B1", "B2", "B3"])
    assert analysis["holds"] is True
    assert analysis["wins_both"] == 2
    by_key = analysis["by_key"]
    assert by_key[("B1", "random")].verdict == "beats"
    assert by_key[("B3", "random")].verdict == "loses"
    assert by_key[("B3", "nsga")].verdict == "beats"
    assert "C3 holds" in analysis["numbers"]

    screening_rows = []
    for seed in (0, 1, 2):
        for brief_id in ("B1", "B2", "B3"):
            screening_rows.append(_row(brief_id, "ultrafast", seed, 0.9, 0.1))
            screening_rows.append(_row(brief_id, "random", seed, 0.5, 0.5))
            screening_rows.append(_row(brief_id, "nsga", seed, 0.5, 0.5))
    screening = _c3_analysis(screening_rows, ["B1", "B2", "B3"])
    assert screening["holds"] is False
    assert all(item.verdict == "screening only" for item in screening["comparisons"])
    assert "screening only" in screening["numbers"]

    partial = _c3_analysis(rows[:4], ["B1"])
    assert partial["holds"] is None


def _speed_session(
    results: Path,
    *,
    session_id: str,
    arm: str,
    seed: int,
    provider: str,
    model: str,
    first_target_t: float | None,
    session_end: float,
) -> None:
    info = _info(
        session_id,
        arm_id=arm,
        seed=seed,
        provider=provider,
        proposer_model=model,
        title=f"bench:test:B1:{arm}:{seed}",
    )
    screen: list[tuple[float, str, float, bool]] = []
    if first_target_t is not None:
        screen.append((first_target_t, f"{session_id}-a", 0.95, True))
        screen.append((first_target_t + 5.0, f"{session_id}-b", 1.0, True))
    else:
        screen.append((10.0, f"{session_id}-a", 0.5, True))
    call = LlmCall(
        provider=provider,
        model_requested=model,
        model_served=model,
        latency_s=2.0,
        ttft_s=0.5,
        tokens_in=100,
        tokens_out=300,
        cost_usd=0.01,
        ok=True,
    )
    _write_session(
        results,
        info,
        _basic_timeline(
            info,
            screen,
            [],
            round_llm_s=1.25,
            call=call,
            cost_usd={provider: 0.01},
            end_t=session_end,
        ),
    )


def test_speed_target_metrics_and_censoring(tmp_path: Path) -> None:
    results = tmp_path / "results"
    for seed in (0, 1, 2):
        _speed_session(
            results,
            session_id=f"uf-{seed}",
            arm="ultrafast",
            seed=seed,
            provider="fireworks",
            model="model-uf",
            first_target_t=10.0,
            session_end=60.0,
        )
        _speed_session(
            results,
            session_id=f"std-{seed}",
            arm="standard",
            seed=seed,
            provider="fireworks",
            model="model-std",
            first_target_t=25.0,
            session_end=60.0,
        )
        _speed_session(
            results,
            session_id=f"fr-{seed}",
            arm="frontier",
            seed=seed,
            provider="anthropic",
            model="claude-opus-5-5",
            first_target_t=35.0,
            session_end=60.0,
        )
    report = build_report(results, tmp_path / "user_value", git_sha="x")
    claims = {claim["id"]: claim for claim in report.summary.claims}
    assert claims["C4"]["holds"] is True
    assert "standard: 2.50x" in claims["C4"]["numbers"]
    assert "frontier: 3.50x" in claims["C4"]["numbers"]
    row = next(row for row in report.summary.speed if row["arm"] == "ultrafast")
    assert row["target_score"] == pytest.approx(0.9)
    assert row["time_to_target_s"] == pytest.approx(10.0)
    assert row["llm_s_per_round"] == pytest.approx(1.25)
    assert row["tok_s"] == pytest.approx(200.0)
    assert row["ttft_s"] == pytest.approx(0.5)
    assert row["model"] == "model-uf"

    censored_results = tmp_path / "censored"
    for seed in (0, 1, 2):
        _speed_session(
            censored_results,
            session_id=f"uf-{seed}",
            arm="ultrafast",
            seed=seed,
            provider="fireworks",
            model="model-uf",
            first_target_t=10.0,
            session_end=100.0,
        )
        _speed_session(
            censored_results,
            session_id=f"std-{seed}",
            arm="standard",
            seed=seed,
            provider="fireworks",
            model="model-std",
            first_target_t=None,
            session_end=100.0,
        )
        _speed_session(
            censored_results,
            session_id=f"fr-{seed}",
            arm="frontier",
            seed=seed,
            provider="anthropic",
            model="claude-opus-5-5",
            first_target_t=35.0,
            session_end=100.0,
        )
    censored = build_report(censored_results, tmp_path / "user_value", git_sha="x")
    censored_claims = {claim["id"]: claim for claim in censored.summary.claims}
    assert censored_claims["C4"]["holds"] is True
    assert "≥ 10.00x" in censored_claims["C4"]["numbers"]
    std_row = next(row for row in censored.summary.speed if row["arm"] == "standard")
    assert std_row["time_to_target_s"] is None


def _user_value_session(
    results: Path,
    *,
    session_id: str,
    arm: str,
    brief: Brief,
    screen: list[tuple[float, str, float]],
    verified: list[tuple[float, str, float]],
    verification_started_t: float,
    end_t: float,
) -> None:
    info = _info(
        session_id,
        brief=brief,
        arm_id=arm,
        seed=0,
        provider="fireworks" if arm == "ultrafast" else "none",
        proposer_model="model" if arm == "ultrafast" else None,
        title="Synthetic trial",
    )
    timeline = _basic_timeline(
        info,
        [(t, run_id, score, True) for t, run_id, score in screen],
        verified,
        verification_started_t=verification_started_t,
        end_t=end_t,
    )
    _write_session(results, info, timeline)


def _write_user_value_record(
    user_value_dir: Path,
    participant: str,
    *,
    manual_id: str,
    breakline_id: str,
    brief_entry_s: float = 5.0,
    intervention_s: float = 0.0,
    review_s: float = 30.0,
    elapsed_s: float = 120.0,
    interventions: int = 0,
    role: str = "team",
    brief_id: str = "SYNTH",
) -> None:
    user_value_dir.mkdir(parents=True, exist_ok=True)
    payload = {
        "participant": participant,
        "role": role,
        "brief_id": brief_id,
        "observer": "D",
        "manual": {"session_id": manual_id},
        "breakline": {
            "session_id": breakline_id,
            "brief_entry_s": brief_entry_s,
            "intervention_s": intervention_s,
            "review_s": review_s,
            "elapsed_s": elapsed_s,
            "interventions": interventions,
        },
        "notes": "",
    }
    (user_value_dir / f"{participant}.json").write_text(
        json.dumps(payload, indent=2) + "\n", encoding="utf-8"
    )


def test_user_value_rows_metrics_and_c7(tmp_path: Path) -> None:
    results = tmp_path / "results"
    user_value = tmp_path / "user_value"
    brief = Brief(site_id="tiny", event_id="synth", budget_gbp=2_000_000)
    for participant in ("P1", "P2"):
        manual_id = f"{participant}-manual"
        _user_value_session(
            results,
            session_id=manual_id,
            arm="manual",
            brief=brief,
            screen=[(30.0, "m0000", 0.2), (60.0, "m0001", 0.4)],
            verified=[(90.0, "v-m0001", 0.5)],
            verification_started_t=90.0,
            end_t=120.0,
        )
        breakline_id = f"{participant}-breakline"
        _user_value_session(
            results,
            session_id=breakline_id,
            arm="ultrafast",
            brief=brief,
            screen=[(20.0, "r01-s0-0", 0.35), (50.0, "r02-s0-0", 0.45)],
            verified=[(80.0, "v-r02-s0-0", 0.55)],
            verification_started_t=80.0,
            end_t=100.0,
        )
        _write_user_value_record(
            user_value,
            participant,
            manual_id=manual_id,
            breakline_id=breakline_id,
        )

    report = write_report(
        results,
        user_value,
        tmp_path / "evidence",
        git_sha="x",
        generated_utc="2026-12-20T00:00:00Z",
    )
    assert report.summary.ai_contribution == []
    rows = {(row["participant"], row["arm"]): row for row in report.summary.user_value}
    assert len(rows) == 4
    manual = rows[("P1", "manual")]
    assert manual["active_min"] == pytest.approx(1.5)
    assert manual["elapsed_min"] == pytest.approx(2.0)
    assert manual["configs_evaluated"] == 2
    assert manual["first_feasible_min"] == pytest.approx(0.5)
    assert manual["best_screen"] == pytest.approx(0.4)
    assert manual["verified_best"] == pytest.approx(0.5)
    assert manual["interventions"] == 2
    assert manual["match_manual_min"] is None
    breakline = rows[("P1", "breakline")]
    assert breakline["active_min"] == pytest.approx(35.0 / 60.0)
    assert breakline["elapsed_min"] == pytest.approx(2.0)
    assert breakline["configs_evaluated"] == 2
    assert breakline["first_feasible_min"] == pytest.approx(25.0 / 60.0)
    assert breakline["best_screen"] == pytest.approx(0.45)
    assert breakline["verified_best"] == pytest.approx(0.55)
    assert breakline["interventions"] == 0
    assert breakline["match_manual_min"] == pytest.approx(55.0 / 60.0)
    claims = {claim["id"]: claim for claim in report.summary.claims}
    assert claims["C7"]["holds"] is True
    assert "P1" in claims["C7"]["numbers"] and "P2" in claims["C7"]["numbers"]
    markdown = (results / "REPORT.md").read_text(encoding="utf-8")
    assert "Team-run trial: 2 team members, not practising flood engineers" in markdown
    assert "C7: **yes**" in markdown


def test_c7_reports_manual_quality_win(tmp_path: Path) -> None:
    results = tmp_path / "results"
    user_value = tmp_path / "user_value"
    brief = Brief(site_id="tiny", event_id="synth", budget_gbp=2_000_000)
    for participant in ("P1", "P2"):
        manual_id = f"{participant}-manual"
        _user_value_session(
            results,
            session_id=manual_id,
            arm="manual",
            brief=brief,
            screen=[(30.0, "m0000", 0.6)],
            verified=[(60.0, "v-m0000", 0.7)],
            verification_started_t=60.0,
            end_t=90.0,
        )
        breakline_id = f"{participant}-breakline"
        _user_value_session(
            results,
            session_id=breakline_id,
            arm="ultrafast",
            brief=brief,
            screen=[(20.0, "r01-s0-0", 0.5)],
            verified=[(40.0, "v-r01-s0-0", 0.55)],
            verification_started_t=40.0,
            end_t=60.0,
        )
        _write_user_value_record(
            user_value,
            participant,
            manual_id=manual_id,
            breakline_id=breakline_id,
        )
    report = build_report(results, user_value, git_sha="x")
    claims = {claim["id"]: claim for claim in report.summary.claims}
    assert claims["C7"]["holds"] is False
    assert "manual wins on quality" in claims["C7"]["numbers"]


def test_report_regeneration_is_deterministic(tmp_path: Path) -> None:
    results = tmp_path / "results"
    results.mkdir()
    _write_validation(results)
    _write_auxiliary_results(results)
    write_report(
        results,
        tmp_path / "user_value",
        tmp_path / "evidence",
        git_sha="sha",
        generated_utc="2026-12-20T00:00:00Z",
    )
    first_summary = (results / "summary.json").read_bytes()
    first_report = (results / "REPORT.md").read_bytes()
    write_report(
        results,
        tmp_path / "user_value",
        tmp_path / "evidence",
        git_sha="sha",
        generated_utc="2026-12-20T00:00:00Z",
    )
    assert (results / "summary.json").read_bytes() == first_summary
    assert (results / "REPORT.md").read_bytes() == first_report


def test_committed_results_build_a_summary(tmp_path: Path) -> None:
    report = build_report(
        ROOT / "bench" / "results",
        tmp_path / "user_value",
        replays_dir=None,
        git_sha="x",
        generated_utc="2026-12-20T00:00:00Z",
    )
    summary = report.summary
    assert summary.validation
    assert any(
        row["site_id"] == "bewdley"
        and row["event_id"] == "nov2000"
        and row["window"] == "full"
        for row in summary.validation
    )
    assert summary.engine
    assert summary.cost_calibration is not None
    assert summary.cost_calibration["factor"] == 6.0
    assert summary.hydraulic_checks
    assert summary.user_value == []
    claims = {claim["id"]: claim for claim in summary.claims}
    assert claims["C1"]["holds"] is True
    assert claims["C2"]["holds"] is False
    assert claims["C7"]["holds"] is None
    markdown = render_report(report)
    assert "## User value (C7)" in markdown
    assert "pending" in markdown


@pytest.mark.parametrize(
    "defect",
    ["trial", "rounds", "escalation", "empty", "truncated", "malformed", "missing-run"],
)
def test_resume_and_report_exclude_ineligible_sessions(tmp_path, monkeypatch, defect):
    config = tmp_path / "bench.yaml"
    config.write_text("""name: test
site: tiny
rounds: 1
escalation: false
seeds: [0]
briefs:
  B1: {event_id: synth, budget_gbp: 2000000, priority_areas: [east]}
arms: [ultrafast]
""")
    results = tmp_path / "results"
    info = _info(
        "bad",
        arm_id="ultrafast",
        provider="fireworks",
        proposer_model="m",
        title="bench:test:B1:ultrafast:0",
    )
    if defect == "trial":
        info.title = "Blind trial"
    elif defect == "rounds":
        info.arm.rounds = 2
    elif defect == "escalation":
        info.arm.escalation = True
    path = _write_session(results, info, _basic_timeline(info, [(5, "x", 9, True)], []))
    log = path / "events.jsonl"
    if defect == "empty":
        log.write_bytes(b"")
    elif defect == "truncated":
        log.write_bytes(b"\n".join(log.read_bytes().splitlines()[:-1]) + b"\n")
    elif defect == "malformed":
        with log.open("ab") as f:
            f.write(b"bad JSON\n")
    elif defect == "missing-run":
        rows = [json.loads(line) for line in log.read_bytes().splitlines()]
        rows = [r for r in rows if r.get("record", {}).get("run_id") != "x"]
        log.write_text(
            "".join(json.dumps(row | {"seq": i}) + "\n" for i, row in enumerate(rows))
        )
    monkeypatch.setenv("FIREWORKS_API_KEY", "test-key")

    def expected_run(*args):
        raise RuntimeError("cell needs a fresh run")

    monkeypatch.setattr(harness, "_run_cell", expected_run)
    with pytest.raises(RuntimeError, match="fresh run"):
        harness.run_config(config, results_dir=results, data_dir=tmp_path / "var")
    assert (
        build_report(
            results, tmp_path / "trial", config_path=config
        ).summary.ai_contribution
        == []
    )

    good = _info("good", arm_id="ultrafast", provider="fireworks", proposer_model="m")
    good.created_utc = "2026-12-19T00:00:00Z"  # Older, but the only eligible result.
    _write_session(results, good, _basic_timeline(good, [(5, "x", 1, True)], []))
    outcome = harness.run_config(config, results_dir=results, data_dir=tmp_path / "var")
    assert not outcome.ran
    assert [session_id for _, session_id in outcome.skipped] == ["good"]
    report = build_report(results, tmp_path / "trial", config_path=config)
    assert [row["session_id"] for row in report.summary.ai_contribution] == ["good"]


@pytest.mark.parametrize("missing_arm", ["ultrafast", "standard", "frontier"])
def test_c4_requires_all_three_matched_seeds(tmp_path, missing_arm):
    for arm, seconds in [("ultrafast", 10), ("standard", 30), ("frontier", 40)]:
        # A third row with the wrong seed does not substitute for seed 2.
        for seed in [0, 1, 3] if arm == missing_arm else [0, 1, 2]:
            _speed_session(
                tmp_path,
                session_id=f"{arm}-{seed}",
                arm=arm,
                seed=seed,
                provider="anthropic" if arm == "frontier" else "fireworks",
                model=arm,
                first_target_t=seconds,
                session_end=60,
            )
    report = build_report(tmp_path, tmp_path / "trial")
    assert report.c4["holds"] is None


@pytest.mark.parametrize(
    "defect, message",
    [
        ("same-pair", "reus"),
        ("across-participants", "reus"),
        ("manual-arm", "manual arm"),
        ("breakline-arm", "ultrafast"),
        ("brief", "brief"),
    ],
)
def test_c7_rejects_nonindependent_or_mismatched_sessions(tmp_path, defect, message):
    results = tmp_path / "results"
    trial = tmp_path / "trial"
    for sid, role in (
        ("manual", "manual"),
        ("ai", "ultrafast"),
        ("manual2", "manual"),
        ("ai2", "ultrafast"),
    ):
        arm = role
        if defect == "manual-arm" and sid == "manual":
            arm = "random"
        if defect == "breakline-arm" and sid == "ai":
            arm = "standard"
        brief = (
            TINY_BRIEF.model_copy(update={"budget_gbp": 1})
            if (defect == "brief" and sid == "ai")
            else TINY_BRIEF
        )
        _user_value_session(
            results,
            session_id=sid,
            arm=arm,
            brief=brief,
            screen=[(5, "x", 1)],
            verified=[(20, "v-x", 1)],
            verification_started_t=15,
            end_t=30,
        )
    _write_user_value_record(
        trial,
        "P1",
        manual_id="manual",
        breakline_id=("manual" if defect == "same-pair" else "ai"),
    )
    _write_user_value_record(
        trial,
        "P2",
        manual_id="manual2",
        breakline_id=("ai" if defect == "across-participants" else "ai2"),
    )
    with pytest.raises(ValueError, match=message):
        build_report(results, trial)


@pytest.mark.parametrize(
    "best,target", [(10.0, 9.0), (-10.0, -11.0), (0.0, 0.0), (None, None)]
)
def test_speed_target_uses_highest_feasible_b1_score(tmp_path, best, target):
    for arm in ("ultrafast", "standard", "frontier"):
        for seed in (0, 1, 2):
            info = _info(f"{arm}-{seed}", arm_id=arm, seed=seed)
            screen = [(2, "infeasible", 100, False)]
            if best is not None:
                screen += [(3, "too-low", best - 5, True), (4, "best", best, True)]
            _write_session(tmp_path, info, _basic_timeline(info, screen, []))
    # The target can come from any B1 arm, not just a speed arm.
    if best is not None:
        info = _info("random", arm_id="random")
        _write_session(
            tmp_path, info, _basic_timeline(info, [(3, "x", best, True)], [])
        )
    report = build_report(tmp_path, tmp_path / "trial")
    assert {r["target_score"] for r in report.summary.speed} == {target}
    assert {r["time_to_target_s"] for r in report.summary.speed} == {
        4 if target is not None else None
    }
    assert report.c4["holds"] is (False if target is not None else None)


def test_staged_config_resumes_matching_cells_and_reports_recorded_hardware(
    tmp_path, monkeypatch
):
    from types import SimpleNamespace

    import yaml

    from breakline.config import Settings

    canonical_path = ROOT / "bench" / "configs" / "ai_contribution.yaml"
    staged_path = canonical_path.with_name("ai_contribution_staged.yaml")
    canonical = harness.load_config(canonical_path)
    staged = harness.load_config(staged_path)
    assert staged.name == canonical.name
    assert staged.cells == tuple(
        cell for cell in canonical.cells if cell.brief_id != "B2"
    )
    assert len(staged.cells) == 30
    assert staged.site_id == canonical.site_id and staged.rounds == canonical.rounds
    assert staged.seeds == canonical.seeds and staged.escalation == canonical.escalation
    assert staged.arms == canonical.arms and staged.extra == canonical.extra
    assert staged.briefs == {name: canonical.briefs[name] for name in ("B1", "B3")}

    # Exercise the real resume/archival path with fake session writers only.
    # The second config adds a synthetic holdout, never B2.
    full_path = tmp_path / "full.yaml"
    full = yaml.safe_load(staged_path.read_text())
    full["briefs"]["HOLDOUT"] = {**full["briefs"]["B1"], "budget_gbp": 1000}
    full_path.write_text(yaml.safe_dump(full, sort_keys=False))
    monkeypatch.setattr(
        harness,
        "load",
        lambda site: SimpleNamespace(
            manifest=SimpleNamespace(
                site_id=site,
                areas=[
                    SimpleNamespace(id=area)
                    for brief in staged.briefs.values()
                    for area in brief.priority_areas
                ],
            ),
            events={brief.event_id: None for brief in staged.briefs.values()},
        ),
    )
    recorded = {"cpu": "Benchmark CPU", "cores": 12, "os": "Benchmark OS"}
    monkeypatch.setattr(harness, "capture_hardware", lambda: recorded)
    calls = []

    def fake_run(config, cell, _site, root, _existing):
        assert cell.brief_id != "B2"
        calls.append(cell)
        info = _info(
            f"{cell.brief_id}-{cell.arm}-{cell.seed}",
            brief=config.briefs[cell.brief_id],
            arm_id=cell.arm,
            seed=cell.seed,
            rounds=config.rounds,
            title=harness.bench_title(config.name, cell.brief_id, cell.arm, cell.seed),
        )
        screen = [(float(i + 1), f"x{i}", 1.0, True) for i in range(128)]
        return _write_session(root.parent, info, _basic_timeline(info, screen, []))

    monkeypatch.setattr(harness, "_run_cell", fake_run)
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path / "var",
        fireworks_api_key="test-fireworks",
        anthropic_api_key="test-anthropic",
    )
    results = tmp_path / "results"
    first = harness.run_config(staged_path, results_dir=results, settings=settings)
    assert len(first.ran) == 30 and not first.skipped
    first_id = first.ran[0][1]
    for root in (settings.data_dir, results):
        info = json.loads((root / "sessions" / first_id / "session.json").read_text())
        assert info["hardware"] == recorded

    monkeypatch.setattr(
        harness, "capture_hardware", lambda: {**recorded, "cpu": "Other CPU"}
    )
    calls.clear()
    second = harness.run_config(full_path, results_dir=results, settings=settings)
    assert dict(second.skipped) == dict(first.ran)
    assert len(calls) == 12 and {cell.brief_id for cell in calls} == {"HOLDOUT"}
    report = build_report(results, tmp_path / "trial", config_path=full_path)
    assert len(report.summary.ai_contribution) == 42
    assert {row["simulations"] for row in report.summary.ai_contribution} == {128}
    assert all(row["hardware"] == recorded for row in report.summary.speed)
    markdown = render_report(report)
    assert "| Simulations |" in markdown
    assert (
        "Benchmark CPU" in markdown
        and "Benchmark OS" in markdown
        and "Other CPU" not in markdown
    )


def test_cancelled_trial_is_unmeasured_and_history_is_separate(tmp_path):
    report = build_report(
        ROOT / "bench/results", ROOT / "bench/user_value", git_sha="test"
    )
    c7 = next(x for x in report.summary.claims if x["id"] == "C7")
    assert c7["holds"] is None and c7["numbers"] == "not measured"
    assert report.summary.user_value == []
    md = render_report(report)
    assert "C7: **not measured**" in md and "0 participants" in md
    assert (
        "Original B2" in md and "-0.0754" in md and "-0.0613" in md and "-0.0637" in md
    )
    assert all(r["brief_id"] != "B2_original" for r in report.summary.ai_contribution)


def test_cancelled_trial_never_hides_participant_records(tmp_path):
    u = tmp_path / "user_value"
    _write_user_value_record(u, "P1", manual_id="m", breakline_id="b")
    (u / "status.json").write_text('{"status":"not measured","participants":0}')
    with pytest.raises(ValueError, match="participant"):
        build_report(tmp_path / "results", u, git_sha="test")
