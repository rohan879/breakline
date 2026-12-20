import { describe, expect, it } from "vitest";

import type { RunRecord } from "../contracts";
import { runGeoJson, runJson, toRunRecord } from "./export";

function record(): RunRecord {
  return {
    run_id: "r03-s1-0",
    scheme: {
      scheme_id: "r03-s1-0",
      label: "Setback wall",
      rationale: "Keeps water off the High Street.",
      origin: {
        kind: "ai",
        strategist: "setback",
        model: "accounts/fireworks/models/deepseek-v4p1-flash-1214",
        round: 3,
        parent_ids: ["r02-s1-0"],
      },
    },
    event_id: "nov2000",
    window: "screen",
    simulated: true,
    metrics: null,
    element_stats: [
      {
        index: 0,
        kind: "wall",
        length_m: 40,
        mean_height_m: 1.2,
        max_height_m: 1.5,
        footprint_cells: 9,
        // The compiler's line, tie-ins included; export must not recompute it.
        line: [
          [378800.5, 275400.25],
          [378820.5, 275410.25],
          [378840.5, 275420.25],
        ],
      },
      {
        index: 1,
        kind: "demountable",
        template_id: "severnside_south",
        length_m: 120,
        mean_height_m: 0.8,
        max_height_m: 1.0,
        footprint_cells: 24,
        line: [
          [378860, 275430],
          [378900, 275430],
        ],
      },
      {
        index: 2,
        kind: "embankment",
        length_m: 20,
        mean_height_m: 1.0,
        max_height_m: 1.0,
        footprint_cells: 5,
      },
    ],
    diagnostics: [],
    frames_file: "sessions/s/runs/r03-s1-0.blf.gz",
    flooded_buildings: [1, 2],
  };
}

describe("run exports (WEB §4.2)", () => {
  it("writes one LineString feature per element line, coordinates unchanged", () => {
    const parsed = JSON.parse(runGeoJson(record())) as {
      type: string;
      crs: { type: string; properties: { name: string } };
      features: {
        type: string;
        geometry: { type: string; coordinates: [number, number][] };
        properties: Record<string, unknown>;
      }[];
    };
    expect(parsed.type).toBe("FeatureCollection");
    expect(parsed.crs.properties.name).toBe("EPSG:27700");
    expect(parsed.features).toHaveLength(2);
    expect(parsed.features[0]?.type).toBe("Feature");
    expect(parsed.features[0]?.geometry).toEqual({
      type: "LineString",
      coordinates: [
        [378800.5, 275400.25],
        [378820.5, 275410.25],
        [378840.5, 275420.25],
      ],
    });
    expect(parsed.features[0]?.properties).toMatchObject({
      run_id: "r03-s1-0",
      scheme_id: "r03-s1-0",
      label: "Setback wall",
      index: 0,
      element: "E1",
      kind: "wall",
      length_m: 40,
      mean_height_m: 1.2,
      max_height_m: 1.5,
      footprint_cells: 9,
    });
    expect(parsed.features[1]?.properties).toMatchObject({
      index: 1,
      element: "E2",
      kind: "demountable",
      template_id: "severnside_south",
    });
    // Element 2 has no line and is not exported.
    expect(parsed.features.some((f) => f.properties.index === 2)).toBe(false);
  });

  it("exports the RunRecord as JSON", () => {
    const parsed = JSON.parse(runJson(record())) as RunRecord;
    expect(parsed).toEqual(record());
  });

  it("strips the view's timing fields so the export is the RunRecord", () => {
    const viewRun = { ...record(), t: 12.5, round: 3 };
    const stripped = toRunRecord(viewRun);
    expect("t" in stripped).toBe(false);
    expect("round" in stripped).toBe(false);
    expect(stripped).toEqual(record());
  });

  it("writes an empty FeatureCollection when the run has no element stats", () => {
    const bare = { ...record(), element_stats: undefined };
    expect(JSON.parse(runGeoJson(bare)).features).toEqual([]);
  });
});
