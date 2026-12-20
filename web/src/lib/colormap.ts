/**
 * 256-entry RGBA water depth colormap (WEB §1, §4.1).
 *
 * Entry `q` is the quantised depth from the BLF frame (`d = q * 0.05 m`).
 * `q = 0` is transparent; the ramp runs from #9ecae1 at 0.05 m to #08306b at
 * 3 m and above, interpolated linearly in sRGB.
 */

export const COLORMAP_ENTRIES = 256;
export const DEPTH_STEP_M = 0.05;
export const WATER_RAMP_MIN_M = 0.05;
export const WATER_RAMP_MAX_M = 3.0;
export const WATER_LOW_RGB: readonly [number, number, number] = [
  0x9e, 0xca, 0xe1,
];
export const WATER_HIGH_RGB: readonly [number, number, number] = [
  0x08, 0x30, 0x6b,
];
export const DEFENCE_RGB: readonly [number, number, number] = [
  0xf0, 0x88, 0x3e,
];

function clamp(value: number, low: number, high: number): number {
  return Math.min(high, Math.max(low, value));
}

export function waterColour(q: number): [number, number, number, number] {
  if (q <= 0) {
    return [0, 0, 0, 0];
  }
  const depth = clamp(q, 0, COLORMAP_ENTRIES - 1) * DEPTH_STEP_M;
  const t = clamp(
    (depth - WATER_RAMP_MIN_M) / (WATER_RAMP_MAX_M - WATER_RAMP_MIN_M),
    0,
    1,
  );
  return [
    Math.round(WATER_LOW_RGB[0] + (WATER_HIGH_RGB[0] - WATER_LOW_RGB[0]) * t),
    Math.round(WATER_LOW_RGB[1] + (WATER_HIGH_RGB[1] - WATER_LOW_RGB[1]) * t),
    Math.round(WATER_LOW_RGB[2] + (WATER_HIGH_RGB[2] - WATER_LOW_RGB[2]) * t),
    255,
  ];
}

export function buildColormap(): Uint8ClampedArray {
  const out = new Uint8ClampedArray(COLORMAP_ENTRIES * 4);
  for (let q = 0; q < COLORMAP_ENTRIES; q++) {
    out.set(waterColour(q), q * 4);
  }
  return out;
}

export const COLORMAP: Uint8ClampedArray = buildColormap();

/** Expand a quantised depth frame (one byte per cell) to RGBA pixels. */
export function applyColormap(
  quantised: Uint8Array,
  out: Uint8ClampedArray = new Uint8ClampedArray(quantised.length * 4),
): Uint8ClampedArray {
  for (let i = 0; i < quantised.length; i++) {
    const q = quantised[i]!;
    const offset = q * 4;
    const dest = i * 4;
    out[dest] = COLORMAP[offset]!;
    out[dest + 1] = COLORMAP[offset + 1]!;
    out[dest + 2] = COLORMAP[offset + 2]!;
    out[dest + 3] = COLORMAP[offset + 3]!;
  }
  return out;
}

/** Expand a 0/1 mask (e.g. the scheme footprint) to RGBA pixels. */
export function maskToRgba(
  mask: Uint8Array,
  rgb: readonly [number, number, number],
  out: Uint8ClampedArray = new Uint8ClampedArray(mask.length * 4),
): Uint8ClampedArray {
  for (let i = 0; i < mask.length; i++) {
    const dest = i * 4;
    if (mask[i] !== 0) {
      out[dest] = rgb[0];
      out[dest + 1] = rgb[1];
      out[dest + 2] = rgb[2];
      out[dest + 3] = 255;
    } else {
      out[dest] = 0;
      out[dest + 1] = 0;
      out[dest + 2] = 0;
      out[dest + 3] = 0;
    }
  }
  return out;
}
