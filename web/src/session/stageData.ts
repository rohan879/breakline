import { useEffect, useState } from "react";

import type { RunRecord } from "../contracts";
import { dataSource, type DataSource } from "../datasource";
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
