#!/usr/bin/env python3
import numpy as np
from bench import channel, d, root, score, z
from fast import fast

assert d == 4
# Hold the actual footprint fixed by expanding each 8m cell to 2x2 4m cells.


def from8(i):
    if i < 0:
        return z, channel * False
    old = np.loadtxt(root / "wall8" / str(i) / "dem.asc", skiprows=6)
    old0 = np.loadtxt(root / "stable8" / "-1" / "dem.asc", skiprows=6)
    raised = np.where(old > old0, old, -1e3).repeat(2, 0).repeat(2, 1)
    return np.maximum(z, raised), raised > z


ids = [-1, 0, 6, 13, 14, 15]
vs = fast(ids, 0.2, design=from8)
print("4m", score(vs[0] > 0.1), np.median((vs[0] + z)[485 // d][channel[485 // d]]))
for i, v in zip(ids, vs):
    a = vs[0]
    mask = ~(channel | from8(i)[1])
    print(
        i,
        "dry",
        ((a > 0.1) & (v <= 0.1) & mask).sum() * 16,
        "new",
        ((a <= 0.1) & (v > 0.1) & mask).sum() * 16,
        "deeper",
        ((a > 0.1) & ((v - a) > 0.1) & mask).sum() * 16,
        "max",
        v.max(),
    )
np.savez("fine.npz", vs=vs)
