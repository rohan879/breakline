import { describe, expect, it } from "vitest";

import type { ElementStats, RunRecord, Scheme } from "../contracts";
import { CAPTURE_DURATION_S, captureTime } from "./capture";
import { defenceSegments } from "./defences";
import { downsampleMean, readFloat32Grid, sampleBilinear } from "./grid";
import { elementCrests, resolveRuns } from "./runs";
import { cappedPixelRatio } from "./scene";
import {
  buildingStatuses,
  STATUS_FLOODED,
  STATUS_NONE,
  STATUS_PROTECTED,
} from "./status";
import {
  blendDepths,
  frameBlend,
  hiddenWaterZ,
  RAMP_ALPHA_DEEP,
  RAMP_ALPHA_SHALLOW,
  rampAlpha,
  rampColor,
  waterVertexZ,
} from "./water";

const scheme = (over: Partial<Scheme> = {}): Scheme => ({
  scheme_id: "x",
  label: "x",
  origin: { kind: "random" } as Scheme["origin"],
  ...over,
});

const record = (run_id: string, window: "screen" | "full"): RunRecord =>
  ({
    run_id,
    window,
    scheme: scheme(),
    event_id: "nov2000",
    simulated: true,
    metrics: null,
  }) as RunRecord;

describe("grid", () => {
  it("downsamples the Bewdley render grid ×2 to 352 × 320 vertices by block mean", () => {
    const rows = 640;
    const cols = 704;
    const data = new Float32Array(rows * cols);
    data[0] = 1;
    data[1] = 2;
    data[cols] = 3;
    data[cols + 1] = 6;
    const out = downsampleMean({ data, rows, cols }, 2);
    expect([out.rows, out.cols]).toEqual([320, 352]);
    expect(out.data[0]).toBe(3);
    expect(out.data[1]).toBe(0);
  });

  it("rejects grids not divisible by the factor", () => {
    expect(() =>
      downsampleMean({ data: new Float32Array(15), rows: 3, cols: 5 }, 2),
    ).toThrow(/not divisible/);
  });

  it("reads little-endian float32 grids and checks their size", () => {
    const buffer = new ArrayBuffer(8);
    new DataView(buffer).setFloat32(4, 21.5, true);
    expect(Array.from(readFloat32Grid(buffer, 1, 2, "dem"))).toEqual([0, 21.5]);
    expect(() => readFloat32Grid(buffer, 2, 2, "dem")).toThrow(/16 bytes/);
  });

  it("samples bilinearly between cell centres with row 0 = north (CONTRACTS §1)", () => {
    // 2 × 2 grid of 10 m cells from (0, 20): centres at x 5, 15 and y 15, 5.
    const grid = { rows: 2, cols: 2, dx: 10, x0: 0, y_top: 20 };
    const raster = { data: new Float32Array([0, 10, 20, 30]), rows: 2, cols: 2 };
    expect(sampleBilinear(raster, grid, 5, 15)).toBe(0); // north-west centre
    expect(sampleBilinear(raster, grid, 15, 5)).toBe(30); // south-east centre
    expect(sampleBilinear(raster, grid, 10, 10)).toBe(15);
    expect(sampleBilinear(raster, grid, 0, 20)).toBe(0); // clamps inside the bbox
    expect(sampleBilinear(raster, grid, -1, 10)).toBeNull();
    expect(sampleBilinear(raster, grid, 10, 20.5)).toBeNull();
  });
});

describe("building status (from logged flooded_buildings)", () => {
  // units per building index: 0 is an outbuilding.
  const units = [1, 2, 0, 1, 3];

  it("marks protected = flooded in the do-nothing reference, not in the run; outbuildings never count", () => {
    const run = [0, 2];
    const reference = [0, 1, 2];
    expect(Array.from(buildingStatuses(units, run, reference))).toEqual([
      STATUS_FLOODED, // flooded in both
      STATUS_PROTECTED, // flooded only in do-nothing
      STATUS_NONE, // outbuilding
      STATUS_NONE, // never flooded
      STATUS_NONE,
    ]);
    // Newly flooded (not in the reference) is flooded.
    expect(Array.from(buildingStatuses(units, [4], reference))).toEqual([
      STATUS_PROTECTED,
      STATUS_PROTECTED,
      STATUS_NONE,
      STATUS_NONE,
      STATUS_FLOODED,
    ]);
    expect(Array.from(buildingStatuses(units, run, null))).toEqual([
      STATUS_FLOODED,
      STATUS_NONE,
      STATUS_NONE,
      STATUS_NONE,
      STATUS_NONE,
    ]);
  });

  it("rejects indices outside buildings.geojson", () => {
    expect(() => buildingStatuses(units, [5], null)).toThrow(/not in buildings/);
  });
});

