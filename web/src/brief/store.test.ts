import { describe, expect, it } from "vitest";

import type {
  BriefParseResult,
  Health,
  SessionEvent,
  SessionInfo,
  SessionRequest,
  SiteManifest,
} from "../contracts";
import type { DataSource } from "../datasource";
import { ApiError } from "../datasource/shared";
import { createSessionStore } from "../session/store";
import { createBriefStore } from "./store";

const MANIFEST = {
  site_id: "tiny",
  name: "Tiny",
  events: ["nov2000", "oct1998"],
  default_event: "nov2000",
  climate_allowances: [{ label: "2050s central", uplift_pct: 15 }],
  areas: [
    {
      id: "west",
      name: "West",
      building_count: 1,
      property_count: 10,
      bank: "left",
      chainage_m: [0, 10],
    },
  ],
} as SiteManifest;

const HEALTH: Health = {
  ok: true,
  engine: true,
  proposer_model: "deepseek-v4p1-flash-1214",
  fireworks: true,
  anthropic: false,
  nexus: true,
};

const INFO: SessionInfo = {
  session_id: "live-1",
  created_utc: "2026-12-20T00:00:00Z",
  site_id: "tiny",
  brief: {
    site_id: "tiny",
    event_id: "nov2000",
    budget_gbp: 15_000_000,
    priority_areas: ["west"],
  },
  arm: { arm_id: "ultrafast", rounds: 8, seed: 0 },
  status: "running",
};

interface Calls {
  start: SessionRequest[];
  parse: Array<[string, string]>;
}

function fakeSource(
  opts: {
    health?: Health | null;
    startError?: unknown;
    parseResult?: BriefParseResult;
    parseError?: unknown;
  } = {},
): { source: DataSource; calls: Calls } {
  const calls: Calls = { start: [], parse: [] };
  const source: DataSource = {
    mode: "live",
    index: () => Promise.reject(new Error("unused")),
    manifest: () => Promise.resolve(MANIFEST),
    assetUrl: (siteId, file) => `/api/data/sites/${siteId}/web/${file}`,
    event: () => Promise.reject(new Error("unused")),
    session: () => Promise.resolve(INFO),
    events: async function* () {},
    eventsText: () => Promise.reject(new Error("unused")),
    frames: () => Promise.reject(new Error("unused")),
    health:
      opts.health === null
        ? undefined
        : () => Promise.resolve(opts.health ?? HEALTH),
    parseBrief: (siteId, text) => {
      calls.parse.push([siteId, text]);
      if (opts.parseError !== undefined) {
        return Promise.reject(opts.parseError);
      }
      return Promise.resolve(
        opts.parseResult ?? {
          brief: {
            site_id: "tiny",
            event_id: "oct1998",
            climate_uplift_pct: 15,
            budget_gbp: 20_000_000,
            priority_areas: ["west"],
            max_new_flooded_properties: 4,
            max_downstream_rise_m: 0.02,
            notes: "parsed",
          },
          served_model: "deepseek-v4p1-flash-1214-ultrafast",
        },
      );
    },
    startSession: (req) => {
      calls.start.push(req);
      if (opts.startError !== undefined) {
        return Promise.reject(opts.startError);
      }
      return Promise.resolve(INFO);
    },
    cancel: () => Promise.resolve({ ...INFO, status: "cancelled" }),
  };
  return { source, calls };
}

async function ready(opts?: Parameters<typeof fakeSource>[0]) {
  const { source, calls } = fakeSource(opts);
  const store = createBriefStore(source, "tiny");
  await store.getState().begin();
  return { store, calls, source };
}

