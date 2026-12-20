import { describe, expect, it } from "vitest";

import type { DataIndex, SessionInfo, SiteSummary } from "../contracts";
import {
  armLabel,
  csiLabel,
  formatUtcDate,
  resolveStory,
  sessionTitle,
  showcaseSessions,
  validationLabel,
} from "./landing";

function site(overrides: Partial<SiteSummary> = {}): SiteSummary {
  return {
    site_id: "bewdley",
    name: "Bewdley",
    river: "River Severn",
    validated: true,
    csi: 0.8260068439062911,
    ...overrides,
  };
}

function session(overrides: Partial<SessionInfo> = {}): SessionInfo {
  return {
    session_id: "a",
    created_utc: "2026-12-19T12:48:56.301169Z",
    site_id: "bewdley",
    brief: {
      site_id: "bewdley",
      event_id: "nov2000",
      climate_uplift_pct: 0,
      budget_gbp: 15000000,
      priority_areas: [],
      max_new_flooded_properties: 0,
      max_downstream_rise_m: 0.05,
      notes: "",
    },
    arm: {
      arm_id: "ultrafast",
      provider: "fireworks",
      proposer_model: null,
      feedback: true,
      escalation: true,
      max_session_usd: 1.5,
      rounds: 8,
      strategists: 4,
      schemes_per_call: 4,
      verify_top: 4,
      seed: 0,
    },
    status: "completed",
    title: "",
    ...overrides,
  };
}

describe("landing helpers", () => {
  it("formats the validated badge and CSI as fixed by WEB §4", () => {
    expect(validationLabel(site())).toBe("✓ Validated");
    expect(validationLabel(site({ validated: false, csi: 0.5165 }))).toBe(
      "✕ Not validated",
    );
    expect(csiLabel(0.8260068439062911)).toBe("CSI 0.83");
    expect(csiLabel(0.5165)).toBe("CSI 0.52");
    expect(csiLabel(null)).toBe("CSI —");
  });

  it("labels arms and dates", () => {
    expect(armLabel("ultrafast")).toBe("ULTRA-FAST");
    expect(armLabel("random")).toBe("RANDOM");
    expect(armLabel("")).toBe("ARM");
    expect(formatUtcDate("2026-12-19T12:48:56.301169Z")).toBe("2026-12-19");
  });

  it("hides the export marker from titles without altering the recording", () => {
    const recording = session({ title: "B1 race:b1 Standard" });
    expect(sessionTitle(recording, [site()])).toBe("B1 Standard");
    expect(recording.title).toBe("B1 race:b1 Standard");
    expect(sessionTitle(session({ title: "race:b1" }), [site()])).toBe("Bewdley — nov2000");
  });

  it("prefers the session title and falls back to site and event", () => {
    expect(sessionTitle(session({ title: "B3 showcase" }), [site()])).toBe(
      "B3 showcase",
    );
    expect(sessionTitle(session(), [site()])).toBe("Bewdley — nov2000");
    expect(sessionTitle(session({ site_id: "tiny" }), [site()])).toBe(
      "tiny — nov2000",
    );
  });

  it("lists only completed sessions, newest first", () => {
    const index: DataIndex = {
      sites: [site()],
      sessions: [
        session({ session_id: "old", created_utc: "2026-12-18T00:00:00Z" }),
        session({
          session_id: "running",
          created_utc: "2026-12-20T00:00:00Z",
          status: "running",
        }),
        session({ session_id: "new", created_utc: "2026-12-19T12:00:00Z" }),
        session({
          session_id: "failed",
          created_utc: "2026-12-20T01:00:00Z",
          status: "failed",
        }),
      ],
    };
    expect(showcaseSessions(index).map((item) => item.session_id)).toEqual([
      "new",
      "old",
    ]);
  });
});

describe("recorded story", () => {
  const fast = session({ session_id: "fast", title: "Race one race:b1" });
  const standard = session({
    session_id: "std",
    title: "race:b1 standard",
    arm: { arm_id: "standard" },
  });
  const random = session({
    session_id: "random",
    created_utc: "2026-12-20T00:00:00Z",
    arm: { arm_id: "random" },
  });

  it("keeps the flood, AI search and race on the exported pair", () => {
    const story = resolveStory({
      sites: [site()],
      sessions: [random, standard, session({ session_id: "another" }), fast],
    });
    expect(story).toEqual({
      replay: fast,
      search: fast,
      pair: { a: "fast", b: "std" },
    });
  });

  it("uses token order for multiple pairs, independent of dates and index order", () => {
    const later = [
      { ...fast, session_id: "x", title: "race:b2" },
      { ...standard, session_id: "y", title: "race:b2" },
    ].map((s) => ({ ...s, created_utc: "2026-12-20T00:00:00Z" }));
    const sessions = [...later, fast, standard];
    for (const order of [sessions, [...sessions].reverse()]) {
      expect(resolveStory({ sites: [site()], sessions: order }).pair).toEqual({
        a: "fast", b: "std",
      });
    }
  });

  it("falls back to completed AI at a validated site without guessing a pair", () => {
    const other = session({ session_id: "a", site_id: "other" });
    const sessions = [other, { ...standard, status: "running" as const }, fast, random];
    const sites = [site(), site({ site_id: "other", validated: false })];
    expect(resolveStory({ sites, sessions })).toEqual({
      replay: fast, search: fast, pair: null,
    });
    expect(resolveStory({ sites, sessions: [random] })).toEqual({
      replay: random, search: undefined, pair: null,
    });
    expect(resolveStory({ sites: [], sessions: [] })).toEqual({
      replay: undefined, search: undefined, pair: null,
    });
  });

  it("rejects mismatched limits and ignores dates when choosing an unpaired AI recording", () => {
    const other = session({
      session_id: "z",
      created_utc: "2027-01-01T00:00:00Z",
    });
    const changed = {
      ...standard, brief: { ...standard.brief, max_new_flooded_properties: 2 },
    };
    expect(resolveStory({ sites: [site()], sessions: [other, changed, fast] }))
      .toEqual({ replay: fast, search: fast, pair: null });
  });
});
