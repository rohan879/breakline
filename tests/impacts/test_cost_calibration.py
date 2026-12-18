"""Tests for the cost calibration check (IMPACTS §4, P2-B3)."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

from breakline.baselines.reference import ea_scheme
from breakline.impacts.economics import URBAN_FACTOR, cost_scheme
from breakline.schemes.compiler import compile_scheme
from breakline.sites.sitepack import load

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "cost_calibration.py"
RESULT = ROOT / "bench" / "results" / "cost_calibration.json"


def _script():
    spec = importlib.util.spec_from_file_location("cost_calibration", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_committed_calibration_matches_recomputation() -> None:
    committed = json.loads(RESULT.read_bytes())
    site = load("bewdley")
    computed = cost_scheme(site, compile_scheme(site, ea_scheme(site)))

    assert committed["computed_gbp"] == computed
    assert committed["within"] is True


def test_calibration_uses_spec_reference_and_tolerance() -> None:
    committed = json.loads(RESULT.read_bytes())
    module = _script()

    # Values fixed by IMPACTS §4: reference £29m, ±35%, urban factor 6.0.
    assert module.REFERENCE_GBP == 29_000_000.0
    assert module.TOLERANCE == 0.35
    assert committed["reference_gbp"] == 29_000_000.0
    assert committed["factor"] == URBAN_FACTOR == 6.0
    deviation = abs(committed["computed_gbp"] - 29_000_000.0) / 29_000_000.0
    assert deviation <= 0.35
    assert module.calibrate() == committed
