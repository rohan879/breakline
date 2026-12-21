import { describe, expect, it } from "vitest";

import { initialSessionView, type SessionView } from "../lib/reducer";
import { llmNote, raceNote, sideResult } from "./copy";
import type { RaceSummary } from "./model";

function withLlmS(llmS: number | undefined): SessionView {
  const view = initialSessionView();
  if (llmS === undefined) return view;
  return {
    ...view,
    totals: { runs: 1, rounds: 1, llm_calls: 1, llm_s: llmS, sim_s: 1, tokens_in: 0, tokens_out: 0, cost_usd: {} },
  };
}

describe("race model-wait line (WEB §4.5)", () => {
  it("names each arm's time waiting on the model from session.completed totals", () => {
    expect(llmNote(withLlmS(13.513), withLlmS(24.201), "Ultra-fast", "Standard")).toBe(
      "Ultra-fast spent 13.5 s waiting on the model, Standard 24.2 s.",
    );
  });

  it("is omitted until both recordings have completed totals", () => {
    expect(llmNote(withLlmS(13.5), withLlmS(undefined), "Ultra-fast", "Standard")).toBeNull();
    expect(llmNote(null, withLlmS(24.2), "Ultra-fast", "Standard")).toBeNull();
  });
});

describe("race note (WEB §4.5)", () => {
  it("says in plain words what the target protects and who reached it", () => {
    const summary: RaceSummary = { target: -0.0901, a: { reachedT: 29.4, endT: 54.2 }, b: { reachedT: null, endT: 53.7 } };
    const note = raceNote(summary, "Ultra-fast", "Standard", true, false, 0);
    expect(note).toBe(
      "The only defence either model found that meets the brief protects no properties. Ultra-fast found it at 29.4 s; Standard never did.",
    );
    // The score belongs on the chart axis, not in the sentence.
    expect(note).not.toContain("0.09");
  });

  it("counts properties and swaps the names when the second side found it", () => {
    const summary: RaceSummary = { target: 1, a: { reachedT: null, endT: 50 }, b: { reachedT: 12, endT: 50 } };
    expect(raceNote(summary, "Ultra-fast", "Standard", false, true, 1)).toBe(
      "The only defence either model found that meets the brief protects 1 property. Standard found it at 12.0 s; Ultra-fast never did.",
    );
  });

  it("calls the target the weaker of both bests, and shows a multiple only for two unequal positive times", () => {
    const both: RaceSummary = { target: 1, a: { reachedT: 10, endT: 50 }, b: { reachedT: 32, endT: 50 } };
    expect(raceNote(both, "Ultra-fast", "Standard", true, true, 3)).toBe(
      "Both models found defences that meet the brief; the target is the weaker of their best, so both can reach it, and it protects 3 properties. Ultra-fast reached it at 10.0 s; Standard at 32.0 s. Ultra-fast got there 3.2× sooner.",
    );
    const equal: RaceSummary = { target: 1, a: { reachedT: 10, endT: 50 }, b: { reachedT: 10, endT: 50 } };
    expect(raceNote(equal, "A", "B", true, true, null)).toBe(
      "Both models found defences that meet the brief; the target is the weaker of their best, so both can reach it. A reached it at 10.0 s; B at 10.0 s.",
    );
  });

  it("has no target without a feasible run", () => {
    const none: RaceSummary = { target: null, a: { reachedT: null, endT: 50 }, b: { reachedT: null, endT: 50 } };
    expect(raceNote(none, "A", "B", false, false, null)).toBe(
      "Neither model found a defence that meets the brief, so there is no target to race to.",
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
