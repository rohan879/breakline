import { afterEach, describe, expect, it, vi } from "vitest";

import type {
  BriefParseResult,
  Health,
  RunRequest,
  SessionEvent,
  SessionInfo,
  SessionRequest,
} from "../contracts";
import { tinyBlfBytes } from "../lib/__fixtures__/blfBuilder";
import { createLiveSource } from "./live";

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

class FakeEventSource {
  static instances: FakeEventSource[] = [];
  static CLOSED = 2;

  readonly url: string;
  readyState = 0;
  closed = false;
  onmessage: ((event: MessageEvent) => void) | null = null;
  onerror: ((event: Event) => void) | null = null;

  constructor(url: string) {
    this.url = url;
    FakeEventSource.instances.push(this);
  }

  close(): void {
    this.closed = true;
    this.readyState = FakeEventSource.CLOSED;
  }

  emit(event: SessionEvent): void {
    this.onmessage?.({
      data: JSON.stringify(event),
    } as MessageEvent);
  }

  fail(): void {
    this.readyState = FakeEventSource.CLOSED;
    this.onerror?.(new Event("error"));
  }
}

function jsonResponse(value: unknown, status = 200): Response {
  return new Response(JSON.stringify(value), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function stubFetch(
  handler: (...args: FetchArgs) => Promise<Response>,
): ReturnType<typeof vi.fn<(...args: FetchArgs) => Promise<Response>>> {
  const mock = vi.fn(handler);
  vi.stubGlobal("fetch", mock);
  return mock;
}

const sessionInfo: SessionInfo = {
  session_id: "s1",
  created_utc: "2026-12-17T00:00:00Z",
  site_id: "bewdley",
  brief: { site_id: "bewdley", event_id: "nov2000", budget_gbp: 1_000_000 },
  arm: { arm_id: "ultrafast" },
  status: "running",
};

const sessionRequest: SessionRequest = {
  brief: { site_id: "bewdley", event_id: "nov2000", budget_gbp: 1_000_000 },
  arm: { arm_id: "ultrafast" },
};

afterEach(() => {
  FakeEventSource.instances = [];
  vi.unstubAllGlobals();
});

describe("live data source", () => {
  it("reads the data tree under /api/data", async () => {
    const fetchMock = stubFetch(async () => jsonResponse({}));
    const source = createLiveSource();

    expect(source.mode).toBe("live");
    await source.index();
    await source.manifest("bewdley");
    await source.event("bewdley", "nov2000");
    await source.session("s1");

    expect(fetchMock.mock.calls.map((call) => call[0])).toEqual([
      "/api/data/index.json",
      "/api/data/sites/bewdley/manifest.json",
      "/api/data/sites/bewdley/events/nov2000.json",
      "/api/data/sessions/s1/session.json",
    ]);
    expect(source.assetUrl("bewdley", "terrain.png")).toBe(
      "/api/data/sites/bewdley/web/terrain.png",
    );
  });

  it("posts startSession, cancel, runScheme and parseBrief to the API", async () => {
    const fetchMock = stubFetch(async () => jsonResponse(sessionInfo));
    const source = createLiveSource();

    await source.startSession!(sessionRequest);
    expect(fetchMock.mock.calls[0]?.[0]).toBe("/api/sessions");
    const startInit = fetchMock.mock.calls[0]?.[1];
    expect(startInit?.method).toBe("POST");
    expect(JSON.parse(startInit?.body as string)).toEqual(sessionRequest);

    await source.cancel!("s1");
    expect(fetchMock.mock.calls[1]?.[0]).toBe("/api/sessions/s1/cancel");
    expect(fetchMock.mock.calls[1]?.[1]?.method).toBe("POST");

    const runRequest: RunRequest = {
      site_id: "bewdley",
      event_id: "nov2000",
      scheme: {
        scheme_id: "u-1",
        label: "user",
        origin: { kind: "user" },
      },
    };
    await source.runScheme!(runRequest);
    expect(fetchMock.mock.calls[2]?.[0]).toBe("/api/runs");
    const runInit = fetchMock.mock.calls[2]?.[1];
    expect(JSON.parse(runInit?.body as string)).toEqual(runRequest);

    const parsed: BriefParseResult = {
      brief: {
        site_id: "bewdley",
        event_id: "nov2000",
        budget_gbp: 1_000_000,
      },
      served_model: "deepseek-v4p1-flash-1214-ultrafast",
    };
    fetchMock.mockResolvedValueOnce(jsonResponse(parsed));
    const result = await source.parseBrief!("bewdley", "protect the town");
    expect(result).toEqual(parsed);
    expect(fetchMock.mock.calls[3]?.[0]).toBe("/api/brief/parse");
    const parseInit = fetchMock.mock.calls[3]?.[1];
    expect(JSON.parse(parseInit?.body as string)).toEqual({
      site_id: "bewdley",
      text: "protect the town",
    });
  });

  it("reads the health check from /api/health", async () => {
    const health: Health = {
      ok: true,
      engine: true,
      proposer_model: "deepseek-v4p1-flash-1214",
      fireworks: true,
      anthropic: false,
      nexus: true,
    };
    const fetchMock = stubFetch(async () => jsonResponse(health));
    const source = createLiveSource();

    await expect(source.health!()).resolves.toEqual(health);
    expect(fetchMock.mock.calls[0]?.[0]).toBe("/api/health");
  });

  it("surfaces the API error detail and status", async () => {
    stubFetch(async () =>
      jsonResponse({ detail: "a session is already running" }, 409),
    );
    const source = createLiveSource();
    await expect(source.startSession!(sessionRequest)).rejects.toMatchObject({
      status: 409,
      detail: "a session is already running",
    });
  });

  it("shows the messages of a FastAPI validation 422 detail list", async () => {
    stubFetch(async () =>
      jsonResponse(
        {
          detail: [
            {
              loc: ["body", "brief", "budget_gbp"],
              msg: "Input should be greater than 0",
              type: "greater_than",
            },
            {
              loc: ["body", "arm", "rounds"],
              msg: "Input should be greater than or equal to 1",
              type: "greater_than_equal",
            },
          ],
        },
        422,
      ),
    );
    const source = createLiveSource();
    await expect(source.startSession!(sessionRequest)).rejects.toMatchObject({
      status: 422,
      detail:
        "Input should be greater than 0; Input should be greater than or equal to 1",
    });
  });

  it("streams live events from the SSE endpoint, ignoring speed", async () => {
    vi.stubGlobal("EventSource", FakeEventSource);
    const source = createLiveSource();
    const controller = new AbortController();
    const iterable = source.events("s1", {
      speed: 1,
      signal: controller.signal,
    });
    const iterator = iterable[Symbol.asyncIterator]();

    const first = iterator.next();
    const stream = FakeEventSource.instances[0]!;
    expect(stream.url).toBe("/api/sessions/s1/stream");
    stream.emit(roundStarted);
    expect((await first).value).toEqual(roundStarted);

    const second = iterator.next();
    stream.emit(roundCompleted);
    expect((await second).value).toEqual(roundCompleted);

    const third = iterator.next();
    stream.emit(sessionCompleted);
    expect((await third).value).toEqual(sessionCompleted);

    const end = await iterator.next();
    expect(end.done).toBe(true);
    expect(stream.closed).toBe(true);
  });

  it("drops past events re-sent after an EventSource reconnect", async () => {
    vi.stubGlobal("EventSource", FakeEventSource);
    const source = createLiveSource();
    const controller = new AbortController();
    const iterable = source.events("s1", {
      speed: 1,
      signal: controller.signal,
    });
    const iterator = iterable[Symbol.asyncIterator]();

    const first = iterator.next();
    const stream = FakeEventSource.instances[0]!;
    stream.emit(roundStarted); // seq 0
    const second = iterator.next();
    stream.emit(roundCompleted); // seq 1
    expect((await first).value).toEqual(roundStarted);
    expect((await second).value).toEqual(roundCompleted);

    // Reconnect: the stream replays every past event, then goes live.
    stream.emit(roundStarted); // seq 0 again
    stream.emit(roundCompleted); // seq 1 again
    const third = iterator.next();
    stream.emit(sessionCompleted); // seq 2

    const thirdResult = await third;
    expect(thirdResult.done).toBe(false);
    expect(thirdResult.value).toEqual(sessionCompleted);
    expect((await iterator.next()).done).toBe(true);
    expect(stream.closed).toBe(true);
  });

  it("stops after session.failed", async () => {
    vi.stubGlobal("EventSource", FakeEventSource);
    const source = createLiveSource();
    const controller = new AbortController();
    const iterable = source.events("s1", {
      speed: 1,
      signal: controller.signal,
    });
    const iterator = iterable[Symbol.asyncIterator]();
    const failed: SessionEvent = {
      seq: 1,
      t: 0.1,
      type: "session.failed",
      error: "boom",
    };

    const first = iterator.next();
    const stream = FakeEventSource.instances[0]!;
    stream.emit(failed);
    expect((await first).value).toEqual(failed);
    expect((await iterator.next()).done).toBe(true);
    expect(stream.closed).toBe(true);
  });

  it("rejects with AbortError and closes the stream on abort", async () => {
    vi.stubGlobal("EventSource", FakeEventSource);
    const source = createLiveSource();
    const controller = new AbortController();
    const iterable = source.events("s1", {
      speed: 1,
      signal: controller.signal,
    });
    const iterator = iterable[Symbol.asyncIterator]();

    const pending = iterator.next();
    const stream = FakeEventSource.instances[0]!;
    controller.abort();
    await expect(pending).rejects.toMatchObject({ name: "AbortError" });
    expect(stream.closed).toBe(true);
  });

  it("rejects when the stream errors while closed", async () => {
    vi.stubGlobal("EventSource", FakeEventSource);
    const source = createLiveSource();
    const controller = new AbortController();
    const iterable = source.events("s1", {
      speed: 1,
      signal: controller.signal,
    });
    const iterator = iterable[Symbol.asyncIterator]();

    const pending = iterator.next();
    FakeEventSource.instances[0]!.fail();
    await expect(pending).rejects.toThrow(/closed unexpectedly/);
  });

  it("fetches frames from the live data tree", async () => {
    const fetchMock = stubFetch(
      async () => new Response(tinyBlfBytes().slice(), { status: 200 }),
    );
    const source = createLiveSource();

    const decoded = await source.frames("s1", "r1");
    expect(Array.from(decoded.frames[0]!)).toEqual([2]);
    expect(fetchMock.mock.calls[0]?.[0]).toBe(
      "/api/data/sessions/s1/runs/r1.blf.gz",
    );
  });
});
