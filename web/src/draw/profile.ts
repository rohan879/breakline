import type { XY } from "../stage/types";
import { cellsAlong, type Grid } from "./geometry";

/** WEB §4.7: the default crest is the do-nothing peak along the line + 0.5 m. */
export const DEFAULT_FREEBOARD_M = 0.5;
export const FREEBOARD_MIN_M = -1;
export const FREEBOARD_MAX_M = 2;

export interface ProfileSample {
  along: number;
  ground: number;
  /** Do-nothing peak water level (ground + h_max); equals ground where it stayed dry. */
  peak: number;
}

export interface LineProfile {
  samples: ProfileSample[];
  /**
   * max(h_max + z) over the cells water reached: the peak water level the
   * crest is measured against. Dry cells carry no water level, so a line tied
   * into high ground is not measured against the hilltop. If water reached
   * none of the line, the highest ground stands in (`dry`).
   */
  peakMax: number;
  /** Lowest peak level among the cells that got wet (null if the line stayed dry). */
  wetPeakMin: number | null;
  dry: boolean;
  groundMin: number;
  lengthM: number;
}

/**
 * Ground and do-nothing peak water along a line, from the sim DEM and the
 * b-nothing max-depth layer on the same grid.
 */
export function lineProfile(
  grid: Grid,
  dem: Float32Array,
  hMax: Float32Array,
  coords: readonly XY[],
): LineProfile | null {
  const hits = cellsAlong(grid, coords);
  if (hits.length === 0) return null;
  const samples = hits.map(({ cell, along }) => {
    const ground = dem[cell]!;
    return { along, ground, peak: ground + hMax[cell]! };
  });
  let wetPeakMax = -Infinity;
  let groundMax = -Infinity;
  let wetPeakMin: number | null = null;
  let groundMin = Infinity;
  hits.forEach(({ cell }, i) => {
    const s = samples[i]!;
    groundMin = Math.min(groundMin, s.ground);
    groundMax = Math.max(groundMax, s.ground);
    if (hMax[cell]! > 0) {
      wetPeakMax = Math.max(wetPeakMax, s.peak);
      wetPeakMin = wetPeakMin === null ? s.peak : Math.min(wetPeakMin, s.peak);
    }
  });
  const dry = wetPeakMin === null;
  const peakMax = dry ? groundMax : wetPeakMax;
  let lengthM = 0;
  for (let i = 1; i < coords.length; i++) {
    lengthM += Math.hypot(coords[i]![0] - coords[i - 1]![0], coords[i]![1] - coords[i - 1]![1]);
  }
  return { samples, peakMax, wetPeakMin, dry, groundMin, lengthM };
}

/** Crest in m AOD, rounded to the centimetre, for a freeboard above the line's peak. */
export function crestFor(peakMax: number, freeboardM: number): number {
  return Math.round((peakMax + freeboardM) * 100) / 100;
}

/** Below the peak: the crest would be overtopped by the recorded flood (shown in coral). */
export function isBelowPeak(freeboardM: number): boolean {
  return freeboardM < 0;
}

/** "0.4 m above the peak here" / "0.2 m below the peak here". */
export function freeboardText(freeboardM: number): { value: string; relation: string } {
  const value = Math.abs(freeboardM).toFixed(1);
  if (Number(value) === 0) return { value: "0.0", relation: "level with the peak here" };
  return { value, relation: freeboardM < 0 ? "below the peak here" : "above the peak here" };
}
