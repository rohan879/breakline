"""Kernel parity with the feasibility spike kernel (ENGINE §5, §8).

tests/reference/spike_fast.cpp is the spike kernel with its OpenMP include and
parallel-for directive removed so it builds with Apple clang; it is built here
as libscreen and called on the same arrays as the engine wrapper.
"""

from __future__ import annotations

import ctypes
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from pathlib import Path

import numpy as np
import pytest

from breakline.contracts import Window
from breakline.engine.solver import prepare_inputs, simulate
from breakline.sites.sitepack import load

SPIKE_CPP = Path(__file__).resolve().parents[1] / "reference" / "spike_fast.cpp"
BEWDLEY = load("bewdley")
# Spike bench.py window for Bewdley: 2 h ending 2000-11-02T14:00 (event t=0 is 2000-10-31T22:00).
SPIKE_WINDOW = Window(start_s=136800.0, end_s=144000.0)


@pytest.fixture(scope="module")
def libscreen() -> Iterator[ctypes.CDLL]:
    compiler = shutil.which("c++") or shutil.which("g++") or shutil.which("clang++")
    if compiler is None:
        pytest.skip("no C++ compiler available")
    suffix = ".dylib" if sys.platform == "darwin" else ".so"
    with tempfile.TemporaryDirectory() as td:
        out = Path(td) / f"libscreen{suffix}"
        cmd = [
            compiler,
            "-O3",
            "-ffast-math",
            "-fno-finite-math-only",
            "-shared",
            "-fPIC",
            str(SPIKE_CPP),
            "-o",
            str(out),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode != 0:
            pytest.skip(f"cannot build spike kernel: {proc.stderr}")
        lib = ctypes.CDLL(str(out))
        lib.solve.argtypes = (
            [ctypes.c_int] * 3
            + [ctypes.c_float] * 2
            + [ctypes.c_int, ctypes.c_float]
            + [ctypes.c_int] * 4
            + [ctypes.c_void_p] * 6
        )
        lib.solve.restype = None
        yield lib


def test_bewdley_2h_parity_with_spike(libscreen: ctypes.CDLL) -> None:
    event = BEWDLEY.events["nov2000"].model_copy(update={"screen_window": SPIKE_WINDOW})
    inputs = prepare_inputs(BEWDLEY, event, "screen", n_frames=0)
    rows, cols = inputs.rows, inputs.cols

    # Same boundary ranges as the spike bench (inlet = north channel cells,
    # outlet = south channel cells widened by 3 upstream / 4 downstream).
    inlet = np.flatnonzero(BEWDLEY.channel[0])
    outlet = np.flatnonzero(BEWDLEY.channel[-1])
    in0, in1 = int(inlet[0]), int(inlet[-1]) + 1
    out0, out1 = int(outlet[0]) - 3, int(min(cols, outlet[-1] + 4))
    # Manifest boundaries are inclusive; the spike and the engine ABI take an exclusive end.
    edge_map = {b.kind: (b.start, b.end + 1) for b in BEWDLEY.manifest.boundaries}
    assert edge_map["inflow"] == (in0, in1)
    assert edge_map["stage"] == (out0, out1)

    dem = np.ascontiguousarray(inputs.dem, dtype=np.float32)
    h0 = np.ascontiguousarray(inputs.h0, dtype=np.float32)
    flow = np.ascontiguousarray(inputs.inflow_q, dtype=np.float32)
    head = np.ascontiguousarray(inputs.stage, dtype=np.float32)
    output = np.zeros((1, rows, cols), dtype=np.float32)
    stat = np.zeros((1, 2), dtype=np.float64)

    libscreen.solve(
        1,
        rows,
        cols,
        float(inputs.dx),
        float(inputs.dt),
        inputs.steps,
        float(inputs.manning_n),
        in0,
        in1,
        out0,
        out1,
        dem.ctypes.data,
        h0.ctypes.data,
        flow.ctypes.data,
        head.ctypes.data,
        output.ctypes.data,
        stat.ctypes.data,
    )
    spike = output[0]

    out = simulate(BEWDLEY, event, "screen", n_frames=0)
    assert not out.unstable
    ours = out.max_depth

    wet_spike = spike >= 0.10
    wet_ours = ours >= 0.10
    union = wet_spike | wet_ours
    assert union.any()
    iou = float((wet_spike & wet_ours).sum()) / float(union.sum())
    assert iou >= 0.999, f"max-depth IoU {iou:.6f} < 0.999"
    mae = float(
        np.abs(spike.astype(np.float64) - ours.astype(np.float64))[union].mean()
    )
    assert mae <= 0.01, f"max-depth MAE {mae:.6f} m > 0.01 m"
