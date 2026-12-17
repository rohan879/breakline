import { afterEach, describe, expect, it, vi } from "vitest";

import type { SessionEvent } from "../contracts";
import { tinyBlfBytes } from "../lib/__fixtures__/blfBuilder";
import { sessionA } from "../lib/__fixtures__/handwritten";
import { createReplaySource } from "./replay";

type FetchArgs = [RequestInfo | URL, RequestInit?];

const roundStarted: SessionEvent = {
  seq: 0,
  t: 0,
  type: "round.started",
  round: 1,
};
const roundCompleted: SessionEvent = {
  seq: 1,
  t: 0.3,
  type: "round.completed",
  round: 1,
  best_run_id: null,
  best_score: null,
  round_llm_s: 1,
  round_sim_s: 1,
};
const sessionCompleted: SessionEvent = {
  seq: 2,
  t: 0.6,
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
};
const eventsJsonl = [roundStarted, roundCompleted, sessionCompleted]
  .map((event) => JSON.stringify(event))
  .join("\n");

function jsonResponse(value: unknown): Response {
  return new Response(JSON.stringify(value), {
    status: 200,
    headers: { "Content-Type": "application/json" },
  });
}

function blfResponse(): Response {
  return new Response(tinyBlfBytes().slice(), { status: 200 });
}

