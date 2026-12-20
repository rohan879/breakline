import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useStore } from "zustand";

import type { DataIndex } from "../../contracts";
import { dataSource } from "../../datasource";
import { Detail } from "../../detail/Detail";
import { referenceIdFor } from "../../hero3d/runs";
import { formatGbpCompact } from "../../lib/format";
import { racePair, racePath } from "../../race/model";
import { ProgressChart } from "../../session/ProgressChart";
import { TimingBars } from "../../session/TimingBars";
import {
  displayedRound,
  latestRound,
  selectedRunId,
  simulationCounts,
} from "../../session/selection";
import { SPEEDS, createSessionStore, formatSpeed } from "../../session/store";
import { Wall } from "../../wall/Wall";
import { methodLabel, validationLabel } from "../landing";
import { Panel } from "../Panel";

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

  const [index, setIndex] = useState<DataIndex | null>(null);
  useEffect(() => {
    let active = true;
    dataSource.index().then(
      (data) => { if (active) setIndex(data); },
      () => { /* The session remains usable without optional index metadata. */ },
    );
    return () => { active = false; };
  }, []);
  const pair = useMemo(() => index && racePair(index, "story"), [index]);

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
  const latest = latestRound(view);
  const runId = selectedRunId(view, round, selected);
  const run =
    runId !== undefined && runId !== null ? view.runs[runId] : undefined;
  const strategist = run?.scheme.origin.strategist ?? null;
  const runRound =
    run !== undefined && run.round !== null
      ? view.rounds.find((entry) => entry.round === run.round)
      : undefined;
  const runCall =
    strategist !== null && runRound !== undefined
      ? (runRound.calls[strategist] ?? null)
      : null;
  const siteId = info?.site_id;
  const brief = info?.brief;
  const armId = info?.arm.arm_id;
  const site = index?.sites.find((entry) => entry.site_id === siteId);
  const { feasible, simulated } = simulationCounts(view);
  const lifecycle = error ? "unavailable" : view.status === "idle" ? "loading" : view.status;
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
      <header className="flex shrink-0 items-center gap-5 border-b border-rule px-5 py-2 text-ui">
        <div>
          <div className="flex items-center gap-3">
            <Link to="/" className="text-body font-bold text-action">Breakline</Link>
            <h1 className="text-title font-bold">
              {manifest?.name ?? siteId ?? "Site"}{" "}
              <span className={armId === "ultrafast" ? "text-ultrafast" : ""}>
                {armId && methodLabel(armId)}
              </span>
            </h1>
            {pair && (sessionId === pair.a || sessionId === pair.b) && (
              <Link to={racePath(pair)} className="text-ui font-semibold text-action hover:underline">
                Race models →
              </Link>
            )}
          </div>
          <div className="mt-1 flex items-center gap-3 text-caption text-muted">
            <span>{brief?.event_id}</span>
            <span className={`rounded border px-1.5 ${site?.validated === false ? "border-flooded text-flooded" : "border-control"}`}>
              {site ? validationLabel(site) : "Validation unknown"}
            </span>
            <span className="capitalize">{lifecycle}</span>
          </div>
        </div>
        {info && !error && (
          <div className="border-l border-rule pl-5 tabular-nums">
            <p className="text-title font-bold tracking-tight [@media(min-height:900px)]:text-outcome">
              {feasible} feasible / {simulated} simulated
            </p>
            <p className="text-muted">
              {run?.simulated && run.metrics
                ? `Selected · ${run.metrics.properties_protected} protected${run.metrics.feasible ? "" : " · infeasible"}`
                : "Selected · protection unavailable"}
            </p>
          </div>
        )}
        <div className="ml-auto flex items-center gap-1 text-ui text-muted">
          {isReplay ? (
            <>
              <span>Replay speed</span>
              {SPEEDS.map((option) => (
                <button
                  key={String(option)}
                  type="button"
                  aria-pressed={speed === option}
                  className={`rounded border px-1.5 py-0.5 ${
                    speed === option
                      ? "border-text text-text"
                      : "border-control text-muted"
                  }`}
                  onClick={() => setSpeed(option)}
                >
                  {formatSpeed(option)}
                </button>
              ))}
            </>
          ) : info?.status === "running" && view.status === "running" && (
            <button
              type="button"
              className="ml-2 rounded border border-control px-2 py-0.5 text-text disabled:opacity-50"
              disabled={cancelRequested}
              onClick={() => void cancel()}
            >
              {cancelRequested ? "Cancelling…" : "Cancel"}
            </button>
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
            <Wall
              view={view}
              round={round}
              source={dataSource}
              siteId={siteId}
              manifest={manifest}
              selectedRunId={runId ?? undefined}
              onSelectRun={selectRun}
              latestRound={latest}
              onChangeRound={setRound}
            />
          ) : (
            <span className="text-xs">
              {load === "error" ? "Session unavailable." : "Loading session…"}
            </span>
          )}
        </Panel>

        <Panel label="Detail" className="min-h-0 overflow-auto">
          <Detail
            run={run}
            verifiedRun={
              runId !== undefined && runId !== null
                ? view.runs[`v-${runId}`]
                : undefined
            }
            baseline={run && view.runs[referenceIdFor(run.window)]}
            call={runCall}
            source={dataSource}
            sessionId={info?.session_id ?? sessionId}
            siteId={siteId}
            manifest={manifest}
          />
        </Panel>

        <div className="col-span-3 grid grid-cols-[minmax(0,1fr)_320px] gap-2">
          <ProgressChart key={sessionId} view={view} index={index} source={dataSource} />
          <Panel label="Round timing">
            <TimingBars view={view} />
          </Panel>
        </div>
      </div>
    </div>
  );
}
