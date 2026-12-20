import { describe, expect, it } from "vitest";

import type { Brief, Event, RunMetrics, RunRecord, SessionInfo } from "../contracts";
import { recordedExamples } from "./data";
import { exampleDescription, exampleOrigin } from "./ReplayExamples";
import { cellsAlong, lineLength, snapToCell } from "./geometry";
import { crestFor, freeboardText, isBelowPeak, lineProfile } from "./profile";
import { draftReducer, emptyDraft, MAX_LINES, type DraftState } from "./draft";
import { buildRunRequest, buildStrengthenRequest } from "./request";
import {
  CREST_RAISES_M,
  distanceToLine,
  mergeParts,
  nearestTemplate,
  orderTemplates,
  parseTemplates,
  schemeLabel,
  templateName,
} from "./templates";
import {
  briefFailures,
  clusterBuildings,
  compareStates,
  peakFrameIndex,
  verdictLines,
  verdictSentence,
  windowLabel,
} from "./result";

// Bewdley's sim grid (sitepacks/bewdley/manifest.json).
const BEWDLEY = { rows: 160, cols: 176, dx: 8, x0: 377550, y_top: 276650 };

describe("snapToCell", () => {
  it("snaps to the containing 8 m cell centre", () => {
    expect(snapToCell(BEWDLEY, [377551, 276649])).toEqual([377554, 276646]);
    // Cell (row 137, col 121): x0 + 121.5·8, y_top − 137.5·8.
    expect(snapToCell(BEWDLEY, [378522.9, 275547.1])).toEqual([378522, 275550]);
  });
  it("returns null outside the grid", () => {
    expect(snapToCell(BEWDLEY, [377549.9, 276000])).toBeNull();
    expect(snapToCell(BEWDLEY, [377550 + 176 * 8, 276000])).toBeNull();
    expect(snapToCell(BEWDLEY, [378000, 276650 - 160 * 8])).toBeNull();
  });
});

describe("cellsAlong", () => {
  const tiny = { rows: 4, cols: 4, dx: 10, x0: 0, y_top: 40 };
  it("walks a horizontal line cell by cell with distances", () => {
    const hits = cellsAlong(tiny, [[5, 35], [35, 35]]);
    expect(hits.map((h) => h.cell)).toEqual([0, 1, 2, 3]);
    expect(hits.map((h) => Math.round(h.along * 1e9) / 1e9)).toEqual([0, 5, 15, 25]);
  });
  it("includes both side cells through a corner (all touched)", () => {
    const cells = cellsAlong(tiny, [[5, 35], [15, 25]]).map((h) => h.cell);
    expect(new Set(cells)).toEqual(new Set([0, 1, 4, 5]));
  });
  it("measures length", () => {
    expect(lineLength([[0, 0], [3, 4], [3, 10]])).toBe(11);
  });
});

describe("freeboard", () => {
  const tiny = { rows: 1, cols: 3, dx: 10, x0: 0, y_top: 10 };
  const dem = new Float32Array([21, 20, 23]);
  const hMax = new Float32Array([1.5, 2.25, 0]);
  it("takes the peak as max(h_max + z) over the cells water reached", () => {
    const p = lineProfile(tiny, dem, hMax, [[5, 5], [25, 5]])!;
    expect(p.peakMax).toBe(22.5); // the dry 23 m bank is tie-in ground, not water
    expect(p.wetPeakMin).toBe(22.25);
    expect(p.dry).toBe(false);
    expect(p.groundMin).toBe(20);
    expect(p.lengthM).toBe(20);
  });
  it("defaults the crest to peak + 0.5 m (WEB §4.7)", () => {
    expect(crestFor(23.11, 0.5)).toBe(23.61);
    expect(crestFor(22.6, -0.2)).toBe(22.4);
  });
  it("words the freeboard and flags a crest below the peak", () => {
    expect(freeboardText(0.4)).toEqual({ value: "0.4", relation: "above the peak here" });
    expect(freeboardText(-0.2)).toEqual({ value: "0.2", relation: "below the peak here" });
    expect(isBelowPeak(-0.1)).toBe(true);
    expect(isBelowPeak(0)).toBe(false);
  });
});

