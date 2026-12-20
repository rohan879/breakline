import type { SiteManifest } from "../contracts";
import type { DataSource } from "../datasource/types";
import { readFloat32Grid } from "../hero3d/grid";

type Ring = [number, number][];
export type PolygonCoords = Ring[];

interface Geometry {
  type: "Polygon" | "MultiPolygon";
  coordinates: PolygonCoords | PolygonCoords[];
}

interface FeatureCollection<P> {
  features: { geometry: Geometry; properties: P }[];
}

interface BuildingProps {
  id: number;
  units: number;
  ground_m_aod: number;
  footprint_m2?: number;
  cells?: number[];
  area_id?: string | null;
}

export interface SiteBuilding {
  id: number;
  units: number;
  groundZ: number;
  areaM2: number;
  /** Sim-grid cell indices under the footprint (row-major). */
  cells: number[];
  /** Named area (`manifest.areas[].id`) the building belongs to, if any. */
  areaId: string | null;
  polygons: PolygonCoords[];
}

export interface SiteData {
  manifest: SiteManifest;
  /** dem_2m.bin on `manifest.render_grid`. */
  demRender: Float32Array;
  /** dem.bin on `manifest.grid`. */
  demSim: Float32Array;
  buildings: SiteBuilding[];
  /** Recorded outline of the default event, validation events only. */
  outline: PolygonCoords[] | null;
}

export type LoadStep = "terrain" | "buildings" | "outline";

export function polygonsOf(geometry: Geometry): PolygonCoords[] {
  return geometry.type === "Polygon"
    ? [geometry.coordinates as PolygonCoords]
    : (geometry.coordinates as PolygonCoords[]);
}

async function fetchOk(url: string, signal: AbortSignal): Promise<Response> {
  const response = await fetch(url, { signal });
  if (!response.ok) {
    throw new Error(`HTTP ${response.status} · ${url.split("/").slice(-1)[0]}`);
  }
  return response;
}

/** Shoelace area of a polygon's outer ring, m². */
function ringArea(ring: Ring): number {
  let s = 0;
  for (let i = 0; i + 1 < ring.length; i++) {
    s += ring[i]![0] * ring[i + 1]![1] - ring[i + 1]![0] * ring[i]![1];
  }
  return Math.abs(s) / 2;
}

/** The site's static stage assets; `onStep` reports each finished part with its size. */
export async function loadSite(
  source: DataSource,
  siteId: string,
  signal: AbortSignal,
  onStep?: (step: LoadStep, detail: string) => void,
): Promise<SiteData> {
  const manifest = await source.manifest(siteId);
  const asset = (file: string) => source.assetUrl(siteId, file);
  const { grid, render_grid: renderGrid } = manifest;
  const eventId = manifest.default_event;
  const terrain = Promise.all([
    fetchOk(asset("dem_2m.bin"), signal).then((r) => r.arrayBuffer()),
    fetchOk(asset("dem.bin"), signal).then((r) => r.arrayBuffer()),
  ]).then(([render, sim]) => {
    onStep?.("terrain", `${(render.byteLength / 1e6).toFixed(1)} MB`);
    return [render, sim] as const;
  });
  const buildings = fetchOk(asset("buildings.geojson"), signal)
    .then((r) => r.json() as Promise<FeatureCollection<BuildingProps>>)
    .then((fc) => {
      onStep?.("buildings", `${fc.features.length} buildings`);
      return fc;
    });
  const outline = manifest.validation_events.includes(eventId)
    ? fetchOk(asset(`outline_${eventId}.geojson`), signal).then(
        (r) => r.json() as Promise<FeatureCollection<unknown>>,
      )
    : Promise.resolve(null);
  const [[renderBuf, simBuf], buildingsJson, outlineJson] = await Promise.all([
    terrain,
    buildings,
    outline,
  ]);
  return {
    manifest,
    demRender: readFloat32Grid(renderBuf, renderGrid.rows, renderGrid.cols, "dem_2m.bin"),
    demSim: readFloat32Grid(simBuf, grid.rows, grid.cols, "dem.bin"),
    buildings: buildingsJson.features.map((f, index) => {
      // `flooded_buildings` holds indices; CONTRACTS §2 makes `id` = index.
      if (f.properties.id !== index) {
        throw new Error(`buildings.geojson feature ${index} has id ${f.properties.id}`);
      }
      const polygons = polygonsOf(f.geometry);
      return {
        id: index,
        units: f.properties.units,
        groundZ: f.properties.ground_m_aod,
        areaM2:
          f.properties.footprint_m2 ??
          polygons.reduce((s, p) => s + (p[0] ? ringArea(p[0]) : 0), 0),
        cells: f.properties.cells ?? [],
        areaId: f.properties.area_id ?? null,
        polygons,
      };
    }),
    outline: outlineJson === null ? null : outlineJson.features.flatMap((f) => polygonsOf(f.geometry)),
  };
}
