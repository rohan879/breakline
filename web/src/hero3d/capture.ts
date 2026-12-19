/** Capture mode (`?capture=1`, WEB §7): a scripted 20 s camera path. */

export const CAPTURE_DURATION_S = 20;

/** Event time for capture second `elapsedS`: window start → end over 20 s, then held. */
export function captureTime(
  elapsedS: number,
  start: number,
  end: number,
): number {
  const f = Math.min(Math.max(elapsedS / CAPTURE_DURATION_S, 0), 1);
  return start + (end - start) * f;
}

export type Vec3 = [number, number, number];

/**
 * Four camera keyframes in scene coordinates (x east, y up, z south),
 * circling in over `focus` (the town) from the south-east to the west, ending
 * low over the town and the river crossing. `extent` is the scene half-width.
 */
export function captureKeyframes(focus: Vec3, extent: number): Vec3[] {
  const [fx, fy, fz] = focus;
  return [
    [fx + 1.1 * extent, fy + 0.9 * extent, fz + 1.1 * extent],
    [fx + 0.2 * extent, fy + 0.55 * extent, fz + 0.9 * extent],
    [fx - 0.45 * extent, fy + 0.3 * extent, fz + 0.35 * extent],
    [fx - 0.5 * extent, fy + 0.22 * extent, fz - 0.2 * extent],
  ];
}
