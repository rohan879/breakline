import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import type {
  SessionEvent,
  SessionInfo,
  SiteManifest,
} from "../contracts";
import type { DataSource } from "../datasource";
import { createSessionStore } from "./store";

function loadRecordedSession(): { info: SessionInfo; events: SessionEvent[] } {
  const dir = new URL("../lib/__fixtures__/tiny-fixture/", import.meta.url);
  const info = JSON.parse(
    readFileSync(fileURLToPath(new URL("session.json", dir)), "utf8"),
  ) as SessionInfo;
  const events = readFileSync(fileURLToPath(new URL("events.jsonl", dir)), "utf8")
    .split("\n")
    .filter((line) => line.trim() !== "")
    .map((line) => JSON.parse(line) as SessionEvent);
  return { info, events };
}

const MANIFEST = {
  site_id: "tiny",
  name: "Tiny",
} as SiteManifest;

function abortError(): Error {
  const error = new Error("The operation was aborted.");
  error.name = "AbortError";
  return error;
}

function fakeSource(
  events: SessionEvent[],
  opts: {
    mode?: "live" | "replay";
    failSession?: boolean;
    gate?: Promise<void>;
  } = {},
): { source: DataSource; speeds: number[] } {
  const speeds: number[] = [];
  const source: DataSource = {
    mode: opts.mode ?? "replay",
    index: () => Promise.reject(new Error("unused")),
    manifest: () => Promise.resolve(MANIFEST),
    assetUrl: (siteId, file) => `./replays/sites/${siteId}/web/${file}`,
    event: () => Promise.reject(new Error("unused")),
    session: () =>
      opts.failSession
        ? Promise.reject(new Error("session not found"))
        : Promise.resolve(loadRecordedSession().info),
    async *events(_sessionId, { speed, signal }) {
      speeds.push(speed);
      for (let i = 0; i < events.length; i++) {
        if (signal.aborted) {
          throw abortError();
        }
        if (i === 1 && opts.gate) {
          await opts.gate;
        }
        if (signal.aborted) {
          throw abortError();
        }
        yield events[i]!;
      }
    },
    eventsText: () => Promise.reject(new Error("unused")),
    frames: () => Promise.reject(new Error("unused")),
  };
  return { source, speeds };
}

async function flush(): Promise<void> {
  for (let i = 0; i < 5; i++) {
    await new Promise((resolve) => setTimeout(resolve, 0));
  }
}

