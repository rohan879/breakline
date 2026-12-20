import { useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useStore } from "zustand";

import type { SessionInfo, SiteManifest } from "../../contracts";
import { dataSource } from "../../datasource";
import { formatScore, modelLabel } from "../../lib/format";
import type { SessionView } from "../../lib/reducer";
import { MiniWall } from "../../race/MiniWall";
import { RaceChart } from "../../race/RaceChart";
import { columnClock } from "../../race/model";
import { createRaceStore } from "../../race/store";
import { SPEEDS, formatSpeed } from "../../session/store";
import { loadSiteAssets, type SiteAssets } from "../../wall/assets";
import { armLabel } from "../landing";
import { Panel } from "../Panel";

interface SiteBundle {
  siteId: string | null;
  manifest: SiteManifest | null;
  assets: SiteAssets | null;
  error: string | null;
}

const EMPTY_BUNDLE: SiteBundle = {
  siteId: null,
  manifest: null,
  assets: null,
  error: null,
};

/** Site manifest and map assets for one column; null skips loading. */
function useSiteBundle(siteId: string | null): SiteBundle {
  const [bundle, setBundle] = useState<SiteBundle>(EMPTY_BUNDLE);
  useEffect(() => {
    if (siteId === null) {
      return;
    }
    let cancelled = false;
    (async () => {
      try {
        const manifest = await dataSource.manifest(siteId);
        const assets = await loadSiteAssets(dataSource, siteId);
        if (!cancelled) {
          setBundle({ siteId, manifest, assets, error: null });
        }
      } catch (error) {
        if (!cancelled) {
          setBundle({
            siteId,
            manifest: null,
            assets: null,
            error: error instanceof Error ? error.message : String(error),
          });
        }
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [siteId]);
  return bundle.siteId === siteId ? bundle : EMPTY_BUNDLE;
}

interface RaceColumnProps {
  label: string;
  sessionId: string;
  info: SessionInfo | null;
  view: SessionView;
  bundle: SiteBundle;
  clockT: number;
  endT: number;
  reachedT: number | null;
}

function RaceColumn({
  label,
  sessionId,
  info,
  view,
  bundle,
  clockT,
  endT,
  reachedT,
}: RaceColumnProps) {
  const best = view.best[view.best.length - 1];
  const roundsDone = view.rounds.filter(
    (round) => round.endedT !== undefined,
  ).length;
  const roundsTotal = Math.max(info?.arm.rounds ?? 0, view.rounds.length);
  const armId = info?.arm.arm_id ?? "";
  const model = info?.arm.proposer_model;

  return (
    <Panel label={label}>
      <div className="flex flex-col gap-3">
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <span
            className={`rounded border px-2 ${
              armId === "ultrafast"
                ? "border-ultrafast text-ultrafast"
                : "border-panel text-muted"
            }`}
          >
            {armLabel(armId)}
          </span>
          {model !== null && model !== undefined && (
            <span className="text-muted">{modelLabel(model)}</span>
          )}
        </div>

        <div
          data-testid="race-clock"
          className="text-4xl font-semibold tabular-nums text-text"
        >
          {columnClock(clockT, endT).toFixed(1)} s
        </div>

        {bundle.manifest !== null && info !== null ? (
          <MiniWall
            view={view}
            source={dataSource}
            sessionId={sessionId}
            manifest={bundle.manifest}
            assets={bundle.assets}
          />
        ) : (
          <div className="aspect-square w-full rounded border border-panel/40" />
        )}

        <dl className="grid grid-cols-2 gap-2 text-xs">
          <div>
            <dt className="text-muted">Best score</dt>
            <dd data-testid="race-best" className="tabular-nums text-text">
              {best !== undefined ? formatScore(best.score) : "—"}
            </dd>
          </div>
          <div>
            <dt className="text-muted">Rounds done</dt>
            <dd data-testid="race-rounds" className="tabular-nums text-text">
              {roundsDone}
              {roundsTotal > 0 ? ` / ${roundsTotal}` : ""}
            </dd>
          </div>
          <div>
            <dt className="text-muted">Time to target</dt>
            <dd data-testid="race-reached" className="tabular-nums text-text">
              {reachedT === null ? "not reached" : `${reachedT.toFixed(1)} s`}
            </dd>
          </div>
        </dl>
      </div>
    </Panel>
  );
}

function RaceView({ aId, bId }: { aId: string; bId: string }) {
  const store = useMemo(
    () => createRaceStore(dataSource, aId, bId),
    [aId, bId],
  );

  useEffect(() => {
    void store.getState().start();
    return () => store.getState().stop();
  }, [store]);

  const speed = useStore(store, (state) => state.speed);
  const load = useStore(store, (state) => state.load);
  const error = useStore(store, (state) => state.error);
  const infoA = useStore(store, (state) => state.infoA);
  const infoB = useStore(store, (state) => state.infoB);
  const viewA = useStore(store, (state) => state.viewA);
  const viewB = useStore(store, (state) => state.viewB);
  const clockT = useStore(store, (state) => state.clockT);
  const endA = useStore(store, (state) => state.endA);
  const endB = useStore(store, (state) => state.endB);
  const summary = useStore(store, (state) => state.summary);
  const setSpeed = useStore(store, (state) => state.setSpeed);

  const siteA = infoA?.site_id ?? null;
  const siteB = infoB?.site_id ?? null;
  const bundleA = useSiteBundle(siteA);
  const bundleB = useSiteBundle(
    siteB !== null && siteB !== siteA ? siteB : null,
  );
  const columnB = siteB !== null && siteB === siteA ? bundleA : bundleB;
  const bundleError = bundleA.error ?? columnB.error;

  return (
    <div className="mx-auto flex max-w-5xl flex-col gap-4 p-8">
      <header className="flex items-center gap-4">
        <h1 className="text-2xl font-semibold">Race</h1>
        <div className="ml-auto flex items-center gap-1 text-xs text-muted">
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
        </div>
      </header>

      {error !== null && (
        <p role="alert" className="text-xs text-flooded">
          Failed to load race: {error}
        </p>
      )}
      {bundleError !== null && (
        <p role="alert" className="text-xs text-flooded">
          Failed to load site assets: {bundleError}
        </p>
      )}
      {load === "loading" && error === null && (
        <p className="text-xs text-muted">Loading sessions…</p>
      )}

      <div className="grid grid-cols-2 gap-4">
        <RaceColumn
          label="Session a"
          sessionId={aId}
          info={infoA}
          view={viewA}
          bundle={bundleA}
          clockT={clockT}
          endT={endA}
          reachedT={summary?.a.reachedT ?? null}
        />
        <RaceColumn
          label="Session b"
          sessionId={bId}
          info={infoB}
          view={viewB}
          bundle={columnB}
          clockT={clockT}
          endT={endB}
          reachedT={summary?.b.reachedT ?? null}
        />
      </div>

      <Panel label="Progress">
        <RaceChart
          viewA={viewA}
          viewB={viewB}
          infoA={infoA}
          infoB={infoB}
          summary={summary}
          maxT={Math.max(endA, endB)}
        />
      </Panel>
    </div>
  );
}

export function RacePage() {
  const [params] = useSearchParams();
  const a = params.get("a") ?? "";
  const b = params.get("b") ?? "";

  if (a === "" || b === "") {
    return (
      <div className="mx-auto max-w-6xl p-8">
        <h1 className="text-2xl font-semibold">Race</h1>
        <p className="mt-2 text-sm text-muted">
          No race pair selected.{" "}
          <Link to="/" className="text-text underline-offset-2 hover:underline">
            Back to landing
          </Link>
        </p>
      </div>
    );
  }

  return <RaceView key={`${a}|${b}`} aId={a} bId={b} />;
}
