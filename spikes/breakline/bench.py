#!/usr/bin/env python3
import concurrent.futures
import datetime
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import pyproj
import rasterio as rio
import rasterio.features
import shapely
import shapely.geometry

# A single site screening benchmark. Gauge level sets the approximate outlet stage.
# Actual channel bathymetry and site-specific roughness were unavailable.
# This test cannot validate infrastructure designs or downstream safety.
root = Path(__file__).resolve().parent
os.chdir(root)
d = int(os.getenv("DX", "8"))
hours = float(os.getenv("HOURS", "2"))
bed = float(os.getenv("BED", "1.6"))
fric = float(os.getenv("FRIC", "0.035"))
fall = float(os.getenv("FALL", "0.32"))
end = datetime.datetime.fromisoformat(os.getenv("END", "2000-11-02T14:00:00"))
start = end - datetime.timedelta(hours=hours)
datefn = os.getenv("DSET", "nov")
n, m = 1280 // d, 1408 // d
x0, y0 = 377550, 275370
grid = rio.transform.from_origin(x0, y0 + 1280, d, d)
with rio.open("arc.tif") as raster:
    assert (
        raster.crs.to_epsg() == 27700
        and raster.transform == rio.transform.from_origin(377350, 276650, 1, 1)
    )
    arr = (
        raster.read(1)[: n * d, 200 : 200 + m * d]
        .reshape(n, d, m, d)
        .mean((1, 3))
        .astype(float)
    )
assert arr.shape == (n, m) and np.isfinite(arr).all() and arr.min() > 0
channel = arr < 19.0
# Keep the continuous main channel, excluding a small tributary and disconnected low areas.
for y, row in enumerate(channel):
    ix = np.flatnonzero(row)
    if not len(ix):
        raise ValueError("Missing river")
    row[: max(0, int(ix[-1] - 105 / d))] = False
z = arr - channel * bed
outlines = json.loads(Path("floods.json").read_text())
proj = pyproj.Transformer.from_crs(4326, 27700, always_xy=True)


def observed(event):
    gg = [
        shapely.transform(
            shapely.geometry.shape(f["geometry"]), proj.transform, interleaved=False
        )
        for f in outlines["features"]
        if event in f["properties"]["name"]
    ]
    return rio.features.rasterize(gg, out_shape=z.shape, transform=grid).astype(bool)


obs = observed("2000" if datefn == "nov" else "1998")


def read(item):
    a = json.loads(Path(datefn + "-" + item + ".json").read_text())["items"]
    tt = [
        (datetime.datetime.fromisoformat(i["dateTime"]) - start).total_seconds()
        for i in a
        if i["value"] is not None
    ]
    assert min(tt) <= 0 and max(tt) >= hours * 3600
    return np.interp(secs, tt, [i["value"] for i in a if i["value"] is not None])


secs = np.arange(0, hours * 3600 + 900, 900)
q = read("flow-i-900-m3s")
# EA station 2001 reports stage relative to its 17 m datum.
h = read("level-i-900-m") + 17
inlet = np.flatnonzero(channel[0])
outlet = np.flatnonzero(channel[-1])
assert len(inlet) == inlet[-1] - inlet[0] + 1
startdepth = (
    np.maximum(0, (h[0] + (485 - np.arange(n)[:, None] * d) * fall / 795 - z)) * channel
)


def writeasc(fn, a):
    np.savetxt(
        fn,
        a,
        fmt="%.4f",
        header=f"ncols {m}\nnrows {n}\nxllcorner {x0}\nyllcorner {y0}\ncellsize {d}\nNODATA_value -9999",
        comments="",
    )


