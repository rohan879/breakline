import { describe, expect, it } from "vitest";

import type { DataIndex, SessionInfo, SiteSummary } from "../contracts";
import {
  armLabel,
  csiLabel,
  formatUtcDate,
  racePair,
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

  it("finds the race pair from sessions titled race:<pair>", () => {
    const index: DataIndex = {
      sites: [site()],
      sessions: [
        session({ session_id: "solo", title: "race:b1" }),
        session({ session_id: "x", title: "B1 showcase" }),
        session({ session_id: "fast", title: "race:b1" }),
        session({ session_id: "slow", title: "race:b1" }),
      ],
    };
    expect(racePair(index)).toEqual({ a: "solo", b: "fast" });
    expect(
      racePair({ sites: [site()], sessions: [session({ title: "race:b1" })] }),
    ).toBeNull();
    expect(racePair({ sites: [site()], sessions: [] })).toBeNull();
  });

  it("groups race sessions by the race:<pair> token inside different titles", () => {
    const index: DataIndex = {
      sites: [site()],
      sessions: [
        session({ session_id: "x", title: "B1 showcase" }),
        session({ session_id: "fast", title: "race:b1 ULTRA-FAST" }),
        session({ session_id: "other", title: "race:b2 standard" }),
        session({ session_id: "slow", title: "B1 race:b1 standard" }),
      ],
    };
    expect(racePair(index)).toEqual({ a: "fast", b: "slow" });
  });
});
