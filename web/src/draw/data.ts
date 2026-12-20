import { resolveStory } from "../app/landing";
import type { Event, RunRecord, SessionEvent, SessionInfo, SiteManifest } from "../contracts";
import type { DataSource, DecodedFrames } from "../datasource/types";
import { readFloat32Grid } from "../hero3d/grid";
import { BASELINE_RUN, isBaselineRun } from "../hero3d/runs";
import type { XY } from "../stage/types";
import type { Grid } from "./geometry";
import type { SandboxBuilding } from "./result";
import { parseTemplates, type TemplateLine } from "./templates";

export interface SandboxData {
  /** The recorded session whose brief the sandbox checks against (the story's search session). */
  session: SessionInfo;
  manifest: SiteManifest;
  event: Event;
  grid: Grid;
  /** Sim DEM (dem.bin) on `grid`. */
  dem: Float32Array;
  base: { record: RunRecord; frames: DecodedFrames; hMax: Float32Array };
  buildings: SandboxBuilding[];
  /** The site's existing EA defence lines (the compiler's template catalogue). */
  templates: TemplateLine[];
  /** Every run recorded in the session, by run id. */
  records: Map<string, RunRecord>;
}

/** BLF depth quantum (CONTRACTS §5: 0.05 m unless the header says otherwise). */
export function depthStep(frames: DecodedFrames): number {
  return frames.header.depth_step_m ?? 0.05;
}

/** Depth in metres from a BLF layer (`q × depth_step_m`). */
export function depthOf(layer: Uint8Array, stepM: number): Float32Array {
  const out = new Float32Array(layer.length);
  for (let i = 0; i < layer.length; i++) out[i] = layer[i]! * stepM;
  return out;
}

type Ring = [number, number][];
interface BuildingFeature {
  geometry: { type: "Polygon"; coordinates: Ring[] } | { type: "MultiPolygon"; coordinates: Ring[][] };
  properties: { id: number; units: number; area_id?: string | null };
}

function centroidOf(f: BuildingFeature): XY {
  const ring = f.geometry.type === "Polygon" ? f.geometry.coordinates[0]! : f.geometry.coordinates[0]![0]!;
  const pts = ring.length > 1 ? ring.slice(0, -1) : ring;
  return [pts.reduce((s, p) => s + p[0], 0) / pts.length, pts.reduce((s, p) => s + p[1], 0) / pts.length];
}

export function parseBuildings(json: { features: BuildingFeature[] }): SandboxBuilding[] {
  return json.features.map((f) => ({
    id: f.properties.id,
    units: f.properties.units,
    area_id: f.properties.area_id ?? null,
    centroid: centroidOf(f),
  }));
}

export function parseRecords(text: string): Map<string, RunRecord> {
  const records = new Map<string, RunRecord>();
  for (const line of text.split("\n")) {
    if (!line.trim()) continue;
    const ev = JSON.parse(line) as SessionEvent;
    if (ev.type === "run.completed") records.set(ev.record.run_id, ev.record);
  }
  return records;
}

/** Frames of a run recorded in `sessionId` (its `frames_file` is session-relative). */
export function sessionFrames(source: DataSource, sessionId: string, record: RunRecord): Promise<DecodedFrames> {
  if (!record.frames_file) return Promise.reject(new Error(`run ${record.run_id} has no frames`));
  return source.frames(sessionId, record.run_id, `sessions/${sessionId}/${record.frames_file}`);
}

/** Frames of an ad-hoc run (its `frames_file` is data-tree-relative, WEB §2). */
export function adhocFrames(source: DataSource, record: RunRecord): Promise<DecodedFrames> {
  if (!record.frames_file) return Promise.reject(new Error(`run ${record.run_id} has no frames`));
  return source.frames("adhoc", record.run_id, record.frames_file);
}

async function fetchOk(url: string, signal: AbortSignal): Promise<Response> {
  const response = await fetch(url, { signal });
  if (!response.ok) throw new Error(`GET ${url} failed: ${response.status} ${response.statusText}`);
  return response;
}

/**
 * The sandbox borrows the brief and the do-nothing run of the site's AI search
 * recording (the landing's Search rule, WEB §4), restricted to `siteId` when given.
 */
export async function loadSandboxData(
  source: DataSource,
  signal: AbortSignal,
  siteId: string | null = null,
): Promise<SandboxData> {
  const all = await source.index();
  const index = siteId === null ? all : { ...all, sessions: all.sessions.filter((s) => s.site_id === siteId) };
  const session = resolveStory(index).search;
  if (!session) throw new Error("This site has no recorded AI search to take the brief and the do-nothing flood from.");
  const site = session.site_id;
  const [manifest, event, text] = await Promise.all([
    source.manifest(site),
    source.event(site, session.brief.event_id),
    source.eventsText(session.session_id, signal),
  ]);
  const records = parseRecords(text);
  const baseRecord = records.get(BASELINE_RUN);
  if (!baseRecord) throw new Error(`${session.session_id} has no do-nothing run`);
  const grid = manifest.grid;
  const [frames, demBuffer, buildingsJson, eaJson] = await Promise.all([
    sessionFrames(source, session.session_id, baseRecord),
    fetchOk(source.assetUrl(site, "dem.bin"), signal).then((r) => r.arrayBuffer()),
    fetchOk(source.assetUrl(site, "buildings.geojson"), signal).then((r) => r.json()),
    fetchOk(source.assetUrl(site, "defences_ea.geojson"), signal).then((r) => r.json()),
  ]);
  return {
    session,
    manifest,
    event,
    grid,
    dem: readFloat32Grid(demBuffer, grid.rows, grid.cols, "dem.bin"),
    base: { record: baseRecord, frames, hMax: depthOf(frames.max, depthStep(frames)) },
    buildings: parseBuildings(buildingsJson as { features: BuildingFeature[] }),
    templates: parseTemplates(eaJson as Parameters<typeof parseTemplates>[0]),
    records,
  };
}

/**
 * Recorded examples for replay mode: simulated screen-window proposals with
 * frames, one per recording and per outcome (properties kept dry, newly
 * flooded), most kept dry first (fewest newly flooded, then run id, on ties).
 * Selected by rule, never by id.
 */
export function recordedExamples(records: ReadonlyMap<string, RunRecord>, limit = 3): RunRecord[] {
  const seen = new Set<string>();
  return [...records.values()]
    .filter((r) => r.window === "screen" && r.simulated && r.metrics && r.frames_file && !isBaselineRun(r.run_id))
    .filter((r) => !r.run_id.startsWith("v-"))
    .sort(
      (a, b) =>
        b.metrics!.properties_protected - a.metrics!.properties_protected ||
        a.metrics!.properties_newly_flooded - b.metrics!.properties_newly_flooded ||
        a.run_id.localeCompare(b.run_id),
    )
    .filter((r) => {
      const outcome = `${r.metrics!.properties_protected}/${r.metrics!.properties_newly_flooded}`;
      if (seen.has(r.frames_file!) || seen.has(outcome)) return false;
      seen.add(r.frames_file!);
      seen.add(outcome);
      return true;
    })
    .slice(0, limit);
}