function stubFetch(
  handler: (...args: FetchArgs) => Promise<Response>,
): ReturnType<typeof vi.fn<(...args: FetchArgs) => Promise<Response>>> {
  const mock = vi.fn(handler);
  vi.stubGlobal("fetch", mock);
  return mock;
}

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("replay data source", () => {
  it("reads the data tree under ./replays and has no live methods", async () => {
    const fetchMock = stubFetch(async () => jsonResponse({ ok: "json" }));
    const source = createReplaySource();

    expect(source.mode).toBe("replay");
    expect(source.startSession).toBeUndefined();
    expect(source.cancel).toBeUndefined();
    expect(source.runScheme).toBeUndefined();
    expect(source.parseBrief).toBeUndefined();

    await source.index();
    await source.manifest("bewdley");
    await source.event("bewdley", "nov2000");
    await source.session("s1");

    expect(fetchMock.mock.calls.map((call) => call[0])).toEqual([
      "./replays/index.json",
      "./replays/sites/bewdley/manifest.json",
      "./replays/sites/bewdley/events/nov2000.json",
      "./replays/sessions/s1/session.json",
    ]);
    expect(source.assetUrl("bewdley", "terrain.png")).toBe(
      "./replays/sites/bewdley/web/terrain.png",
    );
  });

  it("rejects when a fetch fails", async () => {
    stubFetch(async () => new Response("missing", { status: 404 }));
    const source = createReplaySource();
    await expect(source.session("s1")).rejects.toThrow(/404/);
  });

  it("yields replay events at (now - start) * speed >= event.t", async () => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "performance"] });
    stubFetch(
      async () =>
        new Response(eventsJsonl, {
          status: 200,
          headers: { "Content-Type": "application/x-ndjson" },
        }),
    );
    const source = createReplaySource();
    const controller = new AbortController();
    const seen: Array<SessionEvent["type"]> = [];
    const run = (async () => {
      for await (const event of source.events("s1", {
        speed: 2,
        signal: controller.signal,
      })) {
        seen.push(event.type);
      }
    })();

    await vi.advanceTimersByTimeAsync(0);
    expect(seen).toEqual(["round.started"]);

    // t = 0.3 s at speed 2 is due at 150 ms.
    await vi.advanceTimersByTimeAsync(149);
    expect(seen).toEqual(["round.started"]);
    await vi.advanceTimersByTimeAsync(1);
    expect(seen).toEqual(["round.started", "round.completed"]);

    // t = 0.6 s at speed 2 is due at 300 ms.
    await vi.advanceTimersByTimeAsync(149);
    expect(seen).toEqual(["round.started", "round.completed"]);
    await vi.advanceTimersByTimeAsync(1);
    await run;
    expect(seen).toEqual([
      "round.started",
      "round.completed",
      "session.completed",
    ]);
  });

  it("emits a hand-written session in seq order at 8x its t spacing", async () => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "performance"] });
    const jsonl = sessionA.map((event) => JSON.stringify(event)).join("\n");
    stubFetch(async () => new Response(jsonl, { status: 200 }));
    const source = createReplaySource();
    const controller = new AbortController();
    const seen: Array<{ seq: number; at: number }> = [];
    const run = (async () => {
      for await (const event of source.events("handwritten-a", {
        speed: 8,
        signal: controller.signal,
      })) {
        seen.push({ seq: event.seq, at: performance.now() });
      }
    })();

    const lastEvent = sessionA[sessionA.length - 1]!;
    const totalMs = (lastEvent.t / 8) * 1000 + 10;
    for (let elapsed = 0; elapsed <= totalMs; elapsed += 1) {
      await vi.advanceTimersByTimeAsync(1);
    }
    await run;

    expect(seen.map((item) => item.seq)).toEqual(
      sessionA.map((event) => event.seq),
    );
    const expectedAt = sessionA.map((event) => (event.t / 8) * 1000);
    seen.forEach((item, index) => {
      const due = expectedAt[index]!;
      expect(item.at).toBeGreaterThanOrEqual(due);
      expect(item.at - due).toBeLessThan(2);
    });
  });

  it("yields every event at once at speed infinity, never synthesising", async () => {
    stubFetch(async () => new Response(eventsJsonl, { status: 200 }));
    const source = createReplaySource();
    const controller = new AbortController();
    const received: SessionEvent[] = [];
    for await (const event of source.events("s1", {
      speed: Infinity,
      signal: controller.signal,
    })) {
      received.push(event);
    }
    expect(received).toEqual([roundStarted, roundCompleted, sessionCompleted]);
  });

  it("rejects with AbortError when aborted while waiting", async () => {
    stubFetch(async () => new Response(eventsJsonl, { status: 200 }));
    const source = createReplaySource();
    const controller = new AbortController();
    const iterable = source.events("s1", {
      speed: 1,
      signal: controller.signal,
    });
    const iterator = iterable[Symbol.asyncIterator]();

    const first = await iterator.next();
    expect(first.value).toEqual(roundStarted);

    const pending = iterator.next();
    controller.abort();
    await expect(pending).rejects.toMatchObject({ name: "AbortError" });
  });

  it("fetches, decodes and caches frames in an LRU of 64 runs", async () => {
    const fetchMock = stubFetch(async () => blfResponse());
    const source = createReplaySource();

    const decoded = await source.frames("s1", "r1");
    expect(decoded.header.rows).toBe(1);
    expect(Array.from(decoded.frames[0]!)).toEqual([2]);
    expect(fetchMock.mock.calls[0]?.[0]).toBe(
      "./replays/sessions/s1/runs/r1.blf.gz",
    );

    await source.frames("s1", "r1");
    expect(fetchMock).toHaveBeenCalledTimes(1);

    for (let i = 0; i < 64; i++) {
      await source.frames("s1", `run-${i}`);
    }
    // 1 + 64 distinct runs fetched; r1 was the oldest and is now evicted.
    expect(fetchMock).toHaveBeenCalledTimes(65);

    await source.frames("s1", "run-63");
    expect(fetchMock).toHaveBeenCalledTimes(65);

    await source.frames("s1", "r1");
    expect(fetchMock).toHaveBeenCalledTimes(66);
  });

  it("uses framesPath for adhoc runs", async () => {
    const fetchMock = stubFetch(async () => blfResponse());
    const source = createReplaySource();

    await source.frames("adhoc", "u-1", "sessions/adhoc/runs/u-1.blf.gz");
    expect(fetchMock.mock.calls[0]?.[0]).toBe(
      "./replays/sessions/adhoc/runs/u-1.blf.gz",
    );
  });
});
