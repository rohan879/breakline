import { useEffect, useState } from "react";

import type { LlmCall, RunRecord, SiteManifest } from "../contracts";
import type { DataSource } from "../datasource";
import { canCompareIn3D } from "../hero3d/runs";
import type { DecodedFrames } from "../lib/blf";
import type { WallRun } from "../wall/layout";
import { loadBasemap } from "../wall/assets";
import { DetailMap } from "./DetailMap";
import { runGeoJson, runJson, toRunRecord } from "./export";
import { fullWindowRows, metricRows, sortDiagnostics } from "./metrics";
import { loadOutline, type OutlineRing } from "./outline";
import { displayRationale, originLine } from "./rationale";

const SEVERITY_CLASS: Record<string, string> = {
  critical: "text-flooded",
  warning: "text-defence",
  info: "text-muted",
};

export interface DetailProps {
  run: WallRun | undefined;
  /** The verified full-window run `v-<run_id>`, when the session has one. */
  verifiedRun?: RunRecord;
  /** The session's do-nothing run, for the difference map. */
  baseline?: RunRecord;
  /** The round's LLM call for this scheme's strategist, for the origin line. */
  call?: LlmCall | null;
  source: DataSource;
  sessionId: string | undefined;
  siteId: string | undefined;
  manifest: SiteManifest | null;
}

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

function downloadText(filename: string, text: string, type: string): void {
  const blob = new Blob([text], { type });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 0);
}

interface RunDetailProps {
  run: WallRun;
  verifiedRun?: RunRecord;
  baseline?: RunRecord;
  call?: LlmCall | null;
  source: DataSource;
  sessionId: string | undefined;
  siteId: string | undefined;
  manifest: SiteManifest | null;
  basemap: CanvasImageSource | null;
}

/**
 * Detail of the selected run (WEB §4.2): large animated depth map with
 * diagnostic pins, difference map and recorded-outline toggles, metrics,
 * full-window block, diagnostics, rationale and exports.
 */
