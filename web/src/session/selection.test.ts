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

  it("falls back to the first finished run when none is feasible", () => {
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
    expect(selectedRunId(noFeasible, 1, null)).toBe("outside-wall");
  });
});
