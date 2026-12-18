#!/usr/bin/env python3
"""Check the screening cost model against Bewdley out-turn costs (IMPACTS §4)."""

from __future__ import annotations

import json
from pathlib import Path

from breakline.baselines.reference import ea_scheme
from breakline.impacts.economics import URBAN_FACTOR, cost_scheme
from breakline.schemes.compiler import compile_scheme
from breakline.sites.sitepack import load

REPO_ROOT = Path(__file__).resolve().parents[1]
OUT_PATH = REPO_ROOT / "bench" / "results" / "cost_calibration.json"
REFERENCE_GBP = 29_000_000.0
TOLERANCE = 0.35


def calibrate() -> dict[str, float | bool]:
    """Compute the EA all-assets cost and check it against the reference."""
    site = load("bewdley")
    compiled = compile_scheme(site, ea_scheme(site))
    computed = cost_scheme(site, compiled)
    return {
        "computed_gbp": computed,
        "reference_gbp": REFERENCE_GBP,
        "factor": URBAN_FACTOR,
        "within": abs(computed - REFERENCE_GBP) <= TOLERANCE * REFERENCE_GBP,
    }


def main() -> None:
    """Write bench/results/cost_calibration.json."""
    result = calibrate()
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(
        json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8"
    )
    print(json.dumps(result))


if __name__ == "__main__":
    main()
