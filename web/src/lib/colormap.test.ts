import { describe, expect, it } from "vitest";

import {
  COLORMAP,
  COLORMAP_ENTRIES,
  DEFENCE_RGB,
  applyColormap,
  applyDifferenceMap,
  differenceColour,
  maskToRgba,
} from "./colormap";

function entry(q: number): number[] {
  return Array.from(COLORMAP.slice(q * 4, q * 4 + 4));
}

describe("water colormap", () => {
  it("has 256 RGBA entries and q = 0 is transparent", () => {
    expect(COLORMAP_ENTRIES).toBe(256);
    expect(COLORMAP).toHaveLength(256 * 4);
    expect(entry(0)).toEqual([0, 0, 0, 0]);
  });

  it("maps 0.05 m to #9ecae1 and 3 m and above to #08306b (WEB §1, §4.1)", () => {
    // q = 1 -> d = 0.05 m; q = 60 -> d = 3.0 m; q = 255 -> >= 12.75 m.
    expect(entry(1)).toEqual([0x9e, 0xca, 0xe1, 255]);
    expect(entry(60)).toEqual([0x08, 0x30, 0x6b, 255]);
    expect(entry(61)).toEqual([0x08, 0x30, 0x6b, 255]);
    expect(entry(255)).toEqual([0x08, 0x30, 0x6b, 255]);
    for (let q = 1; q < COLORMAP_ENTRIES; q++) {
      expect(COLORMAP[q * 4 + 3]).toBe(255);
    }
  });

  it("interpolates linearly between 0.05 m and 3 m", () => {
    // q = 30 -> d = 1.5 m -> t = (1.5 - 0.05) / (3.0 - 0.05).
    const t = (1.5 - 0.05) / (3.0 - 0.05);
    const expected = [0x9e, 0xca, 0xe1].map((low, index) =>
      Math.round(low + ([0x08, 0x30, 0x6b][index]! - low) * t),
    );
    expect(entry(30)).toEqual([...expected, 255]);
  });

  it("darkens monotonically along the ramp", () => {
    for (let q = 1; q < 60; q++) {
      for (let channel = 0; channel < 3; channel++) {
        expect(COLORMAP[(q + 1) * 4 + channel]!).toBeLessThanOrEqual(
          COLORMAP[q * 4 + channel]!,
        );
      }
    }
  });
});

describe("applyColormap", () => {
  it("turns quantised depths into RGBA pixels via the 256-entry table", () => {
    const out = applyColormap(new Uint8Array([0, 1, 30, 60, 255]));
    expect(out).toHaveLength(5 * 4);
    expect(Array.from(out.slice(0, 4))).toEqual(entry(0));
    expect(Array.from(out.slice(4, 8))).toEqual(entry(1));
    expect(Array.from(out.slice(8, 12))).toEqual(entry(30));
    expect(Array.from(out.slice(12, 16))).toEqual(entry(60));
    expect(Array.from(out.slice(16, 20))).toEqual(entry(255));
  });

  it("writes into a caller-provided buffer", () => {
    const out = new Uint8ClampedArray(8);
    const result = applyColormap(new Uint8Array([0, 60]), out);
    expect(result).toBe(out);
    expect(Array.from(out.slice(4, 8))).toEqual(entry(60));
  });
});

describe("difference map (WEB §4.2)", () => {
  it("is transparent for no change, green for drier and red for wetter within ±1 m", () => {
    expect(differenceColour(0)).toEqual([0, 0, 0, 0]);
    // −0.5 m: drier, half of the ±1 m range -> half alpha of protected green.
    expect(differenceColour(-0.5)).toEqual([0x3f, 0xb9, 0x50, 128]);
    // +1 m: wetter, full range -> full alpha of flooded red.
    expect(differenceColour(1)).toEqual([0xf8, 0x51, 0x49, 255]);
    // Values beyond ±1 m clamp to the full-range colour.
    expect(differenceColour(2.5)).toEqual([0xf8, 0x51, 0x49, 255]);
    expect(differenceColour(-2.5)).toEqual([0x3f, 0xb9, 0x50, 255]);
  });

  it("computes h − h_base per cell from the quantised max layers", () => {
    // Max layers are quantised at 0.05 m: (q − q_base) × 0.05.
    const runMax = new Uint8Array([10, 10, 0, 40]);
    const baseMax = new Uint8Array([10, 0, 4, 0]);
    const out = applyDifferenceMap(runMax, baseMax);
    expect(Array.from(out.slice(0, 4))).toEqual([0, 0, 0, 0]);
    // +0.5 m wetter.
    expect(Array.from(out.slice(4, 8))).toEqual([0xf8, 0x51, 0x49, 128]);
    // −0.2 m drier.
    expect(Array.from(out.slice(8, 12))).toEqual([0x3f, 0xb9, 0x50, 51]);
    // +2.0 m wetter clamps at the ±1 m end of the range.
    expect(Array.from(out.slice(12, 16))).toEqual([0xf8, 0x51, 0x49, 255]);
  });
});

describe("maskToRgba", () => {
  it("draws scheme footprint cells in defence orange and leaves others transparent", () => {
    const out = maskToRgba(new Uint8Array([0, 1, 0, 2]), DEFENCE_RGB);
    expect(out).toHaveLength(4 * 4);
    expect(Array.from(out.slice(0, 4))).toEqual([0, 0, 0, 0]);
    expect(Array.from(out.slice(4, 8))).toEqual([0xf0, 0x88, 0x3e, 255]);
    expect(Array.from(out.slice(8, 12))).toEqual([0, 0, 0, 0]);
    expect(Array.from(out.slice(12, 16))).toEqual([0xf0, 0x88, 0x3e, 255]);
  });
});
