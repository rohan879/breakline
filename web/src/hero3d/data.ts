import type {
  Event,
  RunRecord,
  SessionInfo,
  SiteManifest,
  Window,
} from "../contracts";
import type { DataSource, DecodedFrames } from "../datasource/types";
import { readFloat32Grid } from "./grid";
import { resolveRuns, type ResolvedRuns } from "./runs";

type Ring = [number, number][];
type PolygonCoords = Ring[];

interface PolygonGeometry {
  type: "Polygon";
  coordinates: PolygonCoords;
}
interface MultiPolygonGeometry {
  type: "MultiPolygon";
  coordinates: PolygonCoords[];
}
type AreaGeometry = PolygonGeometry | MultiPolygonGeometry;

interface FeatureCollection<P> {
  type: "FeatureCollection";
  features: { type: "Feature"; geometry: AreaGeometry; properties: P }[];
}

export interface BuildingProps {
  id: number;
  units: number;
  ground_m_aod: number;
}

export interface HeroBuilding extends BuildingProps {
  polygons: PolygonCoords[];
}

export interface HeroRun {
  record: RunRecord;
  frames: DecodedFrames;
  /** The run's window in event seconds (from `Event.screen_window` / `full_window`). */
  window: Window;
  /**
   * The run whose compiled defences these frames show: `record` itself, or for
   * a duplicate proposal (session loop clears its `element_stats`) the
   * simulated original that owns the same `frames_file`.
   */
  geometry: RunRecord;
}

export interface HeroData {
  info: SessionInfo;
  manifest: SiteManifest;
  event: Event;
  basemapUrl: string;
  /** dem_2m.bin on `manifest.render_grid`. */
  demRender: Float32Array;
  /** dem.bin on `manifest.grid` (wse = z + h). */
  demSim: Float32Array;
  buildings: HeroBuilding[];
  /** Recorded outline polygons, validation events only. */
  outline: PolygonCoords[] | null;
  primary: HeroRun;
  compare: HeroRun | null;
  primaryReference: HeroRun | null;
  compareReference: HeroRun | null;
  fellBack: boolean;
}

function polygonsOf(geometry: AreaGeometry): PolygonCoords[] {
  return geometry.type === "Polygon"
    ? [geometry.coordinates]
    : geometry.coordinates;
}

async function fetchOk(url: string, signal: AbortSignal): Promise<Response> {
  const response = await fetch(url, { signal });
  if (!response.ok) {
    throw new Error(
      `GET ${url} failed: ${response.status} ${response.statusText}`,
    );
  }
  return response;
}

async function collectRuns(
  source: DataSource,
  sessionId: string,
  signal: AbortSignal,
): Promise<Map<string, RunRecord>> {
  const records = new Map<string, RunRecord>();
  for await (const ev of source.events(sessionId, {
    speed: Infinity,
    signal,
  })) {
    if (ev.type === "run.completed") {
      records.set(ev.record.run_id, ev.record);
    }
  }
  return records;
}

export async function loadHeroData(
  source: DataSource,
  sessionId: string,
  runId: string,
  compareRunId: string | null,
  signal: AbortSignal,
): Promise<HeroData> {
  const [info, records] = await Promise.all([
    source.session(sessionId),
    collectRuns(source, sessionId, signal),
  ]);
  const resolved: ResolvedRuns = resolveRuns(records, runId, compareRunId);
  const siteId = info.site_id;
  const eventId = resolved.primary.event_id;
  const [manifest, event] = await Promise.all([
    source.manifest(siteId),
    source.event(siteId, eventId),
  ]);
  const { grid, render_grid: renderGrid } = manifest;
  const asset = (file: string) => source.assetUrl(siteId, file);
  const hasOutline = manifest.validation_events.includes(eventId);

  const frameCache = new Map<string, Promise<DecodedFrames>>();
  const loadRun = (record: RunRecord | null): Promise<HeroRun | null> => {
    if (record === null) {
      return Promise.resolve(null);
    }
    // Session runs name their frames relative to the session directory; a
    // duplicate proposal reuses its original's file (session loop).
    const framesFile = record.frames_file;
    if (framesFile === undefined || framesFile === null) {
      return Promise.reject(
        new Error(`run ${record.run_id} has no frames (not simulated)`),
      );
    }
    let frames = frameCache.get(framesFile);
    if (frames === undefined) {
      frames = source.frames(
        sessionId,
        record.run_id,
        `sessions/${sessionId}/${framesFile}`,
      );
      frameCache.set(framesFile, frames);
    }
    return frames.then((decoded) => {
      const { rows, cols, n_frames: n } = decoded.header;
      if (rows !== grid.rows || cols !== grid.cols) {
        throw new Error(
          `${record.run_id}: frames are ${rows}×${cols}, site grid is ${grid.rows}×${grid.cols}`,
        );
      }
      if (n < 1) {
        throw new Error(`${record.run_id}: no frames`);
      }
      const window =
        record.window === "full" ? event.full_window : event.screen_window;
      const owner = record.simulated
        ? record
        : [...records.values()].find(
            (r) => r.simulated && r.frames_file === framesFile,
          );
      if (owner === undefined) {
        throw new Error(
          `${record.run_id}: no simulated run owns ${framesFile}`,
        );
      }
      return { record, frames: decoded, window, geometry: owner };
    });
  };

  const [
    demRenderBuf,
    demSimBuf,
    buildingsJson,
    outlineJson,
    primary,
    compare,
    primaryReference,
    compareReference,
  ] = await Promise.all([
      fetchOk(asset("dem_2m.bin"), signal).then((r) => r.arrayBuffer()),
      fetchOk(asset("dem.bin"), signal).then((r) => r.arrayBuffer()),
      fetchOk(asset("buildings.geojson"), signal).then(
        (r) => r.json() as Promise<FeatureCollection<BuildingProps>>,
      ),
      hasOutline
        ? fetchOk(asset(`outline_${eventId}.geojson`), signal).then(
            (r) => r.json() as Promise<FeatureCollection<unknown>>,
          )
        : Promise.resolve(null),
      loadRun(resolved.primary),
      loadRun(resolved.compare),
      loadRun(resolved.primaryReference),
      loadRun(resolved.compareReference),
    ]);
  if (primary === null) {
    throw new Error("primary run failed to load");
  }

  return {
    info,
    manifest,
    event,
    basemapUrl: asset("basemap.png"),
    demRender: readFloat32Grid(
      demRenderBuf,
      renderGrid.rows,
      renderGrid.cols,
      "dem_2m.bin",
    ),
    demSim: readFloat32Grid(demSimBuf, grid.rows, grid.cols, "dem.bin"),
    // `flooded_buildings` holds indices, and CONTRACTS §2 makes `id` = index.
    buildings: buildingsJson.features.map((f, index) => {
      if (f.properties.id !== index) {
        throw new Error(`buildings.geojson feature ${index} has id ${f.properties.id}`);
      }
      return {
        id: f.properties.id,
        units: f.properties.units,
        ground_m_aod: f.properties.ground_m_aod,
        polygons: polygonsOf(f.geometry),
      };
    }),
    outline:
      outlineJson === null
        ? null
        : outlineJson.features.flatMap((f) => polygonsOf(f.geometry)),
    primary,
    compare,
    primaryReference,
    compareReference,
    fellBack: resolved.fellBack,
  };
}
