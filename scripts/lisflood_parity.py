#!/usr/bin/env python3
"""Footprint parity with LISFLOOD-FP on 16 compiled showcase schemes (EVALUATION §2.2).

Runs the engine and LISFLOOD-FP on identical inputs (the site pack's DEM with
each compiled scheme, the manifest's boundaries, the 2 h Nov 2000 spike window)
and writes bench/results/lisflood_parity.json.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import subprocess
import tempfile
from pathlib import Path

import numpy as np

from breakline.contracts import Scheme, Window
from breakline.engine.solver import engine_version, prepare_inputs, simulate
from breakline.schemes.compiler import compile_scheme
from breakline.sites.sitepack import load

REPO_ROOT = Path(__file__).resolve().parents[1]
OUT_PATH = REPO_ROOT / "bench" / "results" / "lisflood_parity.json"
# Spike bench.py window for Bewdley: 2 h ending 2000-11-02T14:00 (event t=0 is 2000-10-31T22:00).
SPIKE_WINDOW = Window(start_s=136800.0, end_s=144000.0)
WET_M = 0.10
PASS_IOU = 0.99
LISFLOOD_COMMIT = "46e5991993d09c8ca1b0eeac3ce99e8e19cd6df1"
# Spike bench.py LISFLOOD-FP parameters for the same inputs. Depth snapshots
# every 60 s from the engine's 1 h warm-up (ENGINE §2.5) to the end give the
# running maximum over the same hour the engine's out_max_h covers.
LISFLOOD_PARAMS = {
    "initial_tstep": 2,
    "massint": 300,
    "saveint": 60,
    "cfl": 0.45,
    "theta": 0.9,
}
WARMUP_S = 3600.0


def load_schemes(session_dir: Path) -> tuple[str, list[Scheme]]:
    """Return the session ID and the 16 compiled schemes of its first round."""
    events = [
        json.loads(line)
        for line in (session_dir / "events.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
    ]
    session = next(e["session"] for e in events if e["type"] == "session.started")
    first = next(
        e for e in events if e["type"] == "proposals.received" and e["round"] == 1
    )
    return session["session_id"], [Scheme.model_validate(s) for s in first["schemes"]]


def writeasc(fn: Path, a: np.ndarray, x0: float, y0: float, d: float) -> None:
    n, m = a.shape
    np.savetxt(
        fn,
        a,
        fmt="%.4f",
        header=(
            f"ncols {m}\nnrows {n}\nxllcorner {x0}\nyllcorner {y0}\n"
            f"cellsize {d}\nNODATA_value -9999"
        ),
        comments="",
    )


def write_case(p: Path, site, inputs) -> None:
    """Write the LISFLOOD-FP case for the same arrays the engine is given."""
    grid = site.manifest.grid
    x0, y0, d = grid.x0, grid.y_top - grid.rows * grid.dx, grid.dx
    p.mkdir(parents=True, exist_ok=True)
    writeasc(p / "dem.asc", inputs.dem, x0, y0, d)
    writeasc(p / "depth.asc", inputs.h0, x0, y0, d)
    # Manifest boundaries are inclusive; the bci spans the cell edges around them.
    edges = {(b.edge, b.kind): (b.start, b.end + 1) for b in site.manifest.boundaries}
    in0, in1 = edges[("N", "inflow")]
    out0, out1 = edges[("S", "stage")]
    (p / "in.bci").write_text(
        f"N {x0 + in0 * d:.0f} {x0 + in1 * d:.0f} QVAR input\n"
        f"S {x0 + out0 * d:.0f} {x0 + out1 * d:.0f} HVAR tail\n"
    )
    # Boundary series at the 15-minute gauge spacing, sampled from the engine's
    # own interpolated forcing so both models see the same values.
    per_sample = int(round(900.0 / inputs.dt))
    idx = list(range(0, inputs.steps, per_sample))
    if idx[-1] != inputs.steps - 1:
        idx.append(inputs.steps - 1)
    secs = [k * inputs.dt for k in idx]
    with open(p / "in.bdy", "w", encoding="utf-8") as f:
        print("# Bewdley", file=f)
        for name, values in (
            ("input", inputs.inflow_q),
            ("tail", inputs.stage),
        ):
            print(name, file=f)
            print(len(idx), "seconds", file=f)
            for t, k in zip(secs, idx):
                print(f"{float(values[k]):.6f} {t:.0f}", file=f)
    sim_time = inputs.steps * inputs.dt
    (p / "in.par").write_text(
        f"DEMfile dem.asc\nresroot out\nsim_time {sim_time:.0f}\n"
        f"initial_tstep {LISFLOOD_PARAMS['initial_tstep']}\n"
        f"massint {LISFLOOD_PARAMS['massint']}\n"
        f"saveint {LISFLOOD_PARAMS['saveint']}\n"
        f"fpfric {inputs.manning_n}\n"
        "bcifile in.bci\nbdyfile in.bdy\nstartfile depth.asc\n"
        f"acceleration\ncfl {LISFLOOD_PARAMS['cfl']}\n"
        f"theta {LISFLOOD_PARAMS['theta']}\n"
    )


def run_lisflood(binary: Path, case_dir: Path) -> tuple[np.ndarray, str]:
    """Run LISFLOOD-FP and return (post-warm-up max depth, version line from its log)."""
    env = {**os.environ, "OMP_NUM_THREADS": "1", "OMP_WAIT_POLICY": "PASSIVE"}
    proc = subprocess.run(
        [str(binary), "-v", "in.par"],
        cwd=case_dir,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    version = next(
        (line.strip() for line in proc.stdout.splitlines() if "LISFLOOD-FP" in line),
        "",
    )
    # out-0000.wd is the initial state; file k is at k * saveint seconds.
    snaps = sorted(case_dir.glob("out-*.wd"))
    later = [
        p
        for p in snaps
        if int(p.stem.split("-")[1]) * LISFLOOD_PARAMS["saveint"] >= WARMUP_S
    ]
    if not later:
        raise ValueError(f"no depth snapshots at or after {WARMUP_S:g} s in {snaps}")
    v = np.maximum.reduce([np.loadtxt(p, skiprows=6) for p in later])
    if not (np.isfinite(v).all() and v.max() < 30):
        raise ValueError("LISFLOOD-FP output is not finite or exceeds 30 m")
    return v, version


def footprint_metrics(
    ours: np.ndarray, reference: np.ndarray, mask: np.ndarray
) -> dict[str, float]:
    """IoU of wet footprints (> 0.10 m) and depth MAE over their union, outside the channel."""
    wet_ours = (ours > WET_M) & mask
    wet_ref = (reference > WET_M) & mask
    union = wet_ours | wet_ref
    iou = float((wet_ours & wet_ref).sum()) / float(union.sum())
    mae = float(
        np.abs(ours.astype(np.float64) - reference.astype(np.float64))[union].mean()
    )
    return {
        "iou": iou,
        "depth_mae_m": mae,
        "engine_wet_cells": float(wet_ours.sum()),
        "reference_wet_cells": float(wet_ref.sum()),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--lisflood", type=Path, required=True, help="LISFLOOD-FP binary"
    )
    parser.add_argument(
        "--session", type=Path, required=True, help="Showcase session dir"
    )
    parser.add_argument("--out", type=Path, default=OUT_PATH)
    parser.add_argument("--work", type=Path, default=None, help="Keep case dirs here")
    args = parser.parse_args()

    site = load("bewdley")
    base_event = site.events["nov2000"]
    event = base_event.model_copy(update={"screen_window": SPIKE_WINDOW})
    session_id, schemes = load_schemes(args.session)
    dx = float(site.manifest.grid.dx)
    mask = ~site.channel

    rows: list[dict] = []
    version = ""
    with tempfile.TemporaryDirectory() as td:
        root = Path(args.work) if args.work is not None else Path(td)
        for scheme in schemes:
            compiled = compile_scheme(site, scheme)
            out = simulate(site, event, "screen", dem=compiled.dem, n_frames=0)
            if out.unstable:
                raise RuntimeError(f"engine unstable on {scheme.scheme_id}")
            case_dir = root / scheme.scheme_id
            inputs = prepare_inputs(site, event, "screen", dem=compiled.dem, n_frames=0)
            write_case(case_dir, site, inputs)
            ref, version = run_lisflood(args.lisflood, case_dir)
            m = footprint_metrics(out.max_depth, ref, mask)
            rows.append(
                {
                    "scheme_id": scheme.scheme_id,
                    "iou": round(m["iou"], 6),
                    "depth_mae_m": round(m["depth_mae_m"], 6),
                    "engine_wet_m2": round(m["engine_wet_cells"] * dx * dx, 1),
                    "lisflood_wet_m2": round(m["reference_wet_cells"] * dx * dx, 1),
                }
            )
            print(
                scheme.scheme_id,
                f"IoU {m['iou']:.4f}",
                f"MAE {m['depth_mae_m']:.4f} m",
                flush=True,
            )

    ious = [r["iou"] for r in rows]
    maes = [r["depth_mae_m"] for r in rows]
    doc = {
        "site_id": "bewdley",
        "event_id": event.event_id,
        "window_s": [SPIKE_WINDOW.start_s, SPIKE_WINDOW.end_s],
        "threshold_m": WET_M,
        "mask": "outside the site channel mask",
        "max_window_s": [WARMUP_S, SPIKE_WINDOW.end_s - SPIKE_WINDOW.start_s],
        "max_window_note": (
            "both maxima cover the hour after the 3600 s warm-up: the engine's "
            "out_max_h is a running max over every step from 3600 s (ENGINE §2.5); "
            "LISFLOOD-FP is the elementwise max of its depth snapshots every "
            f"{LISFLOOD_PARAMS['saveint']} s from 3600 s to 7200 s"
        ),
        "session_id": session_id,
        "scheme_selection": f"round 1 ({len(rows)} schemes)",
        "engine_version": engine_version(),
        "lisflood": {
            "commit": LISFLOOD_COMMIT,
            "version": version,
            "binary": str(args.lisflood),
            "parameters": LISFLOOD_PARAMS,
        },
        "host": {
            "os": platform.platform(),
            "cores": os.cpu_count(),
        },
        "schemes": rows,
        "iou_min": min(ious),
        "iou_median": float(np.median(ious)),
        "iou_max": max(ious),
        "depth_mae_mean_m": round(float(np.mean(maes)), 6),
        "pass_iou": PASS_IOU,
        "pass": bool(min(ious) >= PASS_IOU),
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps(doc, indent=2, allow_nan=False) + "\n", encoding="utf-8"
    )
    print(
        f"IoU min {doc['iou_min']:.4f} median {doc['iou_median']:.4f} "
        f"max {doc['iou_max']:.4f}; pass (>= {PASS_IOU}): {doc['pass']}; wrote {args.out}"
    )


if __name__ == "__main__":
    main()
