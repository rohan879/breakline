"""Tests for the engine C ABI (CONTRACTS §10) through the ctypes loader."""

from __future__ import annotations

import ctypes

from breakline.engine import _lib


def test_struct_layouts_match_contract() -> None:
    # Field order and types are fixed by CONTRACTS §10: bl_params has 11
    # four-byte fields (44 bytes), bl_edge has four int32 plus one float (20).
    assert ctypes.sizeof(_lib.BlParams) == 44
    assert ctypes.sizeof(_lib.BlEdge) == 20

    i32, f32 = ctypes.c_int32, ctypes.c_float
    params_fields = [(name, kind) for name, kind, *_ in _lib.BlParams._fields_]
    assert params_fields == [
        ("rows", i32),
        ("cols", i32),
        ("dx", f32),
        ("dt", f32),
        ("steps", i32),
        ("manning_n", f32),
        ("active_max_z", f32),
        ("max_depth", f32),
        ("n_frames", i32),
        ("frame_every", i32),
        ("n_edges", i32),
    ]
    edge_fields = [(name, kind) for name, kind, *_ in _lib.BlEdge._fields_]
    assert edge_fields == [
        ("edge", i32),
        ("start", i32),
        ("end", i32),
        ("kind", i32),
        ("free_slope", f32),
    ]


def test_loader_declares_function_signatures() -> None:
    lib = _lib.load()

    assert lib.bl_version.argtypes == []
    assert lib.bl_version.restype is ctypes.c_char_p

    argtypes = lib.bl_run.argtypes
    assert argtypes is not None
    assert len(argtypes) == 10
    assert argtypes[0] is ctypes.POINTER(_lib.BlParams)
    assert argtypes[1] is ctypes.POINTER(_lib.BlEdge)
    assert all(t is ctypes.POINTER(ctypes.c_float) for t in argtypes[2:9])
    assert argtypes[9] is ctypes.POINTER(ctypes.c_double)
    assert lib.bl_run.restype is ctypes.c_int32


def test_version_string() -> None:
    lib = _lib.load()

    assert lib.bl_version() == b"breakline-engine 0.0.1"


def test_trivial_call_runs_without_edges_or_frames() -> None:
    lib = _lib.load()

    params = _lib.BlParams(
        rows=1,
        cols=1,
        dx=10.0,
        dt=1.0,
        steps=1,
        manning_n=0.035,
        active_max_z=100.0,
        max_depth=10.0,
        n_frames=0,
        frame_every=1,
        n_edges=0,
    )
    dem = (ctypes.c_float * 1)(5.0)
    h0 = (ctypes.c_float * 1)(0.0)
    inflow_q = (ctypes.c_float * 1)(0.0)
    out_max_h = (ctypes.c_float * 1)(-1.0)
    out_stats = (ctypes.c_double * 4)()

    result = lib.bl_run(
        ctypes.byref(params),
        None,
        dem,
        h0,
        inflow_q,
        None,
        out_max_h,
        None,
        None,
        out_stats,
    )

    assert result == 0
    assert out_max_h[0] == 0.0
    assert out_stats[0] == 0.0
    assert out_stats[1] == 0.0
    assert out_stats[2] == 0.0
    assert out_stats[3] == 0.0
