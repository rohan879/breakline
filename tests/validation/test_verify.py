"""Tests for `breakline verify` (ENGINE §7)."""

from __future__ import annotations

import copy
import json
from dataclasses import replace
from pathlib import Path
from shutil import copytree

import numpy as np
from shapely.geometry import LineString
from typer.testing import CliRunner

from breakline.ai.proposer import duplicate_diagnostic
from breakline.cli import app
from breakline.contracts import RunRecord, TemplateElement
from breakline.engine import frames
from breakline.engine.solver import RunOutput
from breakline.sites.sitepack import load
from breakline.validation.verify import _verify_duplicate, load_session, verify_session

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURE = REPO_ROOT / "tests" / "fixtures" / "sessions" / "tiny-fixture"

runner = CliRunner()


def _copy_fixture(tmp_path: Path) -> Path:
    dest = tmp_path / "tiny-fixture"
    copytree(FIXTURE, dest)
    return dest


def _events(session: Path) -> list[dict]:
    path = session / "events.jsonl"
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def _write_events(session: Path, rows: list[dict]) -> None:
    (session / "events.jsonl").write_text(
        "".join(json.dumps(row, separators=(",", ":")) + "\n" for row in rows),
        encoding="utf-8",
    )


def _record(rows: list[dict], run_id: str) -> dict:
    return next(
        row["record"]
        for row in rows
        if row["type"] == "run.completed" and row["record"]["run_id"] == run_id
    )


def _mutate_record(session: Path, run_id: str, mutate) -> None:
    rows = _events(session)
    mutate(_record(rows, run_id))
    _write_events(session, rows)


def test_verify_tiny_fixture_passes() -> None:
    report = verify_session(FIXTURE)

    assert report["session_id"] == "tiny-fixture"
    assert report["runs"] == 7
    assert report["mismatches"] == 0
    assert report["ok"] is True
    assert all(item["ok"] for item in report["details"])


def test_cli_verify_passes_and_writes_json(tmp_path: Path) -> None:
    out = tmp_path / "verify_tiny.json"
    result = runner.invoke(app, ["verify", str(FIXTURE), "--out", str(out)])

    assert result.exit_code == 0, result.output
    assert "MISMATCH" not in result.output
    assert "tiny-fixture: 7 runs, 0 mismatches" in result.output
    doc = json.loads(out.read_text(encoding="utf-8"))
    assert doc["session_id"] == "tiny-fixture"
    assert doc["runs"] == 7
    assert doc["mismatches"] == 0
    assert doc["ok"] is True


def test_corrupted_metric_exits_1(tmp_path: Path) -> None:
    session = _copy_fixture(tmp_path)
    _mutate_record(
        session, "east-wall", lambda r: r["metrics"].update(properties_protected=5)
    )

    result = runner.invoke(app, ["verify", str(session)])

    assert result.exit_code == 1, result.output
    assert "MISMATCH" in result.output
    assert "properties_protected" in result.output


def test_property_count_tolerance_follows_spec(tmp_path: Path) -> None:
    # Tolerance is max(2, 2% of the recorded count); for 0 that is 2.
    within = _copy_fixture(tmp_path / "within")
    _mutate_record(
        within, "east-wall", lambda r: r["metrics"].update(properties_protected=2)
    )
    assert verify_session(within)["ok"] is True

    beyond = _copy_fixture(tmp_path / "beyond")
    _mutate_record(
        beyond, "east-wall", lambda r: r["metrics"].update(properties_protected=3)
    )
    assert verify_session(beyond)["ok"] is False


def test_float_tolerance_follows_spec(tmp_path: Path) -> None:
    # score is -0.21, so tolerance is max(0.01, 1% of 0.21) = 0.01.
    within = _copy_fixture(tmp_path / "within")
    _mutate_record(within, "east-wall", lambda r: r["metrics"].update(score=-0.215))
    assert verify_session(within)["ok"] is True

    beyond = _copy_fixture(tmp_path / "beyond")
    _mutate_record(beyond, "east-wall", lambda r: r["metrics"].update(score=-0.225))
    assert verify_session(beyond)["ok"] is False


def test_corrupted_non_simulated_diagnostics_fails(tmp_path: Path) -> None:
    session = _copy_fixture(tmp_path)

    def mutate(record: dict) -> None:
        record["diagnostics"][0]["code"] = "too_short"

    _mutate_record(session, "outside-wall", mutate)

    report = verify_session(session)
    assert report["ok"] is False
    (item,) = [d for d in report["details"] if not d["ok"]]
    assert item["run_id"] == "outside-wall"
    assert any("diagnostics differ" in problem for problem in item["problems"])


def test_missing_frames_are_skipped(tmp_path: Path) -> None:
    session = _copy_fixture(tmp_path)
    rows = _events(session)
    for row in rows:
        if row["type"] == "run.completed":
            row["record"]["frames_file"] = None
    _write_events(session, rows)
    for path in (session / "runs").glob("*.blf.gz"):
        path.unlink()

    assert verify_session(session)["ok"] is True


def test_missing_referenced_frames_file_fails(tmp_path: Path) -> None:
    session = _copy_fixture(tmp_path)
    (session / "runs" / "east-wall.blf.gz").unlink()

    report = verify_session(session)
    assert report["ok"] is False
    (item,) = [d for d in report["details"] if not d["ok"]]
    assert item["run_id"] == "east-wall"
    assert any("frames file is missing" in problem for problem in item["problems"])


