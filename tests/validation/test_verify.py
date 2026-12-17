"""Tests for `breakline verify` (ENGINE §7)."""

from __future__ import annotations

import json
from pathlib import Path
from shutil import copytree

import numpy as np
from typer.testing import CliRunner

from breakline.cli import app
from breakline.engine import frames
from breakline.engine.solver import RunOutput
from breakline.validation.verify import verify_session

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


def test_bad_session_directory_exits_2(tmp_path: Path) -> None:
    result = runner.invoke(app, ["verify", str(tmp_path / "missing")])

    assert result.exit_code == 2, result.output
    assert "verify error" in result.output
