import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import type { SessionEvent } from "../contracts";
import { reduceAll } from "../lib/reducer";
import {
  displayedRound,
  latestRound,
  nextPinnedRound,
  roundsTotal,
  selectedRunId,
  simulationCounts,
} from "./selection";

function loadRecordedFixture(): SessionEvent[] {
  const path = fileURLToPath(
    new URL("../lib/__fixtures__/tiny-fixture/events.jsonl", import.meta.url),
  );
  return readFileSync(path, "utf8")
    .split("\n")
    .filter((line) => line.trim() !== "")
    .map((line) => JSON.parse(line) as SessionEvent);
}

describe("session view selection", () => {
  it("counts simulated screens only, including failures but excluding the reference and checks", () => {
    const view = reduceAll(loadRecordedFixture());
    expect(simulationCounts(view)).toEqual({ feasible: 3, simulated: 3 });
    const wall = view.runs["west-wall"]!;
    const copy = { ...wall, simulated: false, run_id: "copy" };
    const rejected = { ...wall, run_id: "rejected", metrics: { ...wall.metrics!, feasible: false } };
    expect(simulationCounts({ ...view, runs: { ...view.runs, copy, rejected } }))
      .toEqual({ feasible: 3, simulated: 4 });
  });
  it("defaults to the latest round and the round's best feasible run", () => {
    const view = reduceAll(loadRecordedFixture());
    expect(latestRound(view)).toBe(1);
    expect(roundsTotal(view)).toBe(1);
    expect(displayedRound(view, null)).toBe(1);
    // west-wall scores −0.035, ahead of east-wall (−0.21).
    expect(selectedRunId(view, 1, null)).toBe("west-wall");
  });

  it("keeps an explicit run selection while the run exists", () => {
    const view = reduceAll(loadRecordedFixture());
    expect(selectedRunId(view, 1, "outside-wall")).toBe("outside-wall");
    // Not simulated yet / unknown run: fall back to the round's best.
    expect(selectedRunId(view, 1, "missing")).toBe("west-wall");
  });

  it("clamps a pinned round to the session's rounds", () => {
    const view = reduceAll(loadRecordedFixture());
    expect(displayedRound(view, 3)).toBe(1);
    expect(displayedRound(view, 0)).toBe(1);
  });

  it("unpins when ▶ reaches the newest round (M3)", () => {
    // At the newest round, ▶ returns to following the latest.
    expect(nextPinnedRound(1, 1)).toBeNull();
    expect(nextPinnedRound(1, 2)).toBeNull();
    // With more rounds still to come, ▶ pins the next one.
    expect(nextPinnedRound(1, 3)).toBe(2);
    expect(nextPinnedRound(2, 3)).toBeNull();
  });

  it("picks the best-scoring simulated run when none is feasible", () => {
    const view = reduceAll(loadRecordedFixture());
    const noFeasible = {
      ...view,
      runs: Object.fromEntries(
        Object.entries(view.runs).map(([id, run]) => [
          id,
          {
            ...run,
            metrics:
              run.metrics === null ? null : { ...run.metrics, feasible: false },
          },
        ]),
      ),
    };
    // west-wall scores −0.035, ahead of east-wall (−0.21); outside-wall is
    // the round's first finished run but was never simulated.
    expect(selectedRunId(noFeasible, 1, null)).toBe("west-wall");
  });

  it("never defaults to a not-simulated duplicate when a simulated run exists", () => {
    const view = reduceAll(loadRecordedFixture());
    const template = view.runs["east-wall"]!;
    const duplicate = {
      ...template,
      run_id: "dup",
      simulated: false,
      metrics: { ...template.metrics!, score: 9, feasible: false },
    };
    const infeasible = {
      ...template,
      run_id: "sim-low",
      simulated: true,
      metrics: { ...template.metrics!, score: -1, feasible: false },
    };
    const higher = {
      ...template,
      run_id: "sim-high",
      simulated: true,
      metrics: { ...template.metrics!, score: -0.5, feasible: false },
    };
    const viewWith = {
      ...view,
      runs: { dup: duplicate, "sim-low": infeasible, "sim-high": higher },
      rounds: [
        { ...view.rounds[0]!, runIds: ["dup", "sim-low", "sim-high"] },
      ],
    };
    // The duplicate has the highest score but is not simulated.
    expect(selectedRunId(viewWith, 1, null)).toBe("sim-high");

    // Without metrics on any simulated run, still prefer a simulated run.
    const noMetrics = {
      ...viewWith,
      runs: {
        dup: duplicate,
        "sim-low": { ...infeasible, metrics: null },
        "sim-high": { ...higher, metrics: null },
      },
      rounds: [{ ...view.rounds[0]!, runIds: ["dup", "sim-low"] }],
    };
    expect(selectedRunId(noMetrics, 1, null)).toBe("sim-low");

    // With no simulated run at all, fall back to the first finished run.
    const onlyDuplicate = {
      ...viewWith,
      runs: { dup: duplicate },
      rounds: [{ ...view.rounds[0]!, runIds: ["dup"] }],
    };
    expect(selectedRunId(onlyDuplicate, 1, null)).toBe("dup");
  });
});
