#!/usr/bin/env python3
import ctypes as ct
import os
import sys
import time
from pathlib import Path

import numpy as np
from bench import (
    channel,
    d,
    fall,
    fric,
    h,
    hours,
    inlet,
    load,
    m,
    n,
    outlet,
    q,
    root,
    scheme,
    score,
    secs,
    startdepth,
    z,
)

solve = ct.CDLL(str(root / "libscreen.so")).solve
solve.argtypes = (
    [ct.c_int] * 3
    + [ct.c_float] * 2
    + [ct.c_int, ct.c_float]
    + [ct.c_int] * 4
    + [ct.c_void_p] * 6
)
solve.restype = None


def fast(ids, dt=0.45, reps=1, design=scheme):
    steps = round(hours * 3600 / dt)
    arrs = [
        np.array([design(i)[0] for i in ids], dtype="f"),
        startdepth.astype("f"),
        np.interp(np.arange(steps) * dt, secs, q / (len(inlet) * d)).astype("f"),
        np.interp(np.arange(steps) * dt, secs, h - fall).astype("f"),
        np.zeros((len(ids), n, m), "f"),
        np.zeros((len(ids), 2), "d"),
    ]
    durations = []
    for rep in range(reps):
        t = time.perf_counter()
        solve(
            len(ids),
            n,
            m,
            d,
            dt,
            steps,
            fric,
            inlet[0],
            inlet[-1] + 1,
            outlet[0] - 3,
            min(m, outlet[-1] + 4),
            *[a.ctypes.data for a in arrs],
        )
        durations.append(time.perf_counter() - t)
        assert np.isfinite(arrs[-2]).all() and arrs[-2].max() < 20
        print(
            "fast",
            len(ids),
            "seconds",
            round(durations[-1], 4),
            "mass residual",
            round(np.max(np.abs(arrs[-1][:, 0] / arrs[-1][:, 1])) * 100, 5),
            "%",
            flush=True,
        )
    if reps > 1:
        print(
            "Solver seconds (min, median, p95, max)",
            np.percentile(durations, [0, 50, 95, 100]).round(4),
            "sum",
            round(sum(durations), 4),
        )
    return arrs[-2]


if __name__ == "__main__":
    dt = float(os.getenv("DT", ".45"))
    base = fast([-1], dt)[0]
    a = fast(range(16), dt, int(os.getenv("REPS", "3")))
    np.savez(sys.argv[1] + ".npz", base=base, schemes=a)
    for i, v in enumerate([base, *a], -1):
        ref = load(Path("stable8/-1") if i == -1 else Path("wall8") / str(i))
        interest = ((ref > 0.1) | (v > 0.1)) & ~channel
        print(
            i,
            "CSI",
            score(v > 0.1),
            "IoU vs reference",
            score(v > 0.1, obs=ref > 0.1),
            "wet m²",
            np.sum((v > 0.1) & ~channel) * d * d,
            "ref wet m²",
            np.sum((ref > 0.1) & ~channel) * d * d,
            "depth MAE",
            np.abs(ref[interest] - v[interest]).mean().round(4),
            "peak",
            v.max(),
            "stage",
            np.median((v + z)[485 // d][channel[485 // d]]).round(3),
        )
