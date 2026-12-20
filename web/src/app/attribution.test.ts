import { describe, expect, it } from "vitest";

import type { DataIndex, SiteManifest } from "../contracts";
import type { DataSource } from "../datasource";
import { attributionLines, loadAttribution } from "./attribution";

function manifest(siteId: string, attribution: string[]): SiteManifest {
  return {
    site_id: siteId,
    attribution,
  } as unknown as SiteManifest;
}

function fakeSource(
  siteIds: string[],
  manifests: Record<string, SiteManifest | Error>,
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
});
