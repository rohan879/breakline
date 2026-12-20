import type { RunRecord } from "../contracts";
import type { WallRun } from "../wall/layout";

function isPoint(value: unknown): value is [number, number] {
  return (
    Array.isArray(value) &&
    value.length >= 2 &&
    typeof value[0] === "number" &&
    typeof value[1] === "number"
  );
}

/**
 * GeoJSON FeatureCollection of the run's element lines (WEB §4.2). Lines come
 * verbatim from `RunRecord.element_stats[i].line` (tie-ins included) and are
 * never recomputed client-side.
 */
export function runGeoJson(record: RunRecord): string {
  const features: unknown[] = [];
  for (const stats of record.element_stats ?? []) {
    const coordinates: [number, number][] = [];
    for (const pair of stats.line ?? []) {
      if (isPoint(pair)) {
        coordinates.push([pair[0], pair[1]]);
      }
    }
    if (coordinates.length < 2) {
      continue;
    }
    features.push({
      type: "Feature",
      geometry: { type: "LineString", coordinates },
      properties: {
        run_id: record.run_id,
        scheme_id: record.scheme.scheme_id,
        label: record.scheme.label,
        index: stats.index,
        element: `E${stats.index + 1}`,
        kind: stats.kind,
        template_id: stats.template_id ?? null,
        length_m: stats.length_m,
        mean_height_m: stats.mean_height_m,
        max_height_m: stats.max_height_m,
        footprint_cells: stats.footprint_cells,
      },
    });
  }
  return JSON.stringify(
    {
      type: "FeatureCollection",
      crs: { type: "name", properties: { name: "EPSG:27700" } },
      features,
    },
    null,
    2,
  );
}

/** The `RunRecord` as exported JSON, without the view's `t`/`round` fields. */
export function runJson(record: RunRecord): string {
  return JSON.stringify(record, null, 2);
}

/** The session view stores `RunRecord & { t; round }`; exports take the record. */
export function toRunRecord(run: WallRun): RunRecord {
  const { t, round, ...record } = run;
  void t;
  void round;
  return record;
}
