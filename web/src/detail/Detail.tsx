import { useEffect, useState } from "react";

import type { SiteManifest } from "../contracts";
import type { DataSource } from "../datasource";
import type { DecodedFrames } from "../lib/blf";
import type { WallRun } from "../wall/layout";
import { loadBasemap } from "../wall/assets";
import { DetailMap } from "./DetailMap";
import { metricRows, sortDiagnostics } from "./metrics";

const SEVERITY_CLASS: Record<string, string> = {
  critical: "text-flooded",
  warning: "text-defence",
  info: "text-muted",
};

export interface DetailProps {
  run: WallRun | undefined;
  source: DataSource;
  sessionId: string | undefined;
  siteId: string | undefined;
  manifest: SiteManifest | null;
}

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

/**
 * Detail of the selected run (WEB §4.2, P1-C3): large animated depth map
 * with a time slider, the metrics table and the diagnostics list.
 */
export function Detail({
  run,
  source,
  sessionId,
  siteId,
  manifest,
}: DetailProps) {
  const runId = run?.run_id;
  const wantsFrames =
    run !== undefined && run.simulated && run.frames_file !== null;

  const basemapUrl =
    siteId !== undefined ? source.assetUrl(siteId, "basemap.png") : null;
  const [loadedBasemap, setLoadedBasemap] = useState<{
    url: string;
    image: CanvasImageSource;
  } | null>(null);
  const basemap =
    basemapUrl !== null && loadedBasemap?.url === basemapUrl
      ? loadedBasemap.image
      : null;

  useEffect(() => {
    if (basemapUrl === null) {
      return;
    }
    let cancelled = false;
    loadBasemap(basemapUrl)
      .then((image) => {
        if (!cancelled) {
          setLoadedBasemap({ url: basemapUrl, image });
        }
      })
      .catch(() => {
        // Basemap is optional decoration; the depth map still draws.
      });
    return () => {
      cancelled = true;
    };
  }, [basemapUrl]);

  const frameKey =
    wantsFrames && sessionId !== undefined && runId !== undefined
      ? `${sessionId}/${runId}`
      : null;
  const [loadedFrames, setLoadedFrames] = useState<{
    key: string;
    frames: DecodedFrames | null;
    error: string | null;
  } | null>(null);
  const frames =
    frameKey !== null && loadedFrames?.key === frameKey
      ? loadedFrames.frames
      : null;
  const framesError =
    frameKey !== null && loadedFrames?.key === frameKey
      ? loadedFrames.error
      : null;

  useEffect(() => {
    if (frameKey === null || sessionId === undefined || runId === undefined) {
      return;
    }
    let cancelled = false;
    source.frames(sessionId, runId).then(
      (decoded) => {
        if (!cancelled) {
          setLoadedFrames({ key: frameKey, frames: decoded, error: null });
        }
      },
      (error: unknown) => {
        if (!cancelled) {
          setLoadedFrames({
            key: frameKey,
            frames: null,
            error: errorMessage(error),
          });
        }
      },
    );
    return () => {
      cancelled = true;
    };
  }, [source, sessionId, runId, frameKey]);

  if (run === undefined) {
    return (
      <p className="text-xs text-muted">Select a tile to see its details.</p>
    );
  }

  const diagnostics = sortDiagnostics(run.diagnostics);
  const metrics = run.metrics;
  const windowLabel = run.window === "full" ? "full window" : "screen";

  return (
    <div className="flex flex-col gap-3">
      <div>
        <div className="font-medium text-text">{run.scheme.label}</div>
        <div className="text-xs text-muted">
          {run.run_id} · {windowLabel}
          {run.round !== null ? ` · round ${run.round}` : ""}
        </div>
      </div>

      {manifest && (
        <DetailMap
          key={run.run_id}
          run={run}
          frames={frames}
          framesError={framesError}
          basemap={basemap}
          grid={manifest.grid}
          renderGrid={manifest.render_grid}
        />
      )}

      <div>
        <h3 className="text-xs font-medium tracking-wide text-muted uppercase">
          Metrics
        </h3>
        {metrics === null ? (
          <p className="mt-1 text-xs text-muted">
            No metrics — the scheme was not simulated.
          </p>
        ) : (
          <table className="mt-1 w-full text-xs">
            <tbody>
              {metricRows(metrics).map((row) => (
                <tr key={row.key} className="border-b border-panel/60">
                  <th
                    scope="row"
                    className="py-0.5 pr-2 text-left font-normal text-muted"
                  >
                    {row.label}
                  </th>
                  <td className="py-0.5 text-right tabular-nums text-text">
                    {row.value}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      <div>
        <h3 className="text-xs font-medium tracking-wide text-muted uppercase">
          Diagnostics
        </h3>
        {diagnostics.length === 0 ? (
          <p className="mt-1 text-xs text-muted">No diagnostics.</p>
        ) : (
          <ul className="mt-1 flex flex-col gap-1 text-xs">
            {diagnostics.map((diagnostic, index) => (
              <li
                key={`${diagnostic.code}-${index}`}
                className="rounded border border-panel/60 px-2 py-1"
              >
                <span
                  className={`font-medium uppercase ${SEVERITY_CLASS[diagnostic.severity] ?? "text-muted"}`}
                >
                  {diagnostic.severity}
                </span>{" "}
                <span className="text-muted">{diagnostic.code}</span>
                <div className="text-text">{diagnostic.message}</div>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}
