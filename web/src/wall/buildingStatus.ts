import {
  STATUS_FLOODED,
  STATUS_PROTECTED,
  buildingStatuses,
} from "../hero3d/status";

/** A building from `web/buildings.geojson` (CONTRACTS §2); `id` = index. */
export interface BuildingFeature {
  id: number;
  units: number;
  geometry:
    | { type: "Polygon"; coordinates: number[][][] }
    | { type: "MultiPolygon"; coordinates: number[][][][] };
}

export type BuildingStatus = "none" | "flooded" | "protected" | "newly_flooded";

function asRecord(value: unknown, what: string): Record<string, unknown> {
  if (typeof value !== "object" || value === null) {
    throw new Error(`${what} must be an object`);
  }
  return value as Record<string, unknown>;
}

function finiteNumber(value: unknown, name: string): number {
  if (typeof value !== "number" || !Number.isFinite(value)) {
    throw new Error(`buildings.geojson property ${name} must be a finite number`);
  }
  return value;
}

function buildingGeometry(raw: unknown): BuildingFeature["geometry"] {
  const geometry = asRecord(raw, "buildings.geojson geometry");
  if (geometry.type === "Polygon" && Array.isArray(geometry.coordinates)) {
    return {
      type: "Polygon",
      coordinates: geometry.coordinates as number[][][],
    };
  }
  if (geometry.type === "MultiPolygon" && Array.isArray(geometry.coordinates)) {
    return {
      type: "MultiPolygon",
      coordinates: geometry.coordinates as number[][][][],
    };
  }
  throw new Error("buildings.geojson geometry must be a Polygon or MultiPolygon");
}

/**
 * Parse `web/buildings.geojson`. `RunRecord.flooded_buildings` holds building
 * indices, so each feature's `id` must equal its index (CONTRACTS §2).
 */
export function parseBuildingsGeoJson(json: unknown): BuildingFeature[] {
  const root = asRecord(json, "buildings.geojson");
  if (!Array.isArray(root.features)) {
    throw new Error("buildings.geojson must be a FeatureCollection");
  }
  return root.features.map((rawFeature, index) => {
    const feature = asRecord(rawFeature, "buildings.geojson feature");
    const props = asRecord(feature.properties, "buildings.geojson properties");
    const id = finiteNumber(props.id, "id");
    if (id !== index) {
      throw new Error(`buildings.geojson feature ${index} has id ${id}`);
    }
    return {
      id,
      units: finiteNumber(props.units, "units"),
      geometry: buildingGeometry(feature.geometry),
    };
  });
}

/**
 * WEB §4.1 status per building from the logged `flooded_buildings` lists:
 * protected = in the do-nothing run's list and not in this run's, newly
 * flooded = the reverse, flooded = in both (or in this run's when there is no
 * do-nothing list). Buildings with `units = 0` stay "none". A run without the
 * field (older logs) shows no status: returns null. Never reclassified from
 * the BLF max layer.
 */
export function wallBuildingStatuses(
  units: readonly number[],
  flooded: readonly number[] | null | undefined,
  doNothingFlooded: readonly number[] | null | undefined,
): BuildingStatus[] | null {
  if (flooded === undefined || flooded === null) {
    return null;
  }
  const reference = doNothingFlooded ?? null;
  const inReference = new Set(reference);
  return Array.from(
    buildingStatuses(units, flooded, reference),
    (status, index): BuildingStatus =>
      status === STATUS_PROTECTED
        ? "protected"
        : status === STATUS_FLOODED
          ? reference !== null && !inReference.has(index)
            ? "newly_flooded"
            : "flooded"
          : "none",
  );
}
