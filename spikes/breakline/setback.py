#!/usr/bin/env python3
import sys

import numpy as np
from bench import channel, d, z
from fast import fast

assert d == 8


def setback(i):
    if i < 0:
        return z, channel * False
    # Set back from the main channel to leave space for water to pass.
    margin = [16, 32, 48, 64][i % 4]
    beg, end = [(24, 58), (26, 74), (32, 68), (22, 84)][i // 4]
    wall = np.zeros_like(channel)
    ht = 24.0
    prev = None
    for y in range(beg * 8 // d, end * 8 // d):
        x = np.flatnonzero(channel[y])[-1]
        while x > 0 and channel[y, x]:
            x -= 1
        x -= margin // d
        if prev is not None:
            wall[y, min(prev, x) : max(prev, x) + 1] = True
        wall[y, x] = True
        prev = x
        if y in (beg * 8 // d, end * 8 // d - 1):
            while x >= 0 and z[y, x] < ht:
                wall[y, x] = True
                x -= 1
    wall &= ~channel & (z < ht)
    return np.where(wall, ht, z), wall


if __name__ == "__main__":
    ids = list(range(16))
    b = fast([-1], 0.45)[0]
    a = fast(ids, 0.45, design=setback)
    np.savez(sys.argv[1], base=b, schemes=a)
    for i, v in enumerate(a):
        mask = ~(channel | setback(i)[1])
        print(
            i,
            "dry",
            ((b > 0.1) & (v <= 0.1) & mask).sum() * 64,
            "new",
            ((b <= 0.1) & (v > 0.1) & mask).sum() * 64,
            "deeper",
            ((b > 0.1) & ((v - b) > 0.1) & mask).sum() * 64,
        )