describe("draftReducer", () => {
  const add = (s: DraftState, x: number) => draftReducer(s, { type: "add", xy: [x, 0], kind: "wall" });
  it("adds vertices, ignores the double-click duplicate, finishes", () => {
    let s = add(add(add(emptyDraft, 1), 2), 2);
    expect(s.lines[0]!.coords).toEqual([[1, 0], [2, 0]]);
    s = draftReducer(s, { type: "finish" });
    expect(s.activeId).toBeNull();
    s = add(s, 9); // a new line starts
    expect(s.lines).toHaveLength(2);
  });
  it("drops a one-point line on finish and on Esc", () => {
    expect(draftReducer(add(emptyDraft, 1), { type: "finish" }).lines).toEqual([]);
    expect(draftReducer(add(add(emptyDraft, 1), 2), { type: "cancel" }).lines).toEqual([]);
  });
  it("moves, removes vertices and undoes", () => {
    let s = draftReducer(add(add(add(emptyDraft, 1), 2), 3), { type: "finish" });
    s = draftReducer(s, { type: "move", lineId: "L1", index: 1, xy: [5, 5], commit: true });
    expect(s.lines[0]!.coords[1]).toEqual([5, 5]);
    s = draftReducer(s, { type: "removeVertex" });
    expect(s.lines[0]!.coords).toEqual([[1, 0], [3, 0]]);
    s = draftReducer(draftReducer(s, { type: "undo" }), { type: "undo" });
    expect(s.lines[0]!.coords).toEqual([[1, 0], [2, 0], [3, 0]]);
  });
  it("caps lines at the scheme's 6-element limit", () => {
    let s = emptyDraft;
    for (let i = 0; i < MAX_LINES + 1; i++) s = draftReducer(add(add(s, i * 10), i * 10 + 1), { type: "finish" });
    expect(s.lines).toHaveLength(MAX_LINES);
  });
  it("clamps freeboard to 0.1 m steps", () => {
    const s = draftReducer(add(emptyDraft, 1), { type: "freeboard", value: 0.43 });
    expect(s.lines[0]!.freeboardM).toBe(0.4);
  });
});

const BRIEF: Brief = {
  site_id: "bewdley",
  event_id: "nov2000",
  climate_uplift_pct: 0,
  budget_gbp: 15_000_000,
  priority_areas: ["beales_corner", "severnside_north", "severnside_south"],
  max_new_flooded_properties: 0,
  max_downstream_rise_m: 0.05,
  notes: "",
};

describe("buildRunRequest", () => {
  it("sends user polyline elements on the screen window with the brief", () => {
    const req = buildRunRequest(
      BRIEF,
      [{ line: { id: "L1", kind: "wall", coords: [[378522, 275550], [378578, 275550]], freeboardM: 0.5 }, crestMAod: 23.1 }],
      1,
    );
    expect(req).toMatchObject({
      site_id: "bewdley",
      event_id: "nov2000",
      window: "screen",
      climate_uplift_pct: 0,
      brief: BRIEF,
      scheme: {
        origin: { kind: "user" },
        polyline_elements: [
          { kind: "wall", coords: [[378522, 275550], [378578, 275550]], crest_m_aod: 23.1, source: "user" },
        ],
      },
    });
    expect(req.scheme.bank_elements).toBeUndefined();
  });
  it("refuses an empty or one-point line", () => {
    expect(() => buildRunRequest(BRIEF, [], 1)).toThrow();
    expect(() =>
      buildRunRequest(BRIEF, [{ line: { id: "L1", kind: "wall", coords: [[0, 0]], freeboardM: 0 }, crestMAod: 1 }], 1),
    ).toThrow();
  });
});

