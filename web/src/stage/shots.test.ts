import { describe, expect, it } from "vitest";

import { cubicBezier, EASE_FLIGHT, EASE_FLY, MOTION, shotPose, shotTiming } from "./shots";

describe("motion table", () => {
  it("uses the design language's durations and easings", () => {
    // Design language "Motion choreography": Descend 2400 ms flight, Fly-to 900 ms fly, Tilt-to-plan 1800 ms flight.
    expect(shotTiming("arrival", "flood")).toEqual({ ms: 2400, ease: [0.65, 0, 0.25, 1] });
    expect(shotTiming("flood", "sandbox")).toEqual({ ms: 900, ease: [0.4, 0, 0.2, 1] });
    expect(shotTiming("race", "plan")).toEqual({ ms: 1800, ease: [0.65, 0, 0.25, 1] });
    expect(MOTION.kindle).toBe(320);
  });

  it("evaluates cubic-bezier like CSS", () => {
    expect(cubicBezier(EASE_FLY, 0)).toBe(0);
    expect(cubicBezier(EASE_FLY, 1)).toBe(1);
    // Symmetric curve passes through its midpoint.
    expect(cubicBezier([0.42, 0, 0.58, 1], 0.5)).toBeCloseTo(0.5, 4);
    // flight starts slow
    expect(cubicBezier(EASE_FLIGHT, 0.2)).toBeLessThan(0.1);
  });
});

describe("shotPose", () => {
  it("returns the art-directed Bewdley poses unchanged on Bewdley's extent", () => {
    const p = shotPose("flood", { width: 1408, height: 1280, ground: 21.4 });
    expect(p.position[0]).toBeCloseTo(430);
    expect(p.position[1]).toBeCloseTo(270);
    expect(p.position[2]).toBeCloseTo(360);
    expect(p.target).toEqual([1060, 22, 1100].map((v) => expect.closeTo(v, 6)));
    expect(p.fov).toBe(32);
  });
  it("scales poses to another site's extent and ground", () => {
    const p = shotPose("plan", { width: 2816, height: 1280, ground: 41.4 });
    expect(p.target[0]).toBeCloseTo(1408);
    expect(p.target[1]).toBeCloseTo(41.4 + (0 - 21.4) * 2);
  });
});
