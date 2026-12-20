import { describe, expect, it } from "vitest";

import type { RunRecord } from "../contracts";
import type { SessionView } from "../lib/reducer";
import { eventDate, firstReached, fmtDay, fmtTime, milestones, pickDoNothing, reachedBy } from "./floodStory";

const buildings = [
  { id: 0, units: 3, cells: [0] },
  { id: 1, units: 0, cells: [1] }, // outbuilding: never a property
  { id: 2, units: 5, cells: [2, 3] },
  { id: 3, units: 2, cells: [4] },
  { id: 4, units: 1, cells: [5] }, // flooded in the log but dry in every 5 cm frame
];
const f = (...wet: number[]) => {
  const a = new Uint8Array(6);
  for (const c of wet) a[c] = 1;
  return a;
};
const frames = [f(), f(0), f(0, 1, 3), f(0, 1, 3, 4)];
const times = [0, 3600, 7200, 10800];

describe("firstReached", () => {
  const reached = firstReached(buildings, [0, 1, 2, 3, 4], frames, times);

  it("keeps only homes the run logs as flooded, with their first wet frame", () => {
    expect(reached).toEqual([
      { id: 0, units: 3, firstS: 3600 },
      { id: 2, units: 5, firstS: 7200 },
      { id: 3, units: 2, firstS: 10800 },
      { id: 4, units: 1, firstS: null },
    ]);
  });

  it("ignores buildings that are wet in frames but not in the logged list", () => {
    expect(firstReached(buildings, [3], frames, times)).toEqual([{ id: 3, units: 2, firstS: 10800 }]);
  });

  it("counts properties and buildings reached by a time", () => {
    expect(reachedBy(reached, 0)).toEqual({ properties: 0, buildings: 0 });
    expect(reachedBy(reached, 7200)).toEqual({ properties: 8, buildings: 2 });
    expect(reachedBy(reached, Infinity)).toEqual({ properties: 10, buildings: 3 });
  });

  it("puts milestones where half, most and all of the reached homes are wet", () => {
    expect(milestones(reached)).toEqual([
      { t: 7200, properties: 8 },
      { t: 10800, properties: 10 },
    ]);
  });
});

describe("pickDoNothing", () => {
  const run = (id: string, frames = true) => ({ run_id: id, frames_file: frames ? `runs/${id}.blf.gz` : undefined }) as RunRecord;
  const view = (...runs: RunRecord[]) => ({ runs: Object.fromEntries(runs.map((r) => [r.run_id, r])) }) as unknown as SessionView;

  it("prefers the full-window do-nothing run", () => {
    expect(pickDoNothing(view(run("b-nothing"), run("v-b-nothing")))?.run_id).toBe("v-b-nothing");
  });
  it("falls back to the screen window, and needs frames", () => {
    expect(pickDoNothing(view(run("b-nothing"), run("v-b-nothing", false)))?.run_id).toBe("b-nothing");
    expect(pickDoNothing(view(run("r01-s0-0")))).toBeNull();
  });
});

describe("event time formatting", () => {
  it("formats UTC times from the event start", () => {
    const d = eventDate({ start_utc: "2000-10-31T22:00:00Z" } as never, 4 * 3600);
    expect(fmtTime(d)).toBe("02:00");
    expect(fmtDay(d)).toBe("Wed 1 Nov");
  });
});
