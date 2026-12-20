import { useEffect, useMemo, useRef } from "react";
import { useParams } from "react-router-dom";
import { useStore } from "zustand";

import { dataSource } from "../../datasource";
import { Detail } from "../../detail/Detail";
import { formatGbpCompact } from "../../lib/format";
import { ProgressChart } from "../../session/ProgressChart";
import {
  displayedRound,
  latestRound,
  nextPinnedRound,
  roundsTotal,
  selectedRunId,
} from "../../session/selection";
import { SPEEDS, createSessionStore, formatSpeed } from "../../session/store";
import { Wall } from "../../wall/Wall";
import { Panel } from "../Panel";

function armLabel(armId: string | undefined): string {
  if (armId === undefined) {
    return "ARM";
  }
  return armId === "ultrafast" ? "ULTRA-FAST" : armId.toUpperCase();
}

export function SessionPage() {
  const { sessionId = "" } = useParams();
  const store = useMemo(
    () => createSessionStore(dataSource, sessionId),
    [sessionId],
  );

  useEffect(() => {
    void store.getState().start();
    return () => store.getState().stop();
  }, [store]);

  const speed = useStore(store, (state) => state.speed);
  const info = useStore(store, (state) => state.info);
  const manifest = useStore(store, (state) => state.manifest);
  const view = useStore(store, (state) => state.view);
  const load = useStore(store, (state) => state.load);
  const error = useStore(store, (state) => state.error);
  const selected = useStore(store, (state) => state.selectedRunId);
  const pinnedRound = useStore(store, (state) => state.pinnedRound);
  const setSpeed = useStore(store, (state) => state.setSpeed);
  const selectRun = useStore(store, (state) => state.selectRun);
  const setRound = useStore(store, (state) => state.setRound);
  const cancelRequested = useStore(store, (state) => state.cancelRequested);
  const cancelError = useStore(store, (state) => state.cancelError);
  const cancel = useStore(store, (state) => state.cancel);

  const round = displayedRound(view, pinnedRound);
  const total = roundsTotal(view);
  const latest = latestRound(view);
  const runId = selectedRunId(view, round, selected);
  const run =
    runId !== undefined && runId !== null ? view.runs[runId] : undefined;
  const siteId = info?.site_id;
  const brief = info?.brief;
  const armId = info?.arm.arm_id;
  const isReplay = dataSource.mode === "replay";

  // An explicit Detail selection belongs to the round it was made in; clear
  // it when the displayed round changes so Detail never shows a run that is
  // not on the wall.
  const lastRoundRef = useRef(round);
  useEffect(() => {
    if (lastRoundRef.current !== round) {
      lastRoundRef.current = round;
      if (selected !== null) {
        selectRun(null);
      }
    }
  }, [round, selected, selectRun]);

  return (
    <div className="flex h-full min-w-[1280px] flex-col overflow-hidden">
      <header className="flex h-12 items-center gap-4 border-b border-panel px-6 text-sm">
        <h1 className="font-semibold">Breakline</h1>
        <span className="text-muted" aria-label="Site">
          {manifest?.name ?? siteId ?? "Site"}
        </span>
        <span className="text-muted" aria-label="Event">
          {brief?.event_id ?? "Event"}
        </span>
        <span
          className={`rounded border px-2 text-xs ${
            armId === "ultrafast"
              ? "border-ultrafast text-ultrafast"
              : "border-panel text-muted"
          }`}
        >
          {armLabel(armId)}
        </span>
        <span className="rounded border border-panel px-2 text-xs text-muted">
          {isReplay ? "REPLAY" : "LIVE"}
        </span>
        <div className="ml-auto flex items-center gap-1 text-xs text-muted">
          {isReplay ? (
            <>
              <span>Speed</span>
              {SPEEDS.map((option) => (
                <button
                  key={String(option)}
                  type="button"
                  aria-pressed={speed === option}
                  className={`rounded border px-1.5 py-0.5 ${
                    speed === option
                      ? "border-text text-text"
                      : "border-panel text-muted"
                  }`}
                  onClick={() => setSpeed(option)}
                >
                  {formatSpeed(option)}
                </button>
              ))}
            </>
          ) : (
            <>
              <span>live</span>
              {view.status === "running" && (
                <button
                  type="button"
                  className="ml-2 rounded border border-panel px-2 py-0.5 text-text disabled:opacity-50"
                  disabled={cancelRequested}
                  onClick={() => void cancel()}
                >
                  {cancelRequested ? "Cancelling…" : "Cancel"}
                </button>
              )}
            </>
          )}
        </div>
      </header>

      {error !== null && (
        <p role="alert" className="px-6 pt-2 text-xs text-flooded">
          Failed to load session: {error}
        </p>
      )}
      {cancelError !== null && (
        <p role="alert" className="px-6 pt-2 text-xs text-flooded">
          Cancel failed: {cancelError}
        </p>
      )}

      <div className="grid min-h-0 flex-1 grid-cols-[260px_minmax(0,1fr)_360px] grid-rows-[minmax(0,1fr)_auto] gap-2 p-2">
        <Panel label="Brief">
          {brief ? (
            <dl className="flex flex-col gap-1 text-xs">
              <div className="flex justify-between gap-2">
                <dt className="text-muted">Event</dt>
                <dd>{brief.event_id}</dd>
              </div>
              <div className="flex justify-between gap-2">
                <dt className="text-muted">Budget</dt>
                <dd>{formatGbpCompact(brief.budget_gbp)}</dd>
              </div>
              <div className="flex justify-between gap-2">
                <dt className="text-muted">Priority areas</dt>
                <dd>
                  {brief.priority_areas && brief.priority_areas.length > 0
                    ? brief.priority_areas.join(", ")
                    : "none"}
                </dd>
              </div>
              <div className="flex justify-between gap-2">
                <dt className="text-muted">Climate uplift</dt>
                <dd>{brief.climate_uplift_pct ?? 0}%</dd>
              </div>
              <div className="flex justify-between gap-2">
                <dt className="text-muted">Max newly flooded</dt>
                <dd>{brief.max_new_flooded_properties ?? 0}</dd>
              </div>
              <div className="flex justify-between gap-2">
                <dt className="text-muted">Max downstream rise</dt>
                <dd>{brief.max_downstream_rise_m ?? 0} m</dd>
              </div>
            </dl>
          ) : (
            <span className="text-xs">Loading brief…</span>
          )}
        </Panel>

        <Panel label="Wall" className="min-h-0 overflow-auto">
          {manifest && siteId && info ? (
            <div className="flex flex-col gap-2">
              <div className="flex items-center gap-2 text-xs text-muted">
                <button
                  type="button"
                  aria-label="Previous round"
                  className="rounded border border-panel px-1.5 text-text"
                  disabled={round <= 1}
                  onClick={() => setRound(Math.max(1, round - 1))}
                >
                  ◀
                </button>
                <span>
                  Round {round} of {total}
                </span>
                <button
                  type="button"
                  aria-label="Next round"
                  className="rounded border border-panel px-1.5 text-text"
                  disabled={round >= latest}
                  onClick={() => setRound(nextPinnedRound(round, latest))}
                >
                  ▶
                </button>
              </div>
              <Wall
                view={view}
                round={round}
                source={dataSource}
                siteId={siteId}
                manifest={manifest}
                selectedRunId={runId ?? undefined}
                onSelectRun={selectRun}
              />
            </div>
          ) : (
            <span className="text-xs">
              {load === "error" ? "Session unavailable." : "Loading session…"}
            </span>
          )}
        </Panel>

        <Panel label="Detail" className="min-h-0 overflow-auto">
          <Detail
            run={run}
            source={dataSource}
            sessionId={info?.session_id ?? sessionId}
            siteId={siteId}
            manifest={manifest}
          />
        </Panel>

        <div className="col-span-3 grid grid-cols-[minmax(0,1fr)_320px] gap-2">
          <Panel label="Progress chart">
            <ProgressChart view={view} />
          </Panel>
          <Panel label="Round timing">
            {view.rounds.some((entry) => entry.endedT !== undefined) ? (
              <ul className="flex flex-col gap-1 text-xs">
                {view.rounds.map((entry) => (
                  <li key={entry.round} className="flex justify-between gap-2">
                    <span className="text-muted">Round {entry.round}</span>
                    <span className="tabular-nums">
                      LLM {(entry.llmS ?? 0).toFixed(1)} s · sim{" "}
                      {(entry.simS ?? 0).toFixed(1)} s
                    </span>
                  </li>
                ))}
              </ul>
            ) : (
              <span className="text-xs text-muted">
                No completed rounds yet.
              </span>
            )}
          </Panel>
        </div>
      </div>
    </div>
  );
}