function RunDetail({
  run,
  verifiedRun,
  baseline: reference,
  call,
  source,
  sessionId,
  siteId,
  manifest,
  basemap,
}: RunDetailProps) {
  const runId = run.run_id;
  const baselineRunId = reference?.run_id;
  const wantsFrames = run.simulated && run.frames_file !== null;

  const [showDifference, setShowDifference] = useState(false);
  const [showOutline, setShowOutline] = useState(false);

  const frameKey =
    wantsFrames && sessionId !== undefined ? `${sessionId}/${runId}` : null;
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
    if (frameKey === null || sessionId === undefined) {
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

  const differenceAvailable =
    wantsFrames &&
    sessionId !== undefined &&
    baselineRunId !== undefined &&
    baselineRunId !== runId;

  const [baseline, setBaseline] = useState<{
    runId: string;
    max: Uint8Array | null;
    error: string | null;
  } | null>(null);
  const baselineLoaded =
    showDifference && baseline !== null && baseline.runId === baselineRunId;
  const baselineMax = baselineLoaded ? baseline.max : null;
  const baselineError = baselineLoaded ? baseline.error : null;

  useEffect(() => {
    if (
      !showDifference ||
      !differenceAvailable ||
      sessionId === undefined ||
      baselineRunId === undefined
    ) {
      return;
    }
    let cancelled = false;
    source.frames(sessionId, baselineRunId).then(
      (decoded) => {
        if (!cancelled) {
          setBaseline({
            runId: baselineRunId,
            max: decoded.max,
            error: null,
          });
        }
      },
      (error: unknown) => {
        if (!cancelled) {
          setBaseline({
            runId: baselineRunId,
            max: null,
            error: errorMessage(error),
          });
        }
      },
    );
    return () => {
      cancelled = true;
    };
  }, [showDifference, differenceAvailable, source, sessionId, baselineRunId]);

  const isValidationEvent =
    manifest?.validation_events.includes(run.event_id) ?? false;

  const [outline, setOutline] = useState<OutlineRing[] | null>(null);
  useEffect(() => {
    if (!showOutline || !isValidationEvent || siteId === undefined) {
      return;
    }
    const controller = new AbortController();
    loadOutline(source, siteId, run.event_id, controller.signal).then(
      (rings) => {
        if (!controller.signal.aborted) {
          setOutline(rings);
        }
      },
    );
    return () => controller.abort();
  }, [showOutline, isValidationEvent, source, siteId, run.event_id]);

  const diagnostics = sortDiagnostics(run.diagnostics);
  const metrics = run.metrics;
  const windowLabel = run.window === "full" ? "full window" : "screen";
  const fullMetrics = verifiedRun?.metrics ?? null;
  const rationale = displayRationale(run.scheme.rationale);

  const onExport = () => {
    const record = toRunRecord(run);
    downloadText(
      `${record.run_id}.geojson`,
      runGeoJson(record),
      "application/geo+json",
    );
    downloadText(`${record.run_id}.json`, runJson(record), "application/json");
  };

  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-col gap-2">
        <div>
          <div className="font-semibold text-text">{run.scheme.label}</div>
          <div className="text-xs text-muted">
            {run.run_id} · {windowLabel}
            {run.round !== null ? ` · round ${run.round}` : ""}
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {canCompareIn3D(run, reference) && sessionId !== undefined && (
            <a
              href={`#/hero/${encodeURIComponent(sessionId)}?compare=${encodeURIComponent(runId)}`}
              className="rounded border border-action px-2 py-1 text-caption font-semibold text-action"
            >
              Compare in 3D
            </a>
          )}
          {wantsFrames && sessionId !== undefined && (
            <a
              href={`#/hero/${encodeURIComponent(sessionId)}?run=${encodeURIComponent(runId)}`}
              className="rounded border border-control px-2 py-1 text-xs text-text"
            >
              Open in 3D
            </a>
          )}
          <button
            type="button"
            className="rounded border border-control px-2 py-1 text-xs text-text"
            onClick={onExport}
          >
            Export
          </button>
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-1 text-xs">
        <button
          type="button"
          aria-pressed={showDifference}
          disabled={!differenceAvailable}
          className={`rounded border px-1.5 py-0.5 disabled:opacity-40 ${
            showDifference
              ? "border-text text-text"
              : "border-control text-muted"
          }`}
          onClick={() => setShowDifference((value) => !value)}
        >
          Difference vs do nothing
        </button>
        {isValidationEvent && (
          <button
            type="button"
            aria-pressed={showOutline}
            className={`rounded border px-1.5 py-0.5 ${
              showOutline
                ? "border-text text-text"
                : "border-control text-muted"
            }`}
            onClick={() => setShowOutline((value) => !value)}
          >
            Recorded outline
          </button>
        )}
      </div>
      {showDifference && baselineError !== null && (
        <p role="alert" className="text-xs text-flooded">
          Do-nothing frames failed to load: {baselineError}
        </p>
      )}

      {manifest && (
        <DetailMap
          key={run.run_id}
          run={run}
          frames={frames}
          framesError={framesError}
          basemap={basemap}
          grid={manifest.grid}
          renderGrid={manifest.render_grid}
          baselineMax={baselineMax}
          showDifference={showDifference}
          outline={outline}
          showOutline={showOutline && isValidationEvent}
        />
      )}

      <div>
        {rationale !== null ? (
          <>
            <h3 className="text-caption font-semibold text-muted">Rationale</h3>
            <blockquote className="mt-1 border-l-2 border-rule pl-2 text-ui italic">
              “{rationale}”
            </blockquote>
          </>
        ) : run.scheme.origin.kind === "ai" && (
          <p className="text-ui">Rationale unavailable</p>
        )}
        <div className="mt-1 text-caption text-muted">
          {originLine(run.scheme, call)}
        </div>
      </div>

      <div>
        <h3 className="text-xs font-semibold tracking-wide text-muted uppercase">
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
                <tr key={row.key} className="border-b border-rule/60">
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

      {metrics !== null && fullMetrics !== null && verifiedRun !== undefined && (
        <div>
          <h3 className="text-xs font-semibold tracking-wide text-muted uppercase">
            Full window ({verifiedRun.run_id})
          </h3>
          <table className="mt-1 w-full text-xs">
            <thead>
              <tr className="text-muted">
                <th scope="col" className="text-left font-normal" />
                <th scope="col" className="text-right font-normal">
                  Screen
                </th>
                <th scope="col" className="text-right font-normal">
                  Full window
                </th>
              </tr>
            </thead>
            <tbody>
              {fullWindowRows(metrics, fullMetrics).map((row) => (
                <tr key={row.key} className="border-b border-rule/60">
                  <th
                    scope="row"
                    className="py-0.5 pr-2 text-left font-normal text-muted"
                  >
                    {row.label}
                  </th>
                  <td className="py-0.5 text-right tabular-nums text-text">
                    {row.screen}
                  </td>
                  <td className="py-0.5 text-right tabular-nums text-text">
                    {row.full}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <div>
        <h3 className="text-xs font-semibold tracking-wide text-muted uppercase">
          Diagnostics
        </h3>
        {diagnostics.length === 0 ? (
          <p className="mt-1 text-xs text-muted">No diagnostics.</p>
        ) : (
          <ul className="mt-1 flex flex-col gap-1 text-xs">
            {diagnostics.map((diagnostic, index) => (
              <li
                key={`${diagnostic.code}-${index}`}
                className="rounded border border-rule/60 px-2 py-1"
              >
                <span
                  className={`font-semibold uppercase ${SEVERITY_CLASS[diagnostic.severity] ?? "text-muted"}`}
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

/**
 * Detail panel (WEB §4.2). The per-run body is keyed by run id so toggles
 * and loaded layers reset when another run is selected.
 */
export function Detail({
  run,
  verifiedRun,
  baseline: reference,
  call,
  source,
  sessionId,
  siteId,
  manifest,
}: DetailProps) {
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

  if (run === undefined) {
    return (
      <p className="text-xs text-muted">Select a tile to see its details.</p>
    );
  }

  return (
    <RunDetail
      key={run.run_id}
      run={run}
      verifiedRun={verifiedRun}
      baseline={reference}
      call={call}
      source={source}
      sessionId={sessionId}
      siteId={siteId}
      manifest={manifest}
      basemap={basemap}
    />
  );
}
