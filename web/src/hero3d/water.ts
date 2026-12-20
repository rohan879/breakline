/** Water surface maths for the 3D view (WEB §7 "Water"). */

/** Default BLF quantisation step (CONTRACTS §5). */
export const DEFAULT_DEPTH_STEP_M = 0.05;
/** Depth at or above which a water vertex is drawn (BLF zero-quantisation threshold). */
export const DRAW_DEPTH_M = 0.05;
/** Dry vertices sit this far below the DEM, under the terrain. */
export const HIDDEN_DROP_M = 1;
/** Water ramp (WEB §1): 0.05 m → 3 m and deeper. */
export const RAMP_SHALLOW = "#9ecae1";
export const RAMP_DEEP = "#08306b";
export const RAMP_MIN_M = 0.05;
export const RAMP_MAX_M = 3;
/** Water opacity at the ramp ends: shallow water lets the terrain show through. */
export const RAMP_ALPHA_SHALLOW = 0.5;
export const RAMP_ALPHA_DEEP = 0.9;

export interface FrameBlend {
  i0: number;
  i1: number;
  /** Weight of frame i1, in [0, 1]. */
  a: number;
}

/**
 * Frames bracketing sim time `t` (seconds from the window start) for a run
 * whose frame `i` is the state at `times[i]`. Clamps outside the frame range.
 */
export function frameBlend(times: readonly number[], t: number): FrameBlend {
  const n = times.length;
  if (n === 0) {
    throw new Error("run has no frames");
  }
  if (!(t > times[0]!)) {
    return { i0: 0, i1: 0, a: 0 };
  }
  if (t >= times[n - 1]!) {
    return { i0: n - 1, i1: n - 1, a: 0 };
  }
  let lo = 0;
  let hi = n - 1;
  while (hi - lo > 1) {
    const mid = (lo + hi) >> 1;
    if (times[mid]! <= t) {
      lo = mid;
    } else {
      hi = mid;
    }
  }
  const span = times[hi]! - times[lo]!;
  return { i0: lo, i1: hi, a: span > 0 ? (t - times[lo]!) / span : 0 };
}

/** Linear interpolation of two quantised frames into depths in metres. */
export function blendDepths(
  f0: Uint8Array,
  f1: Uint8Array,
  a: number,
  depthStepM: number,
  out: Float32Array,
): Float32Array {
  const w0 = (1 - a) * depthStepM;
  const w1 = a * depthStepM;
  for (let k = 0; k < out.length; k++) {
    out[k] = f0[k]! * w0 + f1[k]! * w1;
  }
  return out;
}

/** Vertex height (m AOD): z + h where h ≥ 0.05 m, else hidden under the terrain. */
export function waterVertexZ(z: number, h: number, hiddenZ: number): number {
  return h >= DRAW_DEPTH_M ? z + h : hiddenZ;
}

/**
 * Height (m AOD) for dry water vertices: 1 m below the lowest of the sim DEM
 * and the render DEM within one sim cell of the vertex. `z − 1` alone pokes
 * through the 2 m terrain where it rises more than 1 m above the 8 m cell
 * (embankments, cuttings).
 */
export function hiddenWaterZ(
  sim: { data: Float32Array; rows: number; cols: number },
  render: { data: Float32Array; rows: number; cols: number },
): Float32Array {
  const ratio = render.cols / sim.cols;
  if (!Number.isInteger(ratio) || render.rows !== sim.rows * ratio) {
    throw new Error("render grid must refine the sim grid by an integer factor");
  }
  const out = new Float32Array(sim.rows * sim.cols);
  for (let r = 0; r < sim.rows; r++) {
    const r0 = Math.max(0, (r - 1) * ratio);
    const r1 = Math.min(render.rows, (r + 2) * ratio);
    for (let c = 0; c < sim.cols; c++) {
      const c0 = Math.max(0, (c - 1) * ratio);
      const c1 = Math.min(render.cols, (c + 2) * ratio);
      let low = sim.data[r * sim.cols + c]!;
      for (let rr = r0; rr < r1; rr++) {
        const base = rr * render.cols;
        for (let cc = c0; cc < c1; cc++) {
          const z = render.data[base + cc]!;
          if (z < low) low = z;
        }
      }
      out[r * sim.cols + c] = low - HIDDEN_DROP_M;
    }
  }
  return out;
}

function hexToRgb(hex: string): [number, number, number] {
  const n = Number.parseInt(hex.slice(1), 16);
  return [((n >> 16) & 255) / 255, ((n >> 8) & 255) / 255, (n & 255) / 255];
}

function rampT(h: number): number {
  return Math.min(Math.max((h - RAMP_MIN_M) / (RAMP_MAX_M - RAMP_MIN_M), 0), 1);
}

/** sRGB ramp colour (components 0–1) for depth `h`, clamped to the ramp ends. */
export function rampColor(h: number): [number, number, number] {
  const t = rampT(h);
  const a = hexToRgb(RAMP_SHALLOW);
  const b = hexToRgb(RAMP_DEEP);
  return [
    a[0] + (b[0] - a[0]) * t,
    a[1] + (b[1] - a[1]) * t,
    a[2] + (b[2] - a[2]) * t,
  ];
}

/** Opacity for depth `h`: shallow water is more transparent, deep water more opaque. */
export function rampAlpha(h: number): number {
  const t = rampT(h);
  return RAMP_ALPHA_SHALLOW + (RAMP_ALPHA_DEEP - RAMP_ALPHA_SHALLOW) * t;
}
