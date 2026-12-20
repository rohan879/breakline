import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import {
  parseBuildingsGeoJson,
  wallBuildingStatuses,
  type BuildingStatus,
} from "./buildingStatus";

interface RecordedRun {
  flooded_buildings: number[];
  metrics: {
    properties_flooded: number;
    properties_protected: number;
    properties_newly_flooded: number;
  };
}

// Logged by a real Bewdley session (see the file's `source`).
const recorded = JSON.parse(
  readFileSync(
    fileURLToPath(
      new URL("../lib/__fixtures__/bewdley-flooded-buildings.json", import.meta.url),
    ),
    "utf8",
  ),
) as { units: number[]; runs: Record<string, RecordedRun> };

function unitsWith(
  statuses: BuildingStatus[],
  status: BuildingStatus,
): number {
  return statuses.reduce(
    (sum, s, i) => (s === status ? sum + recorded.units[i]! : sum),
    0,
  );
}

describe("wallBuildingStatuses (WEB §4.1 from RunRecord.flooded_buildings)", () => {
  it("protected = do-nothing only, newly flooded = run only, flooded = both", () => {
    const units = [1, 1, 1, 1];
    expect(wallBuildingStatuses(units, [1, 2], [0, 1])).toEqual([
      "protected",
      "flooded",
      "newly_flooded",
      "none",
    ]);
  });

  it("leaves buildings with units = 0 uncoloured", () => {
    // 0 would be protected, 1 flooded, 2 newly flooded, if they had units.
    expect(wallBuildingStatuses([0, 0, 0, 2], [1, 2, 3], [0, 1, 3])).toEqual([
      "none",
      "none",
      "none",
      "flooded",
    ]);
  });

  it("shows no status for a run logged without the field", () => {
    expect(wallBuildingStatuses([1, 1], undefined, [0])).toBeNull();
    expect(wallBuildingStatuses([1, 1], null, [0])).toBeNull();
  });

  it("shows only flooded when the do-nothing run has no list", () => {
    expect(wallBuildingStatuses([1, 1], [1], undefined)).toEqual([
      "none",
      "flooded",
    ]);
  });

  it("rejects an index outside buildings.geojson", () => {
    expect(() => wallBuildingStatuses([1, 1], [2], [])).toThrow(/building 2/);
  });

  it("reproduces the logged property counts of recorded Bewdley runs (IMPACTS §2)", () => {
    const doNothing = recorded.runs["b-nothing"]!;
    // Recorded lists include units = 0 buildings, so the rule is exercised.
    expect(
      doNothing.flooded_buildings.some((i) => recorded.units[i] === 0),
    ).toBe(true);

    for (const [runId, run] of Object.entries(recorded.runs)) {
      const statuses = wallBuildingStatuses(
        recorded.units,
        run.flooded_buildings,
        doNothing.flooded_buildings,
      )!;
      const counts = {
        protected: unitsWith(statuses, "protected"),
        newly: unitsWith(statuses, "newly_flooded"),
        flooded:
          unitsWith(statuses, "flooded") + unitsWith(statuses, "newly_flooded"),
      };
      expect(counts, runId).toEqual({
        protected: run.metrics.properties_protected,
        newly: run.metrics.properties_newly_flooded,
        flooded: run.metrics.properties_flooded,
      });
    }
    // Do nothing: 163 flooded properties (WEB §4.1 quotes 163 recorded).
    expect(doNothing.metrics.properties_flooded).toBe(163);
    // The recorded set covers protected and newly flooded buildings at once.
    expect(recorded.runs["r01-s3-0"]!.metrics).toMatchObject({
      properties_protected: 26,
      properties_newly_flooded: 21,
    });
  });
});

describe("parseBuildingsGeoJson", () => {
  const feature = (id: number, units: number) => ({
    type: "Feature",
    properties: { id, units, ground_m_aod: 18.682 },
    geometry: {
      type: "Polygon",
      coordinates: [[[319, 215], [329, 215], [329, 225], [319, 215]]],
    },
  });

  it("reads id, units and geometry", () => {
    const parsed = parseBuildingsGeoJson({
      type: "FeatureCollection",
      features: [feature(0, 2), feature(1, 0)],
    });
    expect(parsed.map((b) => [b.id, b.units, b.geometry.type])).toEqual([
      [0, 2, "Polygon"],
      [1, 0, "Polygon"],
    ]);
  });

  it("rejects ids that are not the feature index (flooded_buildings are indices)", () => {
    expect(() =>
      parseBuildingsGeoJson({
        type: "FeatureCollection",
        features: [feature(7, 1)],
      }),
    ).toThrow(/feature 0 has id 7/);
  });
});
