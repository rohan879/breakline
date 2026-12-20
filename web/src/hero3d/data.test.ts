import { afterEach, describe, expect, it, vi } from "vitest";

import type { RunRecord, SessionEvent } from "../contracts";
import type { DataSource, DecodedFrames } from "../datasource/types";
import { loadHeroData } from "./data";
import { canCompareIn3D } from "./runs";

const grid = { rows: 1, cols: 2, dx: 8, x0: 0, y_top: 8 };
const window = { start_s: 0, end_s: 3600 };

const record = (run_id: string, frames_file: string | null): RunRecord =>
  ({
    run_id,
    window: "screen",
    event_id: "feb2020",
    simulated: frames_file === `runs/${run_id}.blf.gz`,
    metrics: null,
    frames_file,
    scheme: { scheme_id: run_id, label: run_id, origin: { kind: "random" } },
  }) as RunRecord;

describe("3D comparison links", () => {
  const scheme = record("x1", "runs/x1.blf.gz");
  const baseline = record("b-nothing", "runs/b-nothing.blf.gz");

  it("requires frames for a proposal and its same-window reference", () => {
    expect(canCompareIn3D(scheme, baseline)).toBe(true);
    expect(canCompareIn3D(baseline, baseline)).toBe(false);
    expect(canCompareIn3D(scheme, undefined)).toBe(false);
    expect(canCompareIn3D(scheme, { ...baseline, frames_file: null })).toBe(false);
    expect(canCompareIn3D({ ...scheme, frames_file: null }, baseline)).toBe(false);
    expect(canCompareIn3D({ ...scheme, window: "full" }, baseline)).toBe(false);
    expect(canCompareIn3D(scheme, { ...baseline, run_id: "other" })).toBe(false);
  });

  it("supports full-window checks and duplicates with a recorded frame path", () => {
    const full = { ...baseline, window: "full" as const, run_id: "v-b-nothing" };
    expect(canCompareIn3D({ ...scheme, window: "full" }, full)).toBe(true);
    expect(canCompareIn3D(record("copy", "runs/x1.blf.gz"), baseline)).toBe(true);
  });
});

function fakeSource(records: RunRecord[], framesCalls: unknown[][]): DataSource {
  const frames: DecodedFrames = {
    header: { rows: 1, cols: 2, dx: 8, x0: 0, y_top: 8, n_frames: 1, frame_times_s: [3600] },
    frames: [new Uint8Array(2)],
    max: new Uint8Array(2),
    footprint: new Uint8Array(2),
  };
  return {
    mode: "replay",
    index: vi.fn(),
    manifest: async () =>
      ({ grid, render_grid: { ...grid, rows: 4, cols: 8, dx: 2 }, validation_events: [] }) as never,
    assetUrl: (_site, file) => `/web/${file}`,
    event: async () =>
      ({ event_id: "feb2020", screen_window: window, full_window: window }) as never,
    session: async () => ({ site_id: "bewdley" }) as never,
    events: async function* () {
      for (const [seq, r] of records.entries()) {
        yield { seq, t: seq, type: "run.completed", round: 1, record: r } as SessionEvent;
      }
    },
    eventsText: async () => {
      throw new Error("unused");
    },
    frames: async (...args: unknown[]) => {
      framesCalls.push(args);
      return frames;
    },
  };
}

describe("loadHeroData", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("loads a duplicate proposal's frames from its original's frames_file", async () => {
    vi.stubGlobal("fetch", async (url: string) => {
      const body = url.endsWith(".geojson")
        ? JSON.stringify({ type: "FeatureCollection", features: [] })
        : new Float32Array(url.includes("dem_2m") ? 32 : 2).buffer;
      return new Response(body);
    });
    const calls: unknown[][] = [];
    const wall = {
      index: 0,
      kind: "wall" as const,
      length_m: 20,
      mean_height_m: 1,
      max_height_m: 1,
      footprint_cells: 2,
      line: [[0, 4] as [number, number], [16, 4] as [number, number]],
    };
    const original = { ...record("x0001", "runs/x0001.blf.gz"), element_stats: [wall] };
    // Session loop (`_duplicate_record`): not simulated, reuses the original's
    // frames_file and clears element_stats.
    const duplicate = { ...record("x0002", "runs/x0001.blf.gz"), element_stats: [] };
    const source = fakeSource(
      [record("b-nothing", "runs/b-nothing.blf.gz"), original, duplicate],
      calls,
    );
    const data = await loadHeroData(
      source,
      "s1",
      "b-nothing",
      "x0002",
      new AbortController().signal,
    );
    expect(data.compare?.record.run_id).toBe("x0002");
    // Defences come from the original's compiled geometry.
    expect(data.compare?.geometry.run_id).toBe("x0001");
    expect(data.compare?.geometry.element_stats).toEqual([wall]);
    expect(data.primary.geometry.run_id).toBe("b-nothing");
    expect(calls).toContainEqual(["s1", "x0002", "sessions/s1/runs/x0001.blf.gz"]);
    expect(calls.map((c) => c[2])).not.toContain("sessions/s1/runs/x0002.blf.gz");
  });
});