describe("session store", () => {
  it("loads the tiny fixture and reduces every event", async () => {
    const { info, events } = loadRecordedSession();
    const { source } = fakeSource(events);
    const store = createSessionStore(source, "tiny-fixture");

    await store.getState().start();

    const state = store.getState();
    expect(state.load).toBe("done");
    expect(state.info?.session_id).toBe(info.session_id);
    expect(state.manifest?.site_id).toBe("tiny");
    expect(state.view.status).toBe("completed");
    expect(state.view.baselineRunId).toBe("b-nothing");
    expect(Object.keys(state.view.runs)).toHaveLength(7);
    expect(state.view.best.map((point) => point.runId)).toEqual([
      "east-wall",
      "west-wall",
    ]);
    expect(state.view.verified).toEqual(["v-b-nothing", "v-west-wall"]);
  });

  it("preserves completed metadata while a recorded start event is playing", async () => {
    const { info } = loadRecordedSession();
    const { source } = fakeSource([{
      seq: 0,
      t: 0,
      type: "session.started",
      session: { ...info, status: "running" },
    }]);
    const store = createSessionStore(source, info.session_id);
    await store.getState().start();
    expect(store.getState().info?.status).toBe("completed");
    expect(store.getState().view.status).toBe("running");
  });

  it("replays from the first event at the new speed on a speed change", async () => {
    const { events } = loadRecordedSession();
    let release!: () => void;
    const gate = new Promise<void>((resolve) => {
      release = resolve;
    });
    const { source, speeds } = fakeSource(events, { gate });
    const store = createSessionStore(source, "tiny-fixture");

    const first = store.getState().start();
    await flush();
    // Only session.started has been reduced; the stream waits at the gate.
    expect(store.getState().view.info?.session_id).toBe("tiny-fixture");
    expect(store.getState().view.rounds).toHaveLength(0);

    store.getState().setSpeed(8);
    expect(store.getState().speed).toBe(8);
    expect(store.getState().view.info).toBeUndefined();
    release();
    await first;
    await flush();

    expect(speeds).toEqual([1, 8]);
    expect(store.getState().view.status).toBe("completed");
    expect(Object.keys(store.getState().view.runs)).toHaveLength(7);
  });

  it("keeps the selection and round scrubber in the store", async () => {
    const { events } = loadRecordedSession();
    const { source } = fakeSource(events);
    const store = createSessionStore(source, "tiny-fixture");
    await store.getState().start();

    store.getState().selectRun("east-wall");
    store.getState().setRound(2);
    expect(store.getState().selectedRunId).toBe("east-wall");
    expect(store.getState().pinnedRound).toBe(2);
    store.getState().selectRun(null);
    expect(store.getState().selectedRunId).toBeNull();
    store.getState().setRound(null);
    expect(store.getState().pinnedRound).toBeNull();
  });

  it("ignores an in-flight stream after stop() and starts again on start()", async () => {
    const { events } = loadRecordedSession();
    let release!: () => void;
    const gate = new Promise<void>((resolve) => {
      release = resolve;
    });
    const { source, speeds } = fakeSource(events, { gate });
    const store = createSessionStore(source, "tiny-fixture");

    const first = store.getState().start();
    await flush();
    expect(store.getState().view.info?.session_id).toBe("tiny-fixture");

    // StrictMode-style cleanup: stop, then start the same store again.
    store.getState().stop();
    release();
    await first;
    await flush();
    // Only session.started was applied; nothing after stop().
    expect(store.getState().view.rounds).toHaveLength(0);
    expect(store.getState().view.runs).toEqual({});

    await store.getState().start();
    expect(speeds).toEqual([1, 1]);
    expect(store.getState().load).toBe("done");
    expect(store.getState().view.status).toBe("completed");
    expect(Object.keys(store.getState().view.runs)).toHaveLength(7);
  });

  it("reports a load error", async () => {
    const { events } = loadRecordedSession();
    const { source } = fakeSource(events, { failSession: true });
    const store = createSessionStore(source, "missing");
    await store.getState().start();
    expect(store.getState().load).toBe("error");
    expect(store.getState().error).toBe("session not found");
  });

  it("does not restart a live stream on a speed change", async () => {
    const { events } = loadRecordedSession();
    const { source, speeds } = fakeSource(events, { mode: "live" });
    const store = createSessionStore(source, "tiny-fixture");
    await store.getState().start();
    store.getState().setSpeed(4);
    await flush();
    expect(speeds).toEqual([1]);
    expect(store.getState().speed).toBe(4);
  });

  it("cancels a live session; cancelled status comes from session.completed", async () => {
    const { info } = loadRecordedSession();
    const events: SessionEvent[] = [
      {
        seq: 0,
        t: 0,
        type: "session.started",
        session: { ...info, status: "running" },
      },
      {
        seq: 1,
        t: 1,
        type: "session.completed",
        shortlist: [],
        totals: {
          runs: 0,
          rounds: 1,
          llm_calls: 0,
          llm_s: 0,
          sim_s: 0,
          tokens_in: 0,
          tokens_out: 0,
          cost_usd: {},
        },
        cancelled: true,
      },
    ];
    let release!: () => void;
    const gate = new Promise<void>((resolve) => {
      release = resolve;
    });
    const cancelled: string[] = [];
    const { source } = fakeSource(events, { mode: "live", gate });
    // The real endpoint returns the active session's info, still "running"
    // (routes_sessions.py cancel_session); cancellation arrives later.
    source.cancel = (id) => {
      cancelled.push(id);
      return Promise.resolve({ ...info, status: "running" });
    };
    const store = createSessionStore(source, "tiny-fixture");
    const streaming = store.getState().start();
    await flush();
    expect(store.getState().view.status).toBe("running");

    expect(store.getState().cancelRequested).toBe(false);
    await store.getState().cancel();
    expect(cancelled).toEqual(["tiny-fixture"]);
    expect(store.getState().cancelRequested).toBe(true);
    expect(store.getState().info?.status).toBe("running");
    expect(store.getState().cancelError).toBeNull();

    release();
    await streaming;
    await flush();
    expect(store.getState().view.status).toBe("cancelled");
  });

  it("reports a cancel error", async () => {
    const { events } = loadRecordedSession();
    const { source } = fakeSource(events, { mode: "live" });
    source.cancel = () => Promise.reject(new Error("POST failed: not found"));
    const store = createSessionStore(source, "tiny-fixture");
    await store.getState().start();
    await store.getState().cancel();
    expect(store.getState().cancelError).toContain("not found");
  });

  it("does nothing on cancel in replay mode", async () => {
    const { events } = loadRecordedSession();
    const { source } = fakeSource(events);
    const store = createSessionStore(source, "tiny-fixture");
    await store.getState().start();
    await store.getState().cancel();
    expect(store.getState().cancelRequested).toBe(false);
    expect(store.getState().cancelError).toBeNull();
  });
});
