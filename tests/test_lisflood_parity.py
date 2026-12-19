"""Tests for the LISFLOOD-FP parity script (self-checks, not spec values)."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import numpy as np

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "lisflood_parity.py"


def load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("lisflood_parity", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _fake_site() -> Any:
    return SimpleNamespace(
        manifest=SimpleNamespace(
            grid=SimpleNamespace(x0=100.0, y_top=280.0, rows=3, cols=4, dx=10.0),
            boundaries=[
                SimpleNamespace(edge="N", kind="inflow", start=1, end=2),
                SimpleNamespace(edge="S", kind="stage", start=2, end=3),
            ],
        )
    )


def test_footprint_metrics() -> None:
    module = load_script()
    ours = np.array([[0.0, 0.5, 0.5, 0.0]])
    ref = np.array([[0.0, 0.5, 0.0, 0.5]])
    mask = np.ones_like(ours, dtype=bool)
    m = module.footprint_metrics(ours, ref, mask)
    # Wet ours: cell 1,2; wet ref: cell 1,3 -> intersection 1, union 3.
    assert m["iou"] == 1 / 3
    assert m["engine_wet_cells"] == 2
    assert m["reference_wet_cells"] == 2
    # Over the union (cells 1, 2, 3): |0.5-0.5| + |0.5-0| + |0-0.5| = 1.0 / 3.
    assert abs(m["depth_mae_m"] - 1 / 3) < 1e-9


def test_footprint_metrics_masks_channel() -> None:
    module = load_script()
    ours = np.array([[0.5, 0.5]])
    ref = np.array([[0.0, 0.5]])
    mask = np.array([[False, True]])  # cell 0 is channel, ignored
    m = module.footprint_metrics(ours, ref, mask)
    assert m["iou"] == 1.0
    assert m["depth_mae_m"] == 0.0


def test_load_schemes_takes_round_one(tmp_path: Path) -> None:
    module = load_script()
    scheme = {
        "scheme_id": "x0000",
        "label": "s0",
        "bank_elements": [],
        "polyline_elements": [],
        "template_elements": [],
        "rationale": "",
        "origin": {"kind": "random", "strategist": "random"},
    }
    events = [
        {"type": "session.started", "session": {"session_id": "sess-1"}},
        {"type": "round.started", "round": 1},
        {"type": "proposals.received", "round": 1, "schemes": [scheme]},
        {
            "type": "proposals.received",
            "round": 2,
            "schemes": [dict(scheme, scheme_id="x0016")],
        },
    ]
    (tmp_path / "events.jsonl").write_text(
        "\n".join(json.dumps(e) for e in events) + "\n", encoding="utf-8"
    )
    session_id, schemes = module.load_schemes(tmp_path)
    assert session_id == "sess-1"
    assert [s.scheme_id for s in schemes] == ["x0000"]


def test_write_case_files(tmp_path: Path) -> None:
    module = load_script()
    site = _fake_site()
    inputs = SimpleNamespace(
        dem=np.ones((3, 4), dtype=np.float32),
        h0=np.zeros((3, 4), dtype=np.float32),
        dt=0.5,
        steps=4,
        manning_n=0.035,
        inflow_q=np.array([1.0, 2.0, 3.0, 4.0], dtype=np.float32),
        stage=np.array([21.0, 21.1, 21.2, 21.3], dtype=np.float32),
    )
    case = tmp_path / "case"
    module.write_case(case, site, inputs)
    assert case.joinpath("dem.asc").read_text().splitlines()[0] == "ncols 4"
    assert case.joinpath("dem.asc").read_text().splitlines()[1] == "nrows 3"
    bci = case.joinpath("in.bci").read_text().splitlines()
    # Inflow cells 1..2 inclusive -> x span 110..130; stage cells 2..3 -> 120..140.
    assert bci[0] == "N 110 130 QVAR input"
    assert bci[1] == "S 120 140 HVAR tail"
    par = case.joinpath("in.par").read_text()
    assert "sim_time 2\n" in par
    assert "fpfric 0.035\n" in par
    assert "saveint 60\n" in par
    assert "maxdepthonly" not in par
    bdy = case.joinpath("in.bdy").read_text().splitlines()
    assert bdy[0] == "# Bewdley"
    # 900 s / 0.5 s dt = 1800 steps per sample, so a 4-step run keeps step 0 and the last step.
    assert bdy[2] == "2 seconds"
    assert bdy[3] == "1.000000 0"
    assert bdy[4] == "4.000000 2"  # 3 * 0.5 s = 1.5 s, rounded by the %.0f format
    assert bdy[5] == "tail"
    assert bdy[7] == "21.000000 0"


def test_committed_result_meets_spec() -> None:
    """EVALUATION §2.2: 16 compiled schemes, 2 h, IoU >= 0.99 against LISFLOOD-FP 8.x."""
    result = json.loads(
        (
            Path(__file__).resolve().parents[1]
            / "bench"
            / "results"
            / "lisflood_parity.json"
        ).read_text(encoding="utf-8")
    )
    assert len(result["schemes"]) == 16
    assert result["window_s"][1] - result["window_s"][0] == 7200.0
    assert result["iou_min"] >= 0.99
    assert result["lisflood"]["version"].startswith("LISFLOOD-FP version 8.")