def test_corrupted_frames_fail_iou_and_building_checks(tmp_path: Path) -> None:
    session = _copy_fixture(tmp_path)
    path = session / "runs" / "east-wall.blf.gz"
    header, _stored, _max_depth, footprint = frames.decode(path.read_bytes())
    zeros = np.zeros((header.rows, header.cols), dtype=np.float32)
    dry = RunOutput(
        max_depth=zeros,
        frames=np.zeros((header.n_frames, header.rows, header.cols), dtype=np.float32),
        frame_times_s=header.frame_times_s,
        outflow_m3s=np.zeros(header.n_frames, dtype=np.float32),
        down_stage_max_m=0.0,
        mass_error_pct=0.0,
        unstable=False,
        wall_s=0.0,
    )
    path.write_bytes(frames.encode(dry, footprint, header))

    report = verify_session(session)
    (item,) = [d for d in report["details"] if not d["ok"]]
    assert item["run_id"] == "east-wall"
    joined = " ".join(item["problems"])
    assert "IoU" in joined
    assert "buildings changed flooded status" in joined


def _add_duplicate(session: Path, original_id: str, dup_id: str, mutate=None) -> None:
    """Insert a duplicate as the session loop records it (AI §4), before round end."""
    rows = _events(session)
    record = copy.deepcopy(_record(rows, original_id))
    record.update(
        run_id=dup_id,
        simulated=False,
        diagnostics=[duplicate_diagnostic(original_id).model_dump()],
        element_stats=[],
        sim_wall_s=None,
    )
    record["scheme"]["scheme_id"] = dup_id
    if mutate is not None:
        mutate(record)
    end = next(i for i, row in enumerate(rows) if row["type"] == "round.completed")
    template = {k: v for k, v in rows[end - 1].items() if k != "record"}
    rows.insert(end, {**template, "record": record})
    for seq, row in enumerate(rows):
        row["seq"] = seq
    _write_events(session, rows)


def test_feasible_and_rejected_duplicates_pass(tmp_path: Path) -> None:
    session = _copy_fixture(tmp_path)
    _add_duplicate(session, "east-wall", "east-wall-dup")
    _add_duplicate(session, "outside-wall", "outside-wall-dup")

    report = verify_session(session)

    assert report["runs"] == 9
    assert report["ok"] is True, report["details"]


def _only_problem(report: dict, run_id: str) -> str:
    (item,) = [d for d in report["details"] if not d["ok"]]
    assert item["run_id"] == run_id
    return " ".join(item["problems"])


def test_duplicate_of_unrecorded_or_later_run_fails(tmp_path: Path) -> None:
    session = _copy_fixture(tmp_path)

    def point_to_later_run(record: dict) -> None:
        record["diagnostics"][0]["message"] = "Duplicate of v-west-wall"

    _add_duplicate(session, "west-wall", "west-wall-dup", point_to_later_run)

    joined = _only_problem(verify_session(session), "west-wall-dup")
    assert "v-west-wall is not recorded before the duplicate" in joined


def test_duplicate_with_changed_metrics_or_frames_fails(tmp_path: Path) -> None:
    session = _copy_fixture(tmp_path)

    def corrupt(record: dict) -> None:
        record["metrics"]["properties_protected"] += 1
        record["frames_file"] = "runs/west-wall.blf.gz"

    _add_duplicate(session, "east-wall", "east-wall-dup", corrupt)

    joined = _only_problem(verify_session(session), "east-wall-dup")
    assert "metrics differs" in joined
    assert "frames_file differs" in joined


def test_duplicate_of_a_different_scheme_fails(tmp_path: Path) -> None:
    session = _copy_fixture(tmp_path)

    def raise_crest(record: dict) -> None:
        record["scheme"]["polyline_elements"][0]["crest_m_aod"] += 0.5

    _add_duplicate(session, "east-wall", "east-wall-dup", raise_crest)

    assert "compiled DEM differs" in _only_problem(
        verify_session(session), "east-wall-dup"
    )


def _template_site():
    def line(asset_id: str, x: float, line_id: str) -> dict:
        return {
            "asset_id": asset_id,
            "kind": "wall",
            "crest_m_aod": 20.5,
            "crest_source": "actual",
            "built": "2025",
            "line_id": line_id,
            "geometry": LineString([(x, 200), (x, 160)]),
        }

    tiny = load("tiny")
    return replace(tiny, defences_ea=[line("a1", 420, "t1"), line("b1", 460, "t2")])


def _with_templates(record: RunRecord, run_id: str, raises: list) -> RunRecord:
    scheme = record.scheme.model_copy(
        update={
            "scheme_id": run_id,
            "polyline_elements": [],
            "template_elements": [
                TemplateElement(template_id=t, crest_raise_m=r) for t, r in raises
            ],
        }
    )
    return record.model_copy(update={"run_id": run_id, "scheme": scheme})


def test_duplicate_with_reordered_templates_passes_and_changed_raise_fails() -> None:
    site = _template_site()
    _info, events = load_session(FIXTURE)
    east = next(
        e.record
        for e in events
        if e.type == "run.completed" and e.record.run_id == "east-wall"
    )
    original = _with_templates(east, "orig", [("t1", 0.1), ("t2", 0.0)])

    def duplicate(raises: list) -> RunRecord:
        dup = _with_templates(original, "dup", raises)
        return dup.model_copy(
            update={
                "simulated": False,
                "diagnostics": [duplicate_diagnostic("orig")],
                "element_stats": [],
            }
        )

    earlier = {"orig": original}
    assert _verify_duplicate(site, duplicate([("t2", 0.0), ("t1", 0.1)]), earlier) == []
    problems = _verify_duplicate(site, duplicate([("t2", 0.2), ("t1", 0.1)]), earlier)
    assert any("compiled DEM differs" in p for p in problems)


def test_bad_session_directory_exits_2(tmp_path: Path) -> None:
    result = runner.invoke(app, ["verify", str(tmp_path / "missing")])

    assert result.exit_code == 2, result.output
    assert "verify error" in result.output
