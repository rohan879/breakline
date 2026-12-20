import { useEffect, useState } from "react";

import type { Event, RunRecord, SiteManifest } from "../contracts";
import { dataSource, type DataSource } from "../datasource";
import { readFloat32Grid } from "../hero3d/grid";
import type { DecodedFrames } from "../lib/blf";
import { loadBuildings } from "../wall/assets";

const DEFAULT_DEPTH_STEP_M = 0.05;

/** The BLF max layer as metres on the sim grid (q × depth step). */
export function maxDepthMetres(frames: DecodedFrames): Float32Array {
  const step = frames.header.depth_step_m ?? DEFAULT_DEPTH_STEP_M;
  const out = new Float32Array(frames.max.length);
  for (let i = 0; i < out.length; i++) out[i] = frames.max[i]! * step;
  return out;
}

/** Building `units` by index, for status (outbuildings stay neutral). */
export function useBuildingUnits(siteId: string | null, source: DataSource = dataSource): number[] | null {
  const [state, setState] = useState<{ siteId: string; units: number[] } | null>(null);
  useEffect(() => {
    if (siteId === null) return;
    let cancelled = false;
    loadBuildings(source.assetUrl(siteId, "buildings.geojson"))
      .then((buildings) => {
        if (!cancelled) setState({ siteId, units: buildings.map((b) => b.units) });
      })
      .catch(() => {
        // Without buildings the stage shows neutral buildings; no status is invented.
      });
    return () => {
      cancelled = true;
    };
  }, [siteId, source]);
  return state !== null && state.siteId === siteId ? state.units : null;
}

/** Maximum depth of one run (its frames' max layer), or null while loading or without frames. */
export function useMaxDepth(
  sessionId: string | null,
  run: RunRecord | null | undefined,
  source: DataSource = dataSource,
): Float32Array | null {
  const framesFile = run?.frames_file ?? null;
  const runId = run?.run_id ?? null;
  const [state, setState] = useState<{ key: string; depth: Float32Array } | null>(null);
  const key = `${sessionId}/${framesFile}`;
  useEffect(() => {
    if (sessionId === null || framesFile === null || runId === null) return;
    let cancelled = false;
    source
      .frames(sessionId, runId, `sessions/${sessionId}/${framesFile}`)
      .then((frames) => {
        if (!cancelled) setState({ key, depth: maxDepthMetres(frames) });
      })
      .catch(() => {
        // No frames: the stage keeps the river in its channel.
      });
    return () => {
      cancelled = true;
    };
  }, [key, sessionId, framesFile, runId, source]);
  return state !== null && state.key === key ? state.depth : null;
}

/** Whether the user asked for reduced motion (motion table's reduced column). */
export function prefersReducedMotion(): boolean {
  return typeof window !== "undefined" && window.matchMedia?.("(prefers-reduced-motion: reduce)").matches === true;
}

/** Data-tree URL of a session file, served by the API (live) or the static bundle (replay). */
export function sessionFileUrl(sessionId: string, file: string, source: DataSource = dataSource): string {
  const base = source.mode === "live" ? "/api/data" : "./replays";
  return `${base}/sessions/${encodeURIComponent(sessionId)}/${file}`;
}

export interface SessionContext {
  manifest: SiteManifest;
  event: Event;
  /** Sim DEM (dem.bin) on `manifest.grid`, for focusing the camera on a point. */
  dem: Float32Array;
}

/** Site manifest, event and sim DEM for a session; null while loading. */
export function useSessionContext(
  siteId: string | null,
  eventId: string | null,
  source: DataSource = dataSource,
): SessionContext | null {
  const key = siteId !== null && eventId !== null ? `${siteId}/${eventId}` : null;
  const [state, setState] = useState<{ key: string; value: SessionContext } | null>(null);
  useEffect(() => {
    if (siteId === null || eventId === null || key === null) return;
    let cancelled = false;
    (async () => {
      const [manifest, event] = await Promise.all([
        source.manifest(siteId),
        source.event(siteId, eventId),
      ]);
      const response = await fetch(source.assetUrl(siteId, "dem.bin"));
      if (!response.ok) {
        throw new Error(`GET dem.bin failed: ${response.status} ${response.statusText}`);
      }
      const dem = readFloat32Grid(
        await response.arrayBuffer(),
        manifest.grid.rows,
        manifest.grid.cols,
        "dem.bin",
      );
      if (!cancelled) setState({ key, value: { manifest, event, dem } });
    })().catch(() => {
      // Without context the sheet's locate and window labels stay unavailable.
    });
    return () => {
      cancelled = true;
    };
  }, [key, siteId, eventId, source]);
  return state !== null && state.key === key ? state.value : null;
}

export interface RunFrameInfo {
  /** Data-tree-relative frames path (as in provenance). */
  framesPath: string;
  frameCount: number;
  /** Seconds between frames, or null when there is only one. */
  frameStepS: number | null;
}

/** Frame count and step of one session run, for the Under-the-hood provenance. */
export function useRunFrameInfo(
  sessionId: string | null,
  run: RunRecord | null | undefined,
  source: DataSource = dataSource,
): RunFrameInfo | null {
  const framesFile = run?.frames_file ?? null;
  const runId = run?.run_id ?? null;
  const key = `${sessionId ?? ""}/${runId ?? ""}/${framesFile ?? ""}`;
  const [state, setState] = useState<{ key: string; value: RunFrameInfo } | null>(null);
  useEffect(() => {
    if (sessionId === null || runId === null || framesFile === null) return;
    let cancelled = false;
    const framesPath = `sessions/${sessionId}/${framesFile}`;
    source
      .frames(sessionId, runId, framesPath)
      .then((frames) => {
        const times = frames.header.frame_times_s ?? [];
        if (!cancelled) {
          setState({
            key,
            value: {
              framesPath,
              frameCount: frames.header.n_frames,
              frameStepS: times.length > 1 ? times[1]! - times[0]! : null,
            },
          });
        }
      })
      .catch(() => {
        // No frames: provenance shows the path only.
      });
    return () => {
      cancelled = true;
    };
  }, [key, sessionId, runId, framesFile, source]);
  return state !== null && state.key === key ? state.value : null;
}
