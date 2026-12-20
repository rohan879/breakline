import type { ShotName } from "./types";

/**
 * Camera poses in stage-local metres: x east of grid x0, y = m AOD, z south of
 * grid y_top. Art-directed on Bewdley (1408 × 1280 m); other sites scale them
 * to their own extent and ground level.
 */
export interface Pose {
  position: [number, number, number];
  target: [number, number, number];
  fov: number;
}

const REF_W = 1408;
const REF_H = 1280;
/** Bewdley's 10th-percentile sim-DEM height; `site.ground` is the same statistic. */
const REF_GROUND = 21.4;

const BEWDLEY: Record<ShotName, Pose> = {
  arrival: { position: [1520, 190, 1560], target: [640, 40, 470], fov: 30 },
  flood: { position: [430, 270, 360], target: [1060, 22, 1100], fov: 32 },
  sandbox: { position: [700, 230, 700], target: [1120, 22, 1180], fov: 32 },
  search: { position: [430, 560, 380], target: [1060, 22, 1120], fov: 30 },
  race: { position: [700, 760, 420], target: [1060, 22, 1120], fov: 30 },
  plan: { position: [704, 2250, 690], target: [704, 0, 640], fov: 30 },
};

/** Motion table durations (ms). */
export const MOTION = {
  descend: 2400,
  fly: 900,
  tiltToPlan: 1800,
  kindle: 320,
  dim: 320,
} as const;

export const EASE_FLIGHT: [number, number, number, number] = [0.65, 0, 0.25, 1];
export const EASE_FLY: [number, number, number, number] = [0.4, 0, 0.2, 1];

export function shotPose(
  shot: ShotName,
  site: { width: number; height: number; ground: number },
): Pose {
  const p = BEWDLEY[shot];
  const sx = site.width / REF_W;
  const sz = site.height / REF_H;
  const s = Math.max(sx, sz);
  const map = ([x, y, z]: [number, number, number]): [number, number, number] => [
    x * sx,
    site.ground + (y - REF_GROUND) * s,
    z * sz,
  ];
  return { position: map(p.position), target: map(p.target), fov: p.fov };
}

/** Duration and easing for a move to `shot` from `from` (motion table). */
export function shotTiming(
  from: ShotName | null,
  to: ShotName | null,
): { ms: number; ease: [number, number, number, number] } {
  if (from === "arrival" && to !== "arrival" && to !== null) {
    return { ms: MOTION.descend, ease: EASE_FLIGHT };
  }
  if (to === "plan" || from === "plan") return { ms: MOTION.tiltToPlan, ease: EASE_FLIGHT };
  return { ms: MOTION.fly, ease: EASE_FLY };
}

/** CSS cubic-bezier(x1, y1, x2, y2) evaluated at progress `t` (Newton + bisection on x). */
export function cubicBezier([x1, y1, x2, y2]: [number, number, number, number], t: number): number {
  if (t <= 0) return 0;
  if (t >= 1) return 1;
  const bx = (u: number) => 3 * x1 * u * (1 - u) ** 2 + 3 * x2 * u * u * (1 - u) + u ** 3;
  const by = (u: number) => 3 * y1 * u * (1 - u) ** 2 + 3 * y2 * u * u * (1 - u) + u ** 3;
  let lo = 0;
  let hi = 1;
  let u = t;
  for (let i = 0; i < 30; i++) {
    const x = bx(u);
    if (Math.abs(x - t) < 1e-6) break;
    if (x < t) lo = u;
    else hi = u;
    u = (lo + hi) / 2;
  }
  return by(u);
}
