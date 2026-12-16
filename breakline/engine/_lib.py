"""ctypes loader for the compiled engine shared library."""

from __future__ import annotations

import ctypes
from pathlib import Path

LIB_DIR = Path(__file__).resolve().parent / "_lib"
LIB_NAMES = ("libbreakline_engine.so", "libbreakline_engine.dylib")


class BlParams(ctypes.Structure):
    _fields_ = [
        ("rows", ctypes.c_int32),
        ("cols", ctypes.c_int32),
        ("dx", ctypes.c_float),
        ("dt", ctypes.c_float),
        ("steps", ctypes.c_int32),
        ("manning_n", ctypes.c_float),
        ("active_max_z", ctypes.c_float),
        ("max_depth", ctypes.c_float),
        ("n_frames", ctypes.c_int32),
        ("frame_every", ctypes.c_int32),
        ("n_edges", ctypes.c_int32),
    ]


class BlEdge(ctypes.Structure):
    _fields_ = [
        ("edge", ctypes.c_int32),
        ("start", ctypes.c_int32),
        ("end", ctypes.c_int32),
        ("kind", ctypes.c_int32),
        ("free_slope", ctypes.c_float),
    ]


def find_library(lib_dir: Path = LIB_DIR) -> Path:
    for name in LIB_NAMES:
        path = lib_dir / name
        if path.is_file():
            return path
    expected = " or ".join(str(lib_dir / name) for name in LIB_NAMES)
    raise FileNotFoundError(
        f"engine library not found; build it first (expected {expected})"
    )


def load(lib_dir: Path = LIB_DIR) -> ctypes.CDLL:
    lib = ctypes.CDLL(str(find_library(lib_dir)))

    lib.bl_version.argtypes = []
    lib.bl_version.restype = ctypes.c_char_p

    float_p = ctypes.POINTER(ctypes.c_float)
    lib.bl_run.argtypes = [
        ctypes.POINTER(BlParams),
        ctypes.POINTER(BlEdge),
        float_p,
        float_p,
        float_p,
        float_p,
        float_p,
        float_p,
        float_p,
        ctypes.POINTER(ctypes.c_double),
    ]
    lib.bl_run.restype = ctypes.c_int32

    return lib
