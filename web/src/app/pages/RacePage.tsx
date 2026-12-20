import { useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useStore } from "zustand";

import type { SessionInfo, SiteManifest } from "../../contracts";
import { dataSource } from "../../datasource";
import { formatScore, modelLabel } from "../../lib/format";
import type { SessionView } from "../../lib/reducer";
import { MiniWall } from "../../race/MiniWall";
import { RaceChart } from "../../race/RaceChart";
import { columnClock, finalResultLabel } from "../../race/model";
import { createRaceStore } from "../../race/store";
import { SPEEDS, formatSpeed } from "../../session/store";
import { loadSiteAssets, type SiteAssets } from "../../wall/assets";
import { methodLabel } from "../landing";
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
}

function RaceColumn({
  label,
  sessionId,
  info,
  view,
  bundle,
  clockT,
  endT,
}: RaceColumnProps) {
  const best = view.best[view.best.length - 1];
  const roundsDone = view.rounds.filter(
    (round) => round.endedT !== undefined,
  ).length;
  const roundsTotal = Math.max(info?.arm.rounds ?? 0, view.rounds.length);
  const model = info?.arm.proposer_model;

  return (
    <Panel label={label}>
      <div className="flex flex-col gap-3">
        <div className="flex flex-wrap items-center justify-between gap-2 text-ui">
          <span className="text-muted">{model ? modelLabel(model) : null}</span>
          <span data-testid="race-clock" className="tabular-nums">
            Replay elapsed · {columnClock(clockT, endT).toFixed(1)} s
          </span>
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
          <div className="h-60 w-full rounded border border-rule/60" />
        )}

        <dl className="grid grid-cols-2 gap-2 text-ui">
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
  const nameA = infoA ? methodLabel(infoA.arm.arm_id) : "Session a";
  const nameB = infoB ? methodLabel(infoB.arm.arm_id) : "Session b";
  const result = finalResultLabel(summary, nameA, nameB);

  return (
    <div className="mx-auto flex w-full max-w-6xl flex-col gap-4 px-8 py-5">
      <header className="flex items-center gap-4">
        <h1 className="text-title font-bold">Race</h1>
        <Link to="/evidence" className="text-ui font-semibold text-action hover:underline">
          View evidence →
        </Link>
        <div className="ml-auto flex items-center gap-1 text-ui text-muted">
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

      {load !== "loading" && !error && result && summary && (
        <section aria-label="Final result" className="border-t border-rule pt-3">
          <h2 className="text-ui font-semibold text-action">
            Final result{summary.target !== null && ` · Target score ${formatScore(summary.target)}`}
          </h2>
          <p data-testid="race-summary" className="mt-1 text-outcome font-bold tracking-tight tabular-nums">
            {result}
          </p>
        </section>
      )}

      {load !== "loading" && !error && (
        <>
          <div className="grid grid-cols-2 gap-4">
            <RaceColumn
              label={nameA}
              sessionId={aId}
              info={infoA}
              view={viewA}
              bundle={bundleA}
              clockT={clockT}
              endT={endA}
            />
            <RaceColumn
              label={nameB}
              sessionId={bId}
              info={infoB}
              view={viewB}
              bundle={columnB}
              clockT={clockT}
              endT={endB}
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
        </>
      )}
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
        <h1 className="text-title font-bold">Race</h1>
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
