import { describe, expect, it } from "vitest";

import type { DataIndex, SiteManifest } from "../contracts";
import type { DataSource } from "../datasource";
import {
  attributionLines,
  attributionRoute,
  loadAttribution,
} from "./attribution";

function manifest(siteId: string, attribution: string[]): SiteManifest {
  return {
    site_id: siteId,
    attribution,
  } as unknown as SiteManifest;
}

function fakeSource(
  siteIds: string[],
  manifests: Record<string, SiteManifest | Error>,
  sessions: Record<string, { site_id: string } | Error> = {},
): DataSource {
  const index = {
    sites: siteIds.map((site_id) => ({ site_id })),
    sessions: [],
  } as unknown as DataIndex;
  return {
    mode: "replay",
    index: async () => index,
    manifest: async (siteId: string) => {
      const value = manifests[siteId];
      if (value instanceof Error) {
        throw value;
      }
      return value;
    },
    session: async (sessionId: string) => {
      const value = sessions[sessionId];
      if (value === undefined) {
        throw new Error("404");
      }
      if (value instanceof Error) {
        throw value;
      }
      return value;
    },
  } as unknown as DataSource;
}

describe("attributionLines", () => {
  it("keeps manifest strings in order and drops duplicates", () => {
    const ea =
      "Contains Environment Agency information © Environment Agency and/or database right";
    const os = "Contains OS data © Crown copyright and database right 2026";
    expect(
      attributionLines([
        manifest("a", [ea, os]),
        manifest("b", [" ", ea, "Other source"]),
      ]),
    ).toEqual([ea, os, "Other source"]);
  });
});

describe("loadAttribution", () => {
  it("collects attribution from every site manifest", async () => {
    const source = fakeSource(["ironbridge", "b"], {
      ironbridge: manifest("ironbridge", ["EA notice", "OS notice"]),
      b: manifest("b", ["EA notice"]),
    });
    expect(await loadAttribution(source)).toEqual(["EA notice", "OS notice"]);
  });

  it("skips a site whose manifest fails to load", async () => {
    const source = fakeSource(["ironbridge", "broken"], {
      ironbridge: manifest("ironbridge", ["EA notice"]),
      broken: new Error("404"),
    });
    expect(await loadAttribution(source)).toEqual(["EA notice"]);
  });

  it("shows only the route's site manifest on site routes", async () => {
    const source = fakeSource(["ironbridge", "bewdley"], {
      ironbridge: manifest("ironbridge", ["EA notice", "OS notice"]),
      bewdley: manifest("bewdley", ["Bewdley EA notice"]),
    });
    expect(
      await loadAttribution(source, attributionRoute("/new/bewdley", "")),
    ).toEqual(["Bewdley EA notice"]);
  });

  it("resolves session routes to their site's manifest", async () => {
    const source = fakeSource(
      ["ironbridge", "bewdley"],
      {
        ironbridge: manifest("ironbridge", ["EA notice", "OS notice"]),
        bewdley: manifest("bewdley", ["Bewdley EA notice"]),
      },
      {
        "s-bewdley": { site_id: "bewdley" },
        "hero-iron": { site_id: "ironbridge" },
        "race-a": { site_id: "bewdley" },
        "race-b": { site_id: "ironbridge" },
      },
    );
    expect(
      await loadAttribution(source, attributionRoute("/s/s-bewdley", "")),
    ).toEqual(["Bewdley EA notice"]);
    expect(
      await loadAttribution(source, attributionRoute("/hero/hero-iron", "")),
    ).toEqual(["EA notice", "OS notice"]);
    expect(
      await loadAttribution(
        source,
        attributionRoute("/race", "?a=race-a&b=race-b"),
      ),
    ).toEqual(["Bewdley EA notice", "EA notice", "OS notice"]);
  });

  it("keeps the index union on the landing and evidence pages", async () => {
    const source = fakeSource(["ironbridge", "bewdley"], {
      ironbridge: manifest("ironbridge", ["EA notice", "OS notice"]),
      bewdley: manifest("bewdley", ["EA notice", "Bewdley notice"]),
    });
    expect(
      await loadAttribution(source, attributionRoute("/", "")),
    ).toEqual(["EA notice", "OS notice", "Bewdley notice"]);
    expect(
      await loadAttribution(source, attributionRoute("/evidence", "")),
    ).toEqual(["EA notice", "OS notice", "Bewdley notice"]);
  });
});

describe("attributionRoute", () => {
  it("maps routes with a site to that site or its sessions", () => {
    expect(attributionRoute("/s/abc", "")).toEqual({
      kind: "sessions",
      sessionIds: ["abc"],
    });
    expect(attributionRoute("/new/bewdley", "")).toEqual({
      kind: "site",
      siteId: "bewdley",
    });
    expect(attributionRoute("/race", "?a=one&b=two")).toEqual({
      kind: "sessions",
      sessionIds: ["one", "two"],
    });
    expect(attributionRoute("/hero/abc", "")).toEqual({
      kind: "sessions",
      sessionIds: ["abc"],
    });
  });

  it("uses the index union everywhere else", () => {
    expect(attributionRoute("/", "")).toEqual({ kind: "index" });
    expect(attributionRoute("/evidence", "")).toEqual({ kind: "index" });
    expect(attributionRoute("/race", "")).toEqual({ kind: "index" });
    expect(attributionRoute("/unknown", "")).toEqual({ kind: "index" });
  });
});