describe("existing defences (templates)", () => {
  // Shapes from sitepacks/bewdley/defences_ea.geojson (severnside_north): 78462 → 164677 (reversed) → 77860.
  const ea = {
    features: [
      { properties: { asset_id: "164677", kind: "wall", crest_m_aod: 23.3, line_id: "severnside_north" },
        geometry: { type: "MultiLineString" as const, coordinates: [[[378572.3, 275541.6], [378559.1, 275525.7]]] } },
      { properties: { asset_id: "77860", kind: "demountable", crest_m_aod: 23.3, line_id: "severnside_north" },
        geometry: { type: "MultiLineString" as const, coordinates: [[[378572.3, 275541.6], [378590, 275520], [378706.1, 275416.4]]] } },
      { properties: { asset_id: "78462", kind: "wall", crest_m_aod: 23.63, line_id: "severnside_north" },
        geometry: { type: "MultiLineString" as const, coordinates: [[[378531.1, 275492.9], [378559.1, 275525.7]]] } },
      { properties: { asset_id: "794671", kind: "demountable", crest_m_aod: 22.9, line_id: null },
        geometry: { type: "MultiLineString" as const, coordinates: [[[0, 0], [1, 1]]] } },
    ],
  };
  it("merges constituent assets into one connected line in order", () => {
    expect(mergeParts([[[0, 0], [1, 0]], [[2, 0], [1, 0]], [[2, 0], [3, 0]]])).toEqual([
      [[0, 0], [1, 0], [2, 0], [3, 0]],
    ]);
  });
  it("groups EA features by line_id and keeps crest range and length", () => {
    const lines = parseTemplates(ea as unknown as Parameters<typeof parseTemplates>[0]);
    expect(lines).toHaveLength(1);
    const line = lines[0]!;
    expect(line.id).toBe("severnside_north");
    // One connected chain from one grid end to the other (direction is arbitrary).
    expect(new Set([line.coords[0]!.join(), line.coords.at(-1)!.join()])).toEqual(
      new Set(["378531.1,275492.9", "378706.1,275416.4"]),
    );
    expect(line.coords).toHaveLength(5);
    expect(line.crestMinM).toBe(23.3);
    expect(line.crestMaxM).toBe(23.63);
    const parts = ea.features.filter((f) => f.properties.line_id !== null).flatMap((f) => f.geometry.coordinates);
    const expected = parts.reduce(
      (s, part) => s + part.slice(1).reduce((a, p, i) => a + Math.hypot(p[0]! - part[i]![0]!, p[1]! - part[i]![1]!), 0),
      0,
    );
    expect(line.lengthM).toBeCloseTo(expected, 6);
  });
  it("names lines from the manifest areas", () => {
    const areas = [
      { id: "severnside_north", name: "Severnside North", building_count: 10, property_count: 58, bank: "right" as const, chainage_m: [0, 1] as [number, number] },
      { id: "beales_corner", name: "Beales Corner", building_count: 9, property_count: 34, bank: "left" as const, chainage_m: [0, 1] as [number, number] },
    ];
    expect(templateName("severnside_north", areas)).toBe("Severnside North");
    expect(templateName("beales_corner_north", areas)).toBe("Beales Corner North");
  });
  it("finds the nearest line to a terrain click within 40 m", () => {
    const lines = [
      { id: "a", coords: [[0, 0], [100, 0]] as [number, number][], lengthM: 100, crestMinM: 0, crestMaxM: 0 },
      { id: "b", coords: [[0, 30], [100, 30]] as [number, number][], lengthM: 100, crestMinM: 0, crestMaxM: 0 },
    ];
    expect(distanceToLine([50, 10], lines[0]!.coords)).toBeCloseTo(10, 9);
    expect(nearestTemplate([50, 10], lines)?.template.id).toBe("a");
    expect(nearestTemplate([50, 22], lines)?.template.id).toBe("b");
    expect(nearestTemplate([50, 200], lines)).toBeNull();
    // The Bewdley pack parses to one connected line per EA line_id.
    expect(parseTemplates(ea as unknown as Parameters<typeof parseTemplates>[0])[0]!.id).toBe("severnside_north");
  });
  it("orders lines in the brief's priority areas first", () => {
    const lines = [
      { id: "beales_corner_north", coords: [], lengthM: 0, crestMinM: 0, crestMaxM: 0 },
      { id: "severnside_north", coords: [], lengthM: 0, crestMinM: 0, crestMaxM: 0 },
    ];
    const order = orderTemplates(lines, { ...BRIEF, priority_areas: ["beales_corner"] }).map((l) => l.id);
    expect(order).toEqual(["beales_corner_north", "severnside_north"]);
  });
  it("builds a template scheme within the contract's 0–0.5 m, 0.1 m steps", () => {
    expect([...CREST_RAISES_M]).toEqual([0, 0.1, 0.2, 0.3, 0.4, 0.5]);
    const areas = [
      { id: "severnside_north", name: "Severnside North", building_count: 10, property_count: 58, bank: "right" as const, chainage_m: [0, 1] as [number, number] },
      { id: "severnside_south", name: "Severnside South", building_count: 1, property_count: 23, bank: "right" as const, chainage_m: [0, 1] as [number, number] },
    ];
    const req = buildStrengthenRequest(
      BRIEF,
      [{ id: "severnside_north", raiseM: 0.1 }, { id: "severnside_south", raiseM: 0.1 }],
      areas,
      1,
    );
    expect(req).toMatchObject({
      site_id: "bewdley",
      event_id: "nov2000",
      window: "screen",
      brief: BRIEF,
      scheme: {
        label: "Severnside North and Severnside South raised 0.1 m",
        origin: { kind: "user" },
        template_elements: [
          { template_id: "severnside_north", crest_raise_m: 0.1 },
          { template_id: "severnside_south", crest_raise_m: 0.1 },
        ],
      },
    });
    expect(req.scheme.polyline_elements).toBeUndefined();
    expect(() => buildStrengthenRequest(BRIEF, [], areas, 1)).toThrow();
    expect(() => buildStrengthenRequest(BRIEF, [{ id: "severnside_north", raiseM: 0.15 }], areas, 1)).toThrow();
    expect(() => buildStrengthenRequest(BRIEF, [{ id: "severnside_north", raiseM: 0.6 }], areas, 1)).toThrow();
    expect(schemeLabel([{ id: "severnside_north", raiseM: 0.1 }, { id: "severnside_south", raiseM: 0.3 }], areas)).toBe(
      "Severnside North and Severnside South raised 0.1–0.3 m",
    );
  });
});

