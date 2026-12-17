import { describe, expect, it } from "vitest";

import type { FrameHeader } from "../contracts";
import { buildBlfBytes, gzipBytes } from "./__fixtures__/blfBuilder";
import { decodeBlf } from "./blf";

const header: FrameHeader = {
  rows: 2,
  cols: 3,
  dx: 10,
  x0: 100,
  y_top: 200,
  n_frames: 2,
  frame_times_s: [1800, 3600],
  depth_step_m: 0.05,
};

const frame0 = new Uint8Array([0, 1, 2, 3, 4, 5]);
const frame1 = new Uint8Array([250, 251, 252, 253, 254, 255]);
const max = new Uint8Array([255, 4, 3, 2, 1, 0]);
const footprint = new Uint8Array([0, 1, 0, 1, 1, 0]);

function bytesEqual(actual: Uint8Array, expected: Uint8Array): boolean {
  return (
    actual.length === expected.length &&
    actual.every((value, index) => value === expected[index])
  );
}

describe("decodeBlf", () => {
  it("decodes a gzip-compressed BLF1 buffer built in the test", async () => {
    const raw = buildBlfBytes(header, [frame0, frame1], max, footprint);
    const compressed = await gzipBytes(raw);
    expect(Array.from(compressed.slice(0, 2))).toEqual([0x1f, 0x8b]);

    const decoded = await decodeBlf(compressed);

    expect(decoded.header).toEqual(header);
    expect(decoded.frames).toHaveLength(2);
    expect(bytesEqual(decoded.frames[0]!, frame0)).toBe(true);
    expect(bytesEqual(decoded.frames[1]!, frame1)).toBe(true);
    expect(bytesEqual(decoded.max, max)).toBe(true);
    expect(bytesEqual(decoded.footprint, footprint)).toBe(true);
  });

  it("returns frames, max and footprint as views on one buffer", async () => {
    const raw = buildBlfBytes(header, [frame0, frame1], max, footprint);
    const compressed = await gzipBytes(raw);

    const decoded = await decodeBlf(compressed);

    const buffers = new Set(
      [
        ...decoded.frames,
        decoded.max,
        decoded.footprint,
      ].map((view) => view.buffer),
    );
    expect(buffers.size).toBe(1);
    expect(decoded.frames[0]!.length).toBe(header.rows * header.cols);
    expect(decoded.max.length).toBe(header.rows * header.cols);
    expect(decoded.footprint.length).toBe(header.rows * header.cols);
  });

  it("accepts bytes that are already decompressed", async () => {
    const raw = buildBlfBytes(header, [frame0, frame1], max, footprint);
    expect(Array.from(raw.slice(0, 4))).toEqual([0x42, 0x4c, 0x46, 0x31]);

    const decoded = await decodeBlf(raw);

    expect(decoded.header).toEqual(header);
    expect(bytesEqual(decoded.frames[1]!, frame1)).toBe(true);
    expect(bytesEqual(decoded.footprint, footprint)).toBe(true);
  });

  it("rejects a buffer without the BLF1 magic", async () => {
    const raw = buildBlfBytes(header, [frame0, frame1], max, footprint);
    raw[3] = 0x32; // "BLF2"
    await expect(decodeBlf(raw)).rejects.toThrow(/BLF1/);
  });

  it("rejects a truncated file", async () => {
    const raw = buildBlfBytes(header, [frame0, frame1], max, footprint);
    await expect(decodeBlf(raw.slice(0, raw.length - 1))).rejects.toThrow(
      /length mismatch/,
    );
  });
});
