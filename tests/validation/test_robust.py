"""Tests for `breakline robust` (ENGINE §7, EVALUATION §2.3)."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

import breakline.validation.robust as robust_module
from breakline.cli import app
from breakline.contracts import Brief, RunMetrics, Scheme
from breakline.engine.solver import DEFAULT_FRAMES, ParamOverrides, simulate
from breakline.impacts.metrics import baseline_state, evaluate
from breakline.schemes.compiler import compile_scheme
from breakline.sites.sitepack import load
from breakline.validation.robust import (
    NOMINAL_INDEX,
    perturbations,
    robust_session,
    summarise,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURE = REPO_ROOT / "tests" / "fixtures" / "sessions" / "tiny-fixture"

runner = CliRunner()


def _metrics(
    *, protected: int = 0, score: float = 0.0, feasible: bool = True
) -> RunMetrics:
    return RunMetrics(
        properties_affected=0,
        properties_flooded=0,
        properties_protected=protected,
        priority_protected=0,
        properties_newly_flooded=0,
        newly_wet_area_m2=0.0,
        deeper_area_m2=0.0,
        downstream_stage_change_m=0.0,
        cost_gbp=0.0,
        damage_gbp=0.0,
        damage_avoided_gbp=0.0,
        benefit_cost_ratio=None,
        within_budget=True,
        feasible=feasible,
        score=score,
        mass_error_pct=0.0,
    )


_CANONICAL = {"a": "a", "b": "b", "c": "c"}


def _row(**kwargs: dict) -> dict[str, RunMetrics]:
    return {run_id: _metrics(**spec) for run_id, spec in kwargs.items()}


def test_perturbation_grid_matches_spec() -> None:
    grid = [(p.manning_n, p.bed_delta_m, p.inflow_scale) for p in perturbations()]

    expected = {
        (n, d, s)
        for n in (0.030, 0.035, 0.040)
        for d in (-0.4, 0.0, 0.4)
        for s in (0.9, 1.0, 1.1)
    }
    assert len(grid) == 27
    assert set(grid) == expected
    assert grid[NOMINAL_INDEX] == (0.035, 0.0, 1.0)


def test_summarise_known_ranking_shift() -> None:
    # Nominal order a > b > c. In 14 perturbations it holds; in 13, b moves first.
    nominal = _row(
        a={"protected": 10, "score": 10.0},
        b={"protected": 8, "score": 8.0},
        c={"protected": 5, "score": 5.0},
    )
    swapped = _row(
        a={"protected": 9, "score": 9.0},
        b={"protected": 12, "score": 12.0},
        c={"protected": 5, "score": 5.0},
    )
    rows = [nominal] * 14 + [swapped] * 13

    report = summarise(["a", "b", "c"], _CANONICAL, rows, NOMINAL_INDEX)

    # a stays first in 14 of 27 perturbations.
    assert report["top_stays_first_share"] == 14 / 27
    # 14 perturbations have tau 1; 13 reverse only the (a, b) pair: tau = 1/3.
    assert report["kendall_tau_median"] == 1.0
    by_id = {item["run_id"]: item for item in report["schemes"]}
    assert by_id["a"]["protected_min"] == 9
    assert by_id["a"]["protected_median"] == 10
    assert by_id["a"]["protected_max"] == 10
    assert by_id["b"]["protected_min"] == 8
    assert by_id["b"]["protected_median"] == 8
    assert by_id["b"]["protected_max"] == 12
    assert by_id["c"] == {
        "run_id": "c",
        "protected_min": 5,
        "protected_median": 5,
        "protected_max": 5,
    }


def test_summarise_ranks_by_score_when_protected_ties() -> None:
    # Protected counts all tie at 0; only the scores order the schemes.
    nominal = _row(a={"score": 1.0}, b={"score": 0.5}, c={"score": 0.25})
    swapped = _row(a={"score": 0.5}, b={"score": 0.75}, c={"score": 0.25})
    rows = [nominal] * 14 + [swapped] * 13

    report = summarise(["a", "b", "c"], _CANONICAL, rows, NOMINAL_INDEX)

    assert report["top_stays_first_share"] == 14 / 27
    for item in report["schemes"]:
        assert item["protected_min"] == 0
        assert item["protected_median"] == 0
        assert item["protected_max"] == 0


def test_summarise_infeasible_scheme_ranks_last() -> None:
    # b is nominally first; in every other perturbation it turns infeasible and
    # a leads. The nominal row sits at NOMINAL_INDEX (13 of 27).
    nominal = _row(a={"protected": 2, "score": 1.0}, b={"protected": 5, "score": 10.0})
    b_infeasible = _row(
        a={"protected": 2, "score": 1.0},
        b={"protected": 8, "score": 10.0, "feasible": False},
    )
    rows = [b_infeasible] * 13 + [nominal] + [b_infeasible] * 13

    report = summarise(["a", "b"], _CANONICAL, rows, NOMINAL_INDEX)

    assert report["top_stays_first_share"] == 1 / 27
    # The two schemes swap order in 26 of 27 perturbations: tau = -1 there.
    assert report["kendall_tau_median"] == -1.0
    by_id = {item["run_id"]: item for item in report["schemes"]}
    assert by_id["b"]["protected_min"] == 5
    assert by_id["b"]["protected_max"] == 8


def test_robust_tiny_fixture_uses_top_feasible_screen_runs() -> None:
    report = robust_session(FIXTURE, top=4)

    assert report["session_id"] == "tiny-fixture"
    assert report["site_id"] == "tiny"
    assert report["event_id"] == "synth"
    assert report["window"] == "screen"
    assert len(report["perturbations"]) == 27
    assert len(report["per_perturbation"]) == 27
    # Session score order among feasible screen runs; the infeasible outside-wall
    # and the full-window v- runs are excluded.
    assert [item["run_id"] for item in report["schemes"]] == [
        "west-wall",
        "east-wall",
        "east-embankment",
    ]
    assert 0.0 <= report["top_stays_first_share"] <= 1.0
    assert report["kendall_tau_median"] is not None
    for item in report["schemes"]:
        assert item["protected_min"] <= item["protected_median"]
        assert item["protected_median"] <= item["protected_max"]
    for row in report["per_perturbation"]:
        assert len(row["ranking"]) == 3


def test_robust_values_match_direct_engine_call() -> None:
    report = robust_session(FIXTURE, top=1)
    info = json.loads((FIXTURE / "session.json").read_text(encoding="utf-8"))
    brief = Brief.model_validate(info["brief"])
    site = load(info["site_id"])
    event = site.events[brief.event_id]
    overrides = ParamOverrides(manning_n=0.030, bed_delta_m=-0.4, inflow_scale=0.9)

    base_out = simulate(
        site,
        event,
        "screen",
        overrides=overrides,
        n_frames=DEFAULT_FRAMES["screen"],
    )
    base = baseline_state(site, base_out)
    record = next(
        json.loads(line)["record"]
        for line in (FIXTURE / "events.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
        and json.loads(line)["type"] == "run.completed"
        and json.loads(line)["record"]["run_id"] == "west-wall"
    )
    compiled = compile_scheme(site, Scheme.model_validate(record["scheme"]))
    out = simulate(
        site,
        event,
        "screen",
        dem=compiled.dem,
        overrides=overrides,
        n_frames=DEFAULT_FRAMES["screen"],
    )
    metrics, _ = evaluate(site, brief, compiled, out, base)

    row = next(
        item
        for item in report["per_perturbation"]
        if (item["manning_n"], item["bed_delta_m"], item["inflow_scale"])
        == (0.030, -0.4, 0.9)
    )
    assert row["protected"]["west-wall"] == metrics.properties_protected


def test_robust_metrics_include_downstream_stage_change(monkeypatch) -> None:
    captured: list[RunMetrics] = []
    real_evaluate = robust_module.evaluate

    def recording(site, brief, item, out, base):
        metrics, diagnostics = real_evaluate(site, brief, item, out, base)
        captured.append(metrics)
        return metrics, diagnostics

    monkeypatch.setattr(robust_module, "evaluate", recording)
    robust_session(FIXTURE, top=1)

    assert len(captured) == 27
    assert any(metrics.downstream_stage_change_m != 0.0 for metrics in captured)


def test_robust_rejects_site_with_nonstandard_manning(monkeypatch) -> None:
    other = SimpleNamespace(manifest=SimpleNamespace(manning_n=0.040))
    monkeypatch.setattr(robust_module, "load", lambda site_id: other)

    with pytest.raises(ValueError, match="manning_n"):
        robust_session(FIXTURE)


def test_cli_robust_writes_json(tmp_path: Path) -> None:
    out = tmp_path / "robust_tiny.json"
    result = runner.invoke(app, ["robust", str(FIXTURE), "--out", str(out)])

    assert result.exit_code == 0, result.output
    assert "tiny-fixture" in result.output
    assert f"wrote {out}" in result.output
    doc = json.loads(out.read_text(encoding="utf-8"))
    assert doc["session_id"] == "tiny-fixture"
    assert len(doc["schemes"]) == 3


def test_cli_robust_missing_session_exits_2(tmp_path: Path) -> None:
    result = runner.invoke(app, ["robust", str(tmp_path / "missing")])

    assert result.exit_code == 2, result.output
    assert "robust error" in result.output
