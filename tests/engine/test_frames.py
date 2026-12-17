"""Tests for the frame codec and golden vector (CONTRACTS §5, ENGINE §3)."""

from __future__ import annotations

import gzip
import json
import struct
from pathlib import Path

import numpy as np
import pytest

from breakline.contracts import FrameHeader
from breakline.engine.frames import decode, encode, quantise
from breakline.engine.solver import RunOutput

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "frames"
SAMPLE = FIXTURES / "sample.blf.gz"
EXPECTED = FIXTURES / "sample.expected.json"


def _load_expected() -> dict:
    return json.loads(EXPECTED.read_text(encoding="utf-8"))


def test_quantisation_matches_contract() -> None:
    # Values fixed by CONTRACTS §5: q = 0 if d < 0.05 else min(255, floor(d/0.05+0.5)).
    depths = np.array(
        [-0.5, 0.0, 0.049, 0.05, 0.074, 0.075, 0.1, 12.7, 12.75, 20.0, np.nan],
        dtype=np.float32,
    )
    assert quantise(depths).tolist() == [0, 0, 0, 1, 1, 2, 2, 254, 255, 255, 0]


def test_binary_layout_matches_contract() -> None:
    raw = SAMPLE.read_bytes()
    assert raw[:2] == b"\x1f\x8b"  # gzip-compressed
    payload = gzip.decompress(raw)
    assert payload[:4] == b"BLF1"
    (header_len,) = struct.unpack_from("<I", payload, 4)
    header = FrameHeader.model_validate_json(payload[8 : 8 + header_len].decode())
    cells = header.rows * header.cols
    assert len(payload) == 8 + header_len + (header.n_frames + 2) * cells


def test_golden_vector_matches_expected() -> None:
    expected = _load_expected()
    header, frames, max_u8, footprint_u8 = decode(SAMPLE.read_bytes())

    assert header.model_dump() == expected["header"]
    assert frames.dtype == np.uint8
    assert max_u8.dtype == np.uint8
    assert footprint_u8.dtype == np.uint8
    assert frames.shape == (
        expected["header"]["n_frames"],
        expected["header"]["rows"],
        expected["header"]["cols"],
    )
    assert [int(f.sum()) for f in frames] == expected["frame_sums"]
    assert int(max_u8.sum()) == expected["max_depth_sum"]
    assert int(footprint_u8.sum()) == expected["footprint_sum"]
    for s in expected["samples"]:
        assert int(frames[s["frame"], s["row"], s["col"]]) == s["value"]


def test_decode_accepts_decompressed_bytes() -> None:
    expected = _load_expected()
    raw = gzip.decompress(SAMPLE.read_bytes())
    header, frames, max_u8, footprint_u8 = decode(raw)
    assert header.model_dump() == expected["header"]
    assert [int(f.sum()) for f in frames] == expected["frame_sums"]
    assert int(max_u8.sum()) == expected["max_depth_sum"]
    assert int(footprint_u8.sum()) == expected["footprint_sum"]


def test_round_trip_encode_decode() -> None:
    rng = np.random.default_rng(0)
    rows, cols, n_frames = 4, 5, 3
    depths = rng.uniform(0.0, 13.0, size=(n_frames, rows, cols)).astype(np.float32)
    depths[0, 0, 0] = 0.0
    max_depth = depths.max(axis=0)
    footprint = np.zeros((rows, cols), dtype=np.uint8)
    footprint[1, 2] = 1
    footprint[3, 4] = 1
    out = RunOutput(
        max_depth=max_depth,
        frames=depths,
        frame_times_s=[600.0, 1200.0, 1800.0],
        outflow_m3s=np.zeros(n_frames, dtype=np.float32),
        down_stage_max_m=0.0,
        mass_error_pct=0.0,
        unstable=False,
        wall_s=0.0,
    )
    header = FrameHeader(
        rows=rows,
        cols=cols,
        dx=8.0,
        x0=0.0,
        y_top=32.0,
        n_frames=n_frames,
        frame_times_s=[600.0, 1200.0, 1800.0],
    )

    data = encode(out, footprint, header)
    assert data[:2] == b"\x1f\x8b"
    got_header, frames, got_max, got_fp = decode(data)

    assert got_header == header
    np.testing.assert_array_equal(frames, quantise(depths))
    np.testing.assert_array_equal(got_max, quantise(max_depth))
    np.testing.assert_array_equal(got_fp, footprint)


def test_encode_rejects_shape_mismatch() -> None:
    header = FrameHeader(
        rows=2, cols=2, dx=1.0, x0=0.0, y_top=2.0, n_frames=1, frame_times_s=[1.0]
    )
    frames = np.zeros((1, 2, 2), dtype=np.float32)
    out = RunOutput(
        max_depth=frames[0],
        frames=frames,
        frame_times_s=[1.0],
        outflow_m3s=np.zeros(1, dtype=np.float32),
        down_stage_max_m=0.0,
        mass_error_pct=0.0,
        unstable=False,
        wall_s=0.0,
    )
    with pytest.raises(ValueError):
        encode(out, np.zeros((2, 3), dtype=np.uint8), header)


def test_decode_rejects_bad_input() -> None:
    with pytest.raises(ValueError):
        decode(b"XXXX" + b"\x00" * 16)
    payload = gzip.decompress(SAMPLE.read_bytes())
    with pytest.raises(ValueError):
        decode(payload[:-1])
