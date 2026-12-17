"""Frame file codec (CONTRACTS §5, ENGINE §3)."""

from __future__ import annotations

import gzip
import struct

import numpy as np

from breakline.contracts import FrameHeader
from breakline.engine.solver import RunOutput

MAGIC = b"BLF1"
GZIP_MAGIC = b"\x1f\x8b"


def quantise(depth: np.ndarray, step: float = 0.05) -> np.ndarray:
    """Quantise depths to u8: 0 below one step, 255 saturated (CONTRACTS §5)."""
    d = np.asarray(depth, dtype=np.float64)
    q = np.floor(d / step + 0.5)
    q = np.where(np.isnan(d) | (d < step), 0.0, q)
    return np.clip(q, 0.0, 255.0).astype(np.uint8)


def encode(out: RunOutput, footprint: np.ndarray, header: FrameHeader) -> bytes:
    """Serialise a run to a gzip-compressed BLF1 file (CONTRACTS §5)."""
    frames = np.asarray(out.frames)
    fp = np.asarray(footprint)
    rows, cols, n_frames = header.rows, header.cols, header.n_frames
    if rows <= 0 or cols <= 0 or n_frames < 0:
        raise ValueError("header rows, cols and n_frames must be non-negative")
    if header.depth_step_m <= 0:
        raise ValueError("header depth_step_m must be positive")
    if frames.shape != (n_frames, rows, cols):
        raise ValueError(
            f"frames shape {frames.shape} does not match header {(n_frames, rows, cols)}"
        )
    if np.asarray(out.max_depth).shape != (rows, cols):
        raise ValueError(
            f"max_depth shape {np.asarray(out.max_depth).shape} "
            f"does not match header {(rows, cols)}"
        )
    if fp.shape != (rows, cols):
        raise ValueError(
            f"footprint shape {fp.shape} does not match header {(rows, cols)}"
        )
    if len(header.frame_times_s) != n_frames:
        raise ValueError("header frame_times_s length does not match n_frames")

    header_bytes = header.model_dump_json().encode("utf-8")
    payload = b"".join(
        (
            MAGIC,
            struct.pack("<I", len(header_bytes)),
            header_bytes,
            quantise(frames, header.depth_step_m).tobytes(),
            quantise(out.max_depth, header.depth_step_m).tobytes(),
            (fp != 0).astype(np.uint8).tobytes(),
        )
    )
    return gzip.compress(payload, mtime=0)


def decode(data: bytes) -> tuple[FrameHeader, np.ndarray, np.ndarray, np.ndarray]:
    """Parse a BLF1 file, gzip-compressed or already decompressed (CONTRACTS §5)."""
    raw = bytes(data)
    if raw[:2] == GZIP_MAGIC:
        raw = gzip.decompress(raw)
    if len(raw) < 8 or raw[:4] != MAGIC:
        raise ValueError("not a BLF1 file")
    (header_len,) = struct.unpack_from("<I", raw, 4)
    header_end = 8 + header_len
    if header_end > len(raw):
        raise ValueError("truncated BLF1 header")
    header = FrameHeader.model_validate_json(raw[8:header_end].decode("utf-8"))
    rows, cols, n_frames = header.rows, header.cols, header.n_frames
    if rows <= 0 or cols <= 0 or n_frames < 0:
        raise ValueError("header rows, cols and n_frames must be non-negative")
    cells = rows * cols
    expected = header_end + (n_frames + 2) * cells
    if len(raw) != expected:
        raise ValueError(f"BLF1 payload is {len(raw)} bytes; header implies {expected}")

    def take(offset: int, shape: tuple[int, ...]) -> np.ndarray:
        arr = np.frombuffer(
            raw, dtype=np.uint8, count=int(np.prod(shape)), offset=offset
        )
        return arr.reshape(shape).copy()

    frames = take(header_end, (n_frames, rows, cols))
    max_depth = take(header_end + n_frames * cells, (rows, cols))
    footprint = take(header_end + (n_frames + 1) * cells, (rows, cols))
    return header, frames, max_depth, footprint
