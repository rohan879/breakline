#!/usr/bin/env python3
import os
import sys

import numpy as np
from bench import bed, channel, d, datefn, fall, fric, h, hours, n, q, scheme, score, z
from fast import fast


def summary(v):
    wet = v > 0.10
    gauge = np.median((v + z)[485 // d][channel[485 // d]])
    print(
        "Land CSI",
        score(wet),
        "sloping water surface CSI",
        score(h.max() + (485 - np.arange(n)[:, None] * d) * fall / 795 - z > 0.1),
        "gauge error m",
        round(gauge - h.max(), 3),
        "max depth",
        v.max().round(3),
        "finite",
        np.isfinite(v).all(),
        flush=True,
    )


def impacts(base, vs):
    for i, v in enumerate(vs):
        _, wall = scheme(i)
        mask = ~(channel | wall)
        dry = (v <= 0.1) & (base > 0.1) & mask
        wetter = (v > 0.1) & (base <= 0.1) & mask
        deeper = ((v - base) > 0.1) & (base > 0.1) & mask
        print(
            "design",
            i,
            "dry m2",
            dry.sum() * d * d,
            "new wet m2",
            wetter.sum() * d * d,
            "deeper m2",
            deeper.sum() * d * d,
            "peak",
            round(float(v.max()), 3),
            flush=True,
        )


if __name__ == "__main__":
    print(
        "case",
        datefn,
        d,
        hours,
        bed,
        fric,
        fall,
        "h",
        h.min(),
        h.max(),
        "Q",
        q.min(),
        q.max(),
        flush=True,
    )
    base = fast([-1], float(os.getenv("DT", ".45")))[0]
    summary(base)
    if len(sys.argv) > 1:
        vs = fast(range(16), float(os.getenv("DT", ".45")), int(sys.argv[1]))
        impacts(base, vs)
        if len(sys.argv) > 2:
            np.savez(sys.argv[2], base=base, schemes=vs)