describe("brief store", () => {
  it("loads the manifest and health check", async () => {
    const { store } = await ready();
    const state = store.getState();
    expect(state.load).toBe("ready");
    expect(state.manifest).toBe(MANIFEST);
    expect(state.nexus).toBe(true);
    expect(state.form?.eventId).toBe("nov2000");
  });

  it("hides the Nexus box when health does not report Nexus", async () => {
    const { store } = await ready({ health: { ...HEALTH, nexus: false } });
    expect(store.getState().nexus).toBe(false);
    const { store: noHealth } = await ready({ health: null });
    expect(noHealth.getState().nexus).toBe(false);
  });

  it("parses free text through Nexus and fills the form", async () => {
    const { store, calls } = await ready();
    await store.getState().parse("protect the west");
    expect(calls.parse).toEqual([["tiny", "protect the west"]]);
    const state = store.getState();
    expect(state.form).toMatchObject({
      eventId: "oct1998",
      climateUpliftPct: 15,
      budgetGbp: 20_000_000,
      priorityAreas: ["west"],
      maxNewFloodedProperties: 4,
      maxDownstreamRiseM: 0.02,
      notes: "parsed",
    });
    expect(state.parsedModel).toBe("deepseek-v4p1-flash-1214-ultrafast");
    expect(state.parseError).toBeNull();
  });

  it("shows the API detail when parsing fails", async () => {
    const { store } = await ready({
      parseError: new ApiError(502, "brief parsing failed", "/api/brief/parse"),
    });
    await store.getState().parse("anything");
    expect(store.getState().parseError).toBe("brief parsing failed");
    expect(store.getState().parsedModel).toBeNull();
  });

  it("blocks a run without a priority area and does not call the API", async () => {
    const { store, calls } = await ready();
    const info = await store.getState().run();
    expect(info).toBeNull();
    expect(calls.start).toEqual([]);
    expect(store.getState().errors.priorityAreas).toBeTruthy();
  });

  it("starts a session with the form and returns its info", async () => {
    const { store, calls } = await ready();
    store.getState().update({ priorityAreas: ["west"], rounds: 8 });
    const info = await store.getState().run();
    expect(info).toEqual(INFO);
    expect(calls.start).toHaveLength(1);
    expect(calls.start[0]).toMatchObject({
      brief: {
        site_id: "tiny",
        event_id: "nov2000",
        budget_gbp: 15_000_000,
        priority_areas: ["west"],
      },
      arm: { arm_id: "ultrafast", rounds: 8, seed: 0 },
    });
    expect(store.getState().startError).toBeNull();
  });

  it.each([
    [409, "a session is already running"],
    [422, "invalid event ID"],
  ])("shows the API detail on %i", async (status, detail) => {
    const { store } = await ready({
      startError: new ApiError(status, detail, "/api/sessions"),
    });
    store.getState().update({ priorityAreas: ["west"] });
    const info = await store.getState().run();
    expect(info).toBeNull();
    expect(store.getState().startError).toBe(detail);
  });

  it("ignores a second run() while a start is pending", async () => {
    const { source, calls } = fakeSource();
    let release!: () => void;
    const pending = new Promise<void>((resolve) => {
      release = resolve;
    });
    source.startSession = (req) => {
      calls.start.push(req);
      return pending.then(() => INFO);
    };
    const store = createBriefStore(source, "tiny");
    await store.getState().begin();
    store.getState().update({ priorityAreas: ["west"] });

    const first = store.getState().run();
    const second = store.getState().run();
    release();
    expect(await first).toEqual(INFO);
    expect(await second).toBeNull();
    expect(calls.start).toHaveLength(1);
  });

  it("clears the start error when the form changes", async () => {
    const { store } = await ready({
      startError: new ApiError(409, "a session is already running", "/api/sessions"),
    });
    store.getState().update({ priorityAreas: ["west"] });
    await store.getState().run();
    expect(store.getState().startError).toBe("a session is already running");
    store.getState().update({ rounds: 4 });
    expect(store.getState().startError).toBeNull();
  });
});

describe("started session streams into the session view", () => {
  it("navigates to the started session and reduces its live events", async () => {
    const events: SessionEvent[] = [
      {
        seq: 0,
        t: 0,
        type: "session.started",
        session: INFO,
      },
      {
        seq: 1,
        t: 1,
        type: "round.started",
        round: 1,
      },
    ];
    const { source } = fakeSource();
    source.events = async function* () {
      for (const event of events) {
        yield event;
      }
    };
    const brief = createBriefStore(source, "tiny");
    await brief.getState().begin();
    brief.getState().update({ priorityAreas: ["west"] });
    const info = await brief.getState().run();
    expect(info?.session_id).toBe("live-1");

    const session = createSessionStore(source, info!.session_id);
    await session.getState().start();
    const view = session.getState().view;
    expect(view.status).toBe("running");
    expect(view.rounds).toHaveLength(1);
    expect(session.getState().load).toBe("done");
  });
});