describe("water (WEB §7)", () => {
  it("places vertices at z + h where h ≥ 0.05 m, else at the hidden height", () => {
    expect(waterVertexZ(20, 0.05, 19)).toBeCloseTo(20.05);
    expect(waterVertexZ(20, 0.049, 19)).toBe(19);
    expect(waterVertexZ(20, 0, 19)).toBe(19);
  });

  it("hides dry vertices 1 m below the lowest sim or render DEM within one sim cell", () => {
    // 2 × 2 sim cells refined ×2 → 4 × 4 render cells.
    const sim = { data: new Float32Array([10, 10, 10, 10]), rows: 2, cols: 2 };
    const render = {
      data: new Float32Array([
        12, 12, 12, 12,
        12, 12, 12, 12,
        12, 12, 12, 12,
        12, 12, 12, 8.5,
      ]),
      rows: 4,
      cols: 4,
    };
    // Every vertex is within one sim cell of the 8.5 m render cell: 8.5 − 1.
    expect(Array.from(hiddenWaterZ(sim, render))).toEqual([7.5, 7.5, 7.5, 7.5]);
    render.data[15] = 12;
    // Without it the sim DEM is lowest: z − 1.
    expect(Array.from(hiddenWaterZ(sim, render))).toEqual([9, 9, 9, 9]);
    expect(() =>
      hiddenWaterZ(sim, { data: new Float32Array(9), rows: 3, cols: 3 }),
    ).toThrow(/integer factor/);
  });

  it("interpolates linearly between frame times and clamps outside them", () => {
    const times = [3600, 7200, 10800];
    expect(frameBlend(times, 0)).toEqual({ i0: 0, i1: 0, a: 0 });
    expect(frameBlend(times, 3600)).toEqual({ i0: 0, i1: 0, a: 0 });
    expect(frameBlend(times, 5400)).toEqual({ i0: 0, i1: 1, a: 0.5 });
    expect(frameBlend(times, 7200)).toEqual({ i0: 1, i1: 2, a: 0 });
    expect(frameBlend(times, 9000)).toEqual({ i0: 1, i1: 2, a: 0.5 });
    expect(frameBlend(times, 99999)).toEqual({ i0: 2, i1: 2, a: 0 });
    expect(() => frameBlend([], 0)).toThrow();
  });

  it("decodes and blends quantised depths (d = q × 0.05)", () => {
    const out = blendDepths(
      new Uint8Array([0, 20, 255]),
      new Uint8Array([10, 0, 255]),
      0.25,
      0.05,
      new Float32Array(3),
    );
    expect(out[0]).toBeCloseTo(0.125);
    expect(out[1]).toBeCloseTo(0.75);
    expect(out[2]).toBeCloseTo(12.75);
  });

  it("ramps #9ecae1 at 0.05 m to #08306b at 3 m and beyond", () => {
    const hex = (c: [number, number, number]) =>
      c.map((v) => Math.round(v * 255).toString(16).padStart(2, "0")).join("");
    expect(hex(rampColor(0.05))).toBe("9ecae1");
    expect(hex(rampColor(0))).toBe("9ecae1");
    expect(hex(rampColor(3))).toBe("08306b");
    expect(hex(rampColor(12.75))).toBe("08306b");
  });

  it("ramps opacity from shallow to deep, clamped at the ends", () => {
    expect(rampAlpha(0)).toBe(RAMP_ALPHA_SHALLOW);
    expect(rampAlpha(0.05)).toBe(RAMP_ALPHA_SHALLOW);
    expect(rampAlpha(12.75)).toBe(RAMP_ALPHA_DEEP);
    expect(rampAlpha(1.5)).toBeCloseTo((RAMP_ALPHA_SHALLOW + RAMP_ALPHA_DEEP) / 2);
    expect(RAMP_ALPHA_SHALLOW).toBeLessThan(RAMP_ALPHA_DEEP);
  });
});