// Recorded run r08-s0-1 (session 40173eee…): 81 protected, 21 newly flooded, £12.75M, infeasible.
const R08: RunMetrics = {
  properties_affected: 128,
  properties_flooded: 103,
  properties_protected: 81,
  priority_protected: 81,
  properties_newly_flooded: 21,
  newly_wet_area_m2: 7168,
  deeper_area_m2: 218496,
  downstream_stage_change_m: -0.0012357943309666553,
  cost_gbp: 12_750_000,
  damage_gbp: 1324626.76455756,
  damage_avoided_gbp: 1305521.9223116687,
  benefit_cost_ratio: 0.10239387625973873,
  within_budget: true,
  feasible: false,
  score: 96.7164,
  mass_error_pct: 0.02422438990677656,
  csi: null,
};

describe("result mapping", () => {
  const buildings = [
    { id: 1, units: 10, area_id: "severnside_north", centroid: [0, 0] as [number, number] },
    { id: 2, units: 5, area_id: null, centroid: [50, 0] as [number, number] },
    { id: 3, units: 0, area_id: null, centroid: [60, 0] as [number, number] },
    { id: 4, units: 2, area_id: null, centroid: [1000, 0] as [number, number] },
  ];
  it("classifies kept, newly and still flooded; outbuildings stay neutral", () => {
    const { withLine, without } = compareStates(buildings, [2, 3, 4], [1, 2, 3]);
    expect([...withLine]).toEqual([[1, "kept"], [2, "flooded"], [4, "newly"]]);
    expect([...without]).toEqual([[1, "flooded"], [2, "flooded"]]);
  });
  it("words the verdict from the metrics", () => {
    expect(verdictLines(R08)).toEqual({ dry: "81 stay dry.", instead: "21 flood instead." });
    expect(verdictLines({ ...R08, properties_protected: 0, properties_newly_flooded: 1 })).toEqual({
      dry: "None stay dry.",
      instead: "1 floods instead.",
    });
  });
  it("explains the trade-off with area names", () => {
    const { withLine } = compareStates(buildings, [2, 4], [1, 2]);
    const areas = [
      { id: "severnside_north", name: "Severnside North", building_count: 10, property_count: 58, bank: "right" as const, chainage_m: [0, 1] as [number, number] },
    ];
    expect(verdictSentence(R08, withLine, buildings, areas)).toBe(
      "Your line keeps 81 properties dry in Severnside North but pushes water onto 1 building elsewhere: 21 properties that stayed dry with no defence.",
    );
  });
  it("lists every broken brief rule (IMPACTS §5)", () => {
    expect(briefFailures(R08, BRIEF)).toEqual(["no new flooding allowed"]);
    expect(
      briefFailures({ ...R08, within_budget: false, cost_gbp: 19.6e6, downstream_stage_change_m: 0.08 }, BRIEF),
    ).toEqual(["no new flooding allowed", "over the £15M budget", "raises the river downstream by 0.08 m (limit 0.05 m)"]);
    expect(briefFailures({ ...R08, properties_newly_flooded: 0, feasible: true }, BRIEF)).toEqual([]);
  });
  it("clusters nearby buildings, largest first", () => {
    const clusters = clusterBuildings(buildings.filter((b) => b.units > 0), 120);
    expect(clusters.map((c) => c.ids)).toEqual([[1, 2], [4]]);
    expect(clusters[0]!.units).toBe(15);
  });
});

