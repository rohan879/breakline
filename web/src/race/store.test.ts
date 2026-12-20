import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { SessionEvent, SessionInfo } from "../contracts";
import type { DataSource } from "../datasource";
import { sessionA, sessionB } from "../lib/__fixtures__/handwritten";
import { createRaceStore } from "./store";

function sessionOf(events: SessionEvent[]): SessionInfo {
  const started = events.find((event) => event.type === "session.started");
  if (started === undefined || started.type !== "session.started") {
    throw new Error("fixture has no session.started");
  }
  return started.session;
}

function fakeSource(events: Record<string, SessionEvent[]>): DataSource {
  return {
    mode: "replay",
    index: () => Promise.reject(new Error("unused")),
    manifest: () => Promise.reject(new Error("unused")),
    assetUrl: () => "",
    event: () => Promise.reject(new Error("unused")),
    session: (id) => Promise.resolve(sessionOf(events[id]!)),
    events: () => {
      throw new Error("unused");
    },
    eventsText: (id) =>
      Promise.resolve(events[id]!.map((event) => JSON.stringify(event)).join("\n")),
    frames: () => Promise.reject(new Error("unused")),
  };
}

let rafQueue: Array<{ id: number; callback: FrameRequestCallback }> = [];
let nextRafId = 1;
let nowMs = 0;

function flushFrame(): void {
  const next = rafQueue.shift();
  if (next !== undefined) {
    next.callback(nowMs);
  }
}

beforeEach(() => {
  rafQueue = [];
  nextRafId = 1;
  nowMs = 0;
  vi.stubGlobal("requestAnimationFrame", (callback: FrameRequestCallback) => {
    const id = nextRafId++;
    rafQueue.push({ id, callback });
    return id;
  });
  vi.stubGlobal("cancelAnimationFrame", (id: number) => {
    rafQueue = rafQueue.filter((entry) => entry.id !== id);
  });
  vi.spyOn(performance, "now").mockImplementation(() => nowMs);
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("race store (WEB §4.5)", () => {
  it("advances both sessions on one shared clock", async () => {
    const source = fakeSource({
      "handwritten-a": sessionA,
      "handwritten-b": sessionB,
    });
    const store = createRaceStore(source, "handwritten-a", "handwritten-b");
    await store.getState().start();
    store.getState().setSpeed(1);

    // t = 0: nothing applied yet, both views empty.
    flushFrame();
    expect(store.getState().clockT).toBe(0);
    expect(store.getState().viewA.runs).toEqual({});
    expect(store.getState().viewB.runs).toEqual({});

    // t = 1 s: A has its baseline and round 1 started; B has its baseline,
    // round 1 started and nothing else (its run completes at 1.5 s).
    nowMs = 1000;
    flushFrame();
    const atOne = store.getState();
    expect(atOne.clockT).toBe(1);
    expect(atOne.viewA.status).toBe("running");
    expect(Object.keys(atOne.viewA.runs)).toEqual(["b-nothing"]);
    expect(Object.keys(atOne.viewB.runs)).toEqual(["b-nothing"]);
    expect(atOne.viewB.rounds[0]?.endedT).toBeUndefined();

    // t = 1.5 s: B's run completes; A's next run is at 2.0 s.
    nowMs = 1500;
    flushFrame();
    const atHalf = store.getState();
    expect(Object.keys(atHalf.viewB.runs).sort()).toEqual([
      "b-nothing",
      "r-x0001",
    ]);
    expect(Object.keys(atHalf.viewA.runs)).toEqual(["b-nothing"]);

    // t = 2.5 s: A's first scheme run (score 12.5) is in, and with it the
    // target (min(18.0, 7.5) = 7.5) is reached in both sessions.
    nowMs = 2500;
    flushFrame();
    const atTwo = store.getState();
    expect(atTwo.viewA.best.map((point) => point.score)).toEqual([12.5]);
    expect(atTwo.summary?.target).toBe(7.5);
    expect(atTwo.summary?.a.reachedT).toBeCloseTo(2.5, 10);
    expect(atTwo.summary?.b.reachedT).toBeCloseTo(1.5, 10);
  });

  it("finishes both sessions immediately at infinite speed", async () => {
    const source = fakeSource({
      "handwritten-a": sessionA,
      "handwritten-b": sessionB,
    });
    const store = createRaceStore(source, "handwritten-a", "handwritten-b");
    await store.getState().start();
    store.getState().setSpeed(Infinity);
    flushFrame();
    const state = store.getState();
    expect(state.load).toBe("done");
    expect(state.clockT).toBe(6.3);
    expect(state.viewA.status).toBe("completed");
    expect(state.viewB.status).toBe("cancelled");
    expect(state.viewA.best[state.viewA.best.length - 1]?.score).toBe(18.0);
  });

  it("restarts from t = 0 when the speed changes", async () => {
    const source = fakeSource({
      "handwritten-a": sessionA,
      "handwritten-b": sessionB,
    });
    const store = createRaceStore(source, "handwritten-a", "handwritten-b");
    await store.getState().start();
    store.getState().setSpeed(1);
    nowMs = 2000;
    flushFrame();
    expect(store.getState().clockT).toBe(2);

    store.getState().setSpeed(2);
    expect(store.getState().clockT).toBe(0);
    expect(store.getState().viewA.runs).toEqual({});
    nowMs = 3000;
    flushFrame();
    expect(store.getState().clockT).toBe(2);
  });

  it("reports a load failure", async () => {
    const source: DataSource = {
      ...fakeSource({}),
      session: () => Promise.reject(new Error("session not found")),
    };
    const store = createRaceStore(source, "x", "y");
    await store.getState().start();
    expect(store.getState().load).toBe("error");
    expect(store.getState().error).toBe("session not found");
  });
});