def scheme(i):
    wall = np.zeros_like(channel)
    if i < 0:
        return z.copy(), wall
    north, south = [(24, 58), (26, 74), (32, 68), (22, 84)][i // 4]
    ht = [22.5, 23.0, 23.5, 24][i % 4]
    # A raster embankment follows the western riverbank with two landward ends.
    prev = None
    for y in range(north * 8 // d, south * 8 // d):
        x = np.flatnonzero(channel[y])[-1]
        while x > 0 and channel[y, x]:
            x -= 1
        if prev is not None:
            wall[y, min(prev, x) : max(prev, x) + 1] = True
        wall[y, x] = True
        if y in (north * 8 // d, south * 8 // d - 1):
            while x > 0 and z[y, x] < ht:
                wall[y, x] = True
                x -= 1
        prev = (
            np.where(wall[y])[0][-1]
            if y == north * 8 // d
            else np.flatnonzero(channel[y])[-1] - sum(channel[y])
        )
    wall &= ~channel & (z < ht)
    return np.where(wall, ht, z), wall


def setup(p, i):
    p.mkdir(exist_ok=True, parents=True)
    dem, _ = scheme(i)
    writeasc(p / "dem.asc", dem)
    writeasc(p / "depth.asc", startdepth)
    (p / "in.bci").write_text(
        f"N {x0 + inlet[0] * d} {x0 + (inlet[-1] + 1) * d} QVAR input\nS {x0 + (outlet[0] - 3) * d} {x0 + min(m, outlet[-1] + 4) * d} HVAR tail\n"
    )
    with open(p / "in.bdy", "w") as f:
        print("# Bewdley", file=f)
        for name, values in [("input", q / (len(inlet) * d)), ("tail", h - fall)]:
            print(name, file=f)
            print(len(secs), "seconds", file=f)
            for a, b in zip(values, secs):
                print(f"{a:.6f} {b:.0f}", file=f)
    (p / "in.par").write_text(
        f"DEMfile dem.asc\nresroot out\nsim_time {hours * 3600:.0f}\ninitial_tstep 2\nmassint 300\nsaveint 9999999\nfpfric {fric}\nbcifile in.bci\nbdyfile in.bdy\nstartfile depth.asc\nacceleration\ncfl 0.45\ntheta 0.9\nmaxdepthonly\n"
    )


def run(p):
    with open(p / "log", "w") as f:
        t = time.perf_counter()
        subprocess.run(
            [root / "build/lisflood", "-v", "in.par"],
            cwd=p,
            stdout=f,
            stderr=subprocess.STDOUT,
            env={**os.environ, "OMP_NUM_THREADS": "1", "OMP_WAIT_POLICY": "PASSIVE"},
            check=True,
        )
        return time.perf_counter() - t


def score(a, obs=obs, mask=~channel):
    return round((a & obs & mask).sum() / ((a | obs) & mask).sum(), 4)


def load(p):
    v = np.loadtxt(p / "out.max", skiprows=6)
    assert np.isfinite(v).all() and np.max(v) < 30
    return v


def batch(label, ids, reps=1):
    paths = [root / label / str(i) for i in ids]
    print(
        label,
        z.shape,
        "Q",
        q.min(),
        q.max(),
        "stage",
        h.min(),
        h.max(),
        "obs m²",
        obs.sum() * d * d,
        "river m²",
        channel.sum() * d * d,
        flush=True,
    )
    for p, i in zip(paths, ids):
        setup(p, i)
    for repeat in range(reps):
        t = time.perf_counter()
        with concurrent.futures.ThreadPoolExecutor(
            max_workers=min(16, len(paths))
        ) as ex:
            times = list(ex.map(run, paths))
        print(
            "batch",
            len(paths),
            "time",
            round(time.perf_counter() - t, 3),
            "slowest",
            round(max(times), 3),
            flush=True,
        )
    for p, i in zip(paths, ids):
        v = load(p)
        wet = v > 0.1
        print(
            i,
            "CSI",
            score(wet),
            "incl river",
            score(wet, mask=np.ones_like(wet)),
            "wet m²",
            ((~channel) & wet).sum() * d * d,
            "peak",
            v.max(),
            "gauge",
            round(np.median((v + z)[485 // d][channel[485 // d]]), 3),
            "wall",
            scheme(i)[1].sum(),
        )


if __name__ == "__main__":
    batch(
        sys.argv[1],
        list(range(16)) if "batch" in sys.argv else [-1],
        int(os.getenv("REPS", "1")),
    )