describe("runs", () => {
  const records = (...runs: RunRecord[]) =>
    new Map(runs.map((r) => [r.run_id, r]));

  it("falls back from v-b-nothing to the screen-window b-nothing", () => {
    const resolved = resolveRuns(
      records(record("b-nothing", "screen")),
      "v-b-nothing",
      null,
    );
    expect(resolved.primary.run_id).toBe("b-nothing");
    expect(resolved.fellBack).toBe(true);
    expect(resolved.primaryReference).toBeNull();
  });

  it("uses v-b-nothing when present and measures a verified scheme against it", () => {
    const resolved = resolveRuns(
      records(
        record("b-nothing", "screen"),
        record("v-b-nothing", "full"),
        record("v-x0056", "full"),
      ),
      "v-b-nothing",
      "v-x0056",
    );
    expect(resolved.primary.run_id).toBe("v-b-nothing");
    expect(resolved.fellBack).toBe(false);
    expect(resolved.compare?.run_id).toBe("v-x0056");
    expect(resolved.compareReference?.run_id).toBe("v-b-nothing");
  });

  it("refuses a compare without a do-nothing run of the scheme's window", () => {
    expect(() =>
      resolveRuns(
        records(record("b-nothing", "screen"), record("v-x0056", "full")),
        "v-b-nothing",
        "v-x0056",
      ),
    ).toThrow(/no full-window do-nothing run/);
  });

  it("keeps do-nothing on the left of a compare (WEB §7)", () => {
    expect(() =>
      resolveRuns(
        records(
          record("v-b-nothing", "full"),
          record("v-x0007", "full"),
          record("x0056", "screen"),
        ),
        "v-x0007",
        "x0056",
      ),
    ).toThrow(/do-nothing on the left/);
  });

  it("does not measure a single scheme against a do-nothing run of another window", () => {
    const resolved = resolveRuns(
      records(record("b-nothing", "screen"), record("v-x0056", "full")),
      "v-x0056",
      null,
    );
    expect(resolved.primaryReference).toBeNull();
  });

  it("pairs a screen-window scheme with the screen-window do-nothing", () => {
    const resolved = resolveRuns(
      records(
        record("b-nothing", "screen"),
        record("v-b-nothing", "full"),
        record("r03-s1-1", "screen"),
      ),
      "v-b-nothing",
      "r03-s1-1",
    );
    expect(resolved.primary.run_id).toBe("b-nothing");
    expect(resolved.compareReference?.run_id).toBe("b-nothing");
  });

  it("errors on unknown runs", () => {
    expect(() => resolveRuns(records(), "v-b-nothing", null)).toThrow(
      /v-b-nothing is not in this session/,
    );
    expect(() =>
      resolveRuns(records(record("b-nothing", "screen")), "b-nothing", "x9"),
    ).toThrow(/x9 is not in this session/);
  });

  it("orders crests bank, polyline, template (CONTRACTS §4)", () => {
    const s = scheme({
      bank_elements: [
        { kind: "wall", bank: "left", setback_m: 0, from_ch_m: 0, to_ch_m: 100, crest_m_aod: 23.4 },
      ],
      polyline_elements: [
        { kind: "wall", coords: [], crest_m_aod: 22.9, source: "user" } as never,
      ],
      template_elements: [{ template_id: "t", crest_raise_m: 0.1 }],
    });
    expect(elementCrests(s)).toEqual([23.4, 22.9, null]);
  });
});

describe("defences", () => {
  const stat = (over: Partial<ElementStats>): ElementStats => ({
    index: 0,
    kind: "wall",
    length_m: 0,
    mean_height_m: 1.5,
    max_height_m: 2,
    footprint_cells: 1,
    ...over,
  });
  const ground = (x: number) => (x < 0 ? null : 20 + x / 100);

  it("builds one box per segment from the lower ground end to the crest", () => {
    const segments = defenceSegments(
      [stat({ line: [[0, 0], [100, 0], [200, 0]] })],
      [23],
      ground,
    );
    expect(segments).toHaveLength(2);
    expect(segments[0]).toMatchObject({ ax: 0, bx: 100, bottom: 20, top: 23 });
    expect(segments[1]).toMatchObject({ ax: 100, bx: 200, bottom: 21, top: 23 });
  });

  it("stands template boxes mean_height_m above the higher end and skips segments off the grid", () => {
    const segments = defenceSegments(
      [stat({ index: 1, line: [[-50, 0], [0, 0], [100, 0]] })],
      [23, null],
      ground,
    );
    expect(segments).toHaveLength(1);
    expect(segments[0]).toMatchObject({ bottom: 20, top: 22.5 });
  });
});

describe("capture and display", () => {
  it("runs window start → end over 20 s, then holds", () => {
    expect(CAPTURE_DURATION_S).toBe(20);
    expect(captureTime(0, 100, 300)).toBe(100);
    expect(captureTime(10, 100, 300)).toBe(200);
    expect(captureTime(25, 100, 300)).toBe(300);
  });

  it("caps the pixel ratio at 2", () => {
    expect(cappedPixelRatio(3)).toBe(2);
    expect(cappedPixelRatio(1.5)).toBe(1.5);
    expect(cappedPixelRatio(0)).toBe(1);
  });
});