describe("replay examples", () => {
  const rec = (run_id: string, protectedN: number, newly: number, extra: Partial<RunRecord> = {}): RunRecord =>
    ({
      run_id,
      window: "screen",
      simulated: true,
      frames_file: `runs/${run_id}.blf.gz`,
      metrics: { ...R08, properties_protected: protectedN, properties_newly_flooded: newly },
      scheme: { scheme_id: run_id, label: "Severnside North + South templates, 0.1 m raise", origin: { kind: "ai", round: 8 } },
      event_id: "nov2000",
      ...extra,
    }) as RunRecord;
  it("picks by most kept dry, one per outcome, never baselines or verify runs", () => {
    const records = new Map(
      [
        rec("b-nothing", 0, 0),
        rec("v-r08-s0-1", 81, 21, { window: "full" }),
        rec("r08-s0-1", 81, 21),
        rec("r06-s0-0", 107, 22),
        rec("r07-s0-0", 107, 22),
        rec("r08-s2-3", 0, 0),
        rec("x0001", 5, 0, { simulated: false }),
      ].map((r) => [r.run_id, r]),
    );
    expect(recordedExamples(records).map((r) => r.run_id)).toEqual(["r06-s0-0", "r08-s0-1", "r08-s2-3"]);
  });
  it("says exactly what a recorded example is", () => {
    const session = { arm: { arm_id: "ultrafast" }, created_utc: "2026-12-19T12:48:56Z" } as SessionInfo;
    expect(exampleDescription(rec("r08-s0-1", 81, 21), session)).toBe(
      "Severnside North + South templates, 0.1 m raise, proposed by the Ultra-fast model. Recorded on 19 Dec 2026, replayed here exactly.",
    );
    expect(exampleOrigin(rec("r08-s0-1", 81, 21), session).eyebrow).toBe("Recorded example · AI proposal, round 8");
  });
});

describe("window and time", () => {
  const event = {
    start_utc: "2000-10-31T22:00:00Z",
    peak_utc: "2000-11-02T11:00:00Z",
    screen_window: { start_s: 115200, end_s: 136800 },
  } as Event;
  it("labels the Nov 2000 screen window", () => {
    expect(windowLabel(event, event.screen_window)).toBe("06:00–12:00 Thu 2 Nov");
  });
  it("finds the peak frame (11:00 is 5 h into the window)", () => {
    const times = Array.from({ length: 12 }, (_, i) => (i + 1) * 1800);
    expect(peakFrameIndex(event, event.screen_window, times)).toBe(9);
  });
});
