import { useEffect, useState } from "react";

import type { Stage, XY } from "../stage/types";
import type { Grid } from "./geometry";

/** Re-render after every stage frame, so anchored overlays follow the camera. */
export function useStageFrame(stage: Stage | null): number {
  const [tick, setTick] = useState(0);
  useEffect(() => {
    if (!stage) return;
    let pending = false;
    return stage.subscribe(() => {
      if (pending) return;
      pending = true;
      requestAnimationFrame(() => {
        pending = false;
        setTick((t) => (t + 1) % 1_000_000);
      });
    });
  }, [stage]);
  return tick;
}

export function prefersReducedMotion(): boolean {
  return typeof window !== "undefined" && window.matchMedia?.("(prefers-reduced-motion: reduce)").matches === true;
}

/**
 * A camera pose looking at `xy` from the sandbox shot's direction, in the
 * stage's local metres (x east of x0, y = m AOD, z south of y_top).
 */
export function focusPose(
  grid: Grid,
  dem: Float32Array,
  xy: XY,
  rangeM = 320,
): { position: [number, number, number]; target: [number, number, number] } {
  const col = Math.min(grid.cols - 1, Math.max(0, Math.floor((xy[0] - grid.x0) / grid.dx)));
  const row = Math.min(grid.rows - 1, Math.max(0, Math.floor((grid.y_top - xy[1]) / grid.dx)));
  const ground = dem[row * grid.cols + col] ?? 0;
  const target: [number, number, number] = [xy[0] - grid.x0, ground, grid.y_top - xy[1]];
  // Same bearing as the art-directed sandbox shot: from the north-west, ~25° down.
  const dir = [-0.62, 0.42, -0.66];
  const norm = Math.hypot(dir[0]!, dir[1]!, dir[2]!);
  return {
    position: [
      target[0] + (dir[0]! / norm) * rangeM,
      target[1] + (dir[1]! / norm) * rangeM,
      target[2] + (dir[2]! / norm) * rangeM,
    ],
    target,
  };
}

/** Is a projected point on screen (with a margin for the glass around the edges)? */
export function onScreen(p: { x: number; y: number; visible: boolean }, margin = 40): boolean {
  return p.visible && p.x >= margin && p.y >= margin && p.x <= window.innerWidth - margin && p.y <= window.innerHeight - margin;
}
