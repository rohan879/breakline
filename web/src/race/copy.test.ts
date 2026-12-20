import { describe, expect, it } from "vitest";

import { raceNote, sideResult } from "./copy";
import type { RaceSummary } from "./model";

describe("race note (WEB §4.5)", () => {
  it("names the target, what it protects and why no speed multiple shows", () => {
    const summary: RaceSummary = { target: -0.0901, a: { reachedT: 29.4, endT: 54.2 }, b: { reachedT: null, endT: 53.7 } };
    expect(raceNote(summary, "Ultra-fast", "Standard", true, false, 0)).toBe(
      "Target −0.09 is the best feasible score either model found, and it protects 0 properties. No speed multiple: Standard never reached it.",
    );
  });

  it("shows a multiple only for two unequal positive times", () => {
    const both: RaceSummary = { target: 1, a: { reachedT: 10, endT: 50 }, b: { reachedT: 32, endT: 50 } };
    expect(raceNote(both, "Ultra-fast", "Standard", true, true, 3)).toBe(
      "Target 1.00 is the lower of the two models' best feasible scores, and it protects 3 properties. Ultra-fast reached it 3.2× sooner (10.0 s vs 32.0 s).",
    );
    const equal: RaceSummary = { target: 1, a: { reachedT: 10, endT: 50 }, b: { reachedT: 10, endT: 50 } };
    expect(raceNote(equal, "A", "B", true, true, null)).toContain("no speed multiple");
  });

  it("has no target without a feasible run", () => {
    const none: RaceSummary = { target: null, a: { reachedT: null, endT: 50 }, b: { reachedT: null, endT: 50 } };
    expect(raceNote(none, "A", "B", false, false, null)).toBe(
      "Neither model found a feasible line, so there is no target to race to.",
    );
  });
});

describe("side result on the shared clock", () => {
  const clock = { reachedT: 29.4, endT: 54.2 };
  it("reveals the time to target only once the clock passes it", () => {
    expect(sideResult(clock, 10, true, 0)).toEqual({ figure: "10.0 s", caption: "searching", state: "running" });
    expect(sideResult(clock, 30, true, 0)).toEqual({ figure: "29.4 s", caption: "reached the target", state: "reached" });
  });

  it("reads not reached after the session ends", () => {
    expect(sideResult({ reachedT: null, endT: 53.7 }, 60, false, 0)).toEqual({
      figure: "not reached",
      caption: "no feasible run",
      state: "not_reached",
    });
    expect(sideResult({ reachedT: null, endT: 53.7 }, 60, true, 0).caption).toBe("did not reach the target");
  });
});
