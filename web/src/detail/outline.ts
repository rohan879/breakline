import type { DataSource } from "../datasource";

/** A recorded-outline ring in world coordinates (EPSG:27700). */
export type OutlineRing = [number, number][];

function isPoint(value: unknown): value is [number, number] {
  return (
    Array.isArray(value) &&
    value.length >= 2 &&
    typeof value[0] === "number" &&
    typeof value[1] === "number" &&
    Number.isFinite(value[0]) &&
    Number.isFinite(value[1])
  );
}

function ringOf(value: unknown): OutlineRing | null {
  if (!Array.isArray(value) || value.length < 3) {
    return null;
  }
  const ring: OutlineRing = [];
  for (const point of value) {
    if (!isPoint(point)) {
      return null;
    }
    ring.push([point[0], point[1]]);
  }
  return ring;
}

function ringsOfPolygon(value: unknown): OutlineRing[] {
  if (!Array.isArray(value)) {
    return [];
  }
  const rings: OutlineRing[] = [];
  for (const candidate of value) {
    const ring = ringOf(candidate);
    if (ring !== null) {
      rings.push(ring);
    }
  }
  return rings;
}

/**
 * Rings of the recorded outline GeoJSON (`outline_<event_id>.geojson`,
 * Polygon or MultiPolygon features), in world coordinates.
 */
export function parseOutlineRings(json: unknown): OutlineRing[] {
  if (json === null || typeof json !== "object") {
    return [];
  }
  const features = (json as { features?: unknown }).features;
  if (!Array.isArray(features)) {
    return [];
  }
  const rings: OutlineRing[] = [];
  for (const feature of features) {
    const geometry = (feature as { geometry?: unknown } | null)?.geometry as
      | { type?: unknown; coordinates?: unknown }
      | null
      | undefined;
    if (geometry === null || geometry === undefined) {
      continue;
    }
    if (geometry.type === "Polygon") {
      rings.push(...ringsOfPolygon(geometry.coordinates));
    } else if (geometry.type === "MultiPolygon") {
      if (!Array.isArray(geometry.coordinates)) {
        continue;
      }
      for (const polygon of geometry.coordinates) {
        rings.push(...ringsOfPolygon(polygon));
      }
    }
  }
  return rings;
}

/** Fetch the recorded outline for a validation event; null if unavailable. */
export async function loadOutline(
  source: DataSource,
  siteId: string,
  eventId: string,
  signal?: AbortSignal,
): Promise<OutlineRing[] | null> {
  const url = source.assetUrl(siteId, `outline_${eventId}.geojson`);
  try {
    const response = await fetch(url, signal ? { signal } : undefined);
    if (!response.ok) {
      return null;
    }
    return parseOutlineRings(await response.json());
  } catch {
    return null;
  }
}
