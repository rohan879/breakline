import { useEffect, useMemo, useState, useSyncExternalStore } from "react";

import type { SiteManifest } from "../contracts";
import type { DataSource } from "../datasource";
import type { SessionView } from "../lib/reducer";
import { nextPinnedRound } from "../session/selection";
import { loadSiteAssets, type SiteAssets } from "./assets";
import { RunFramesStore } from "./frames";
import { buildWallSlots, type WallRun, type WallSlot } from "./layout";
import { Tile } from "./Tile";
import { tileState } from "./tileInfo";

const noSubscribe = () => () => {};
const noVersion = () => 0;

interface AssetsState {
  source: DataSource;
  siteId: string;
  manifest: SiteManifest;
  assets?: SiteAssets;
  error?: string;
}

function wantsFrames(run: WallRun | undefined): boolean {
  return run !== undefined && run.simulated && run.frames_file !== null;
}

export interface WallProps {
  view: SessionView;
  round: number;
  source: DataSource;
  siteId: string;
  manifest: SiteManifest;
  selectedRunId?: string;
  onSelectRun?: (runId: string) => void;
  /** Latest round for the scrubber, shown beside the do-nothing reference. */
  latestRound: number;
  onChangeRound: (round: number | null) => void;
}

export function Wall({
  view,
  round,
  source,
  siteId,
  manifest,
  selectedRunId,
  onSelectRun,
  latestRound,
  onChangeRound,
}: WallProps) {
  const grid = manifest.grid;
  const renderGrid = manifest.render_grid;
  const sessionId = view.info?.session_id;

  const slots = useMemo(() => buildWallSlots(view, round), [view, round]);

  const baselineRunId =
    view.baselineRunId ??
    (view.runs["b-nothing"] !== undefined ? "b-nothing" : undefined);
  const baselineRun = baselineRunId ? view.runs[baselineRunId] : undefined;

  const [assetsState, setAssetsState] = useState<AssetsState | null>(null);
  useEffect(() => {
    let cancelled = false;
    loadSiteAssets(source, siteId)
      .then((loaded) => {
        if (!cancelled) {
          setAssetsState({ source, siteId, manifest, assets: loaded });
        }
      })
      .catch((error: unknown) => {
        if (!cancelled) {
          setAssetsState({
            source,
            siteId,
            manifest,
            error: error instanceof Error ? error.message : String(error),
          });
        }
      });
    return () => {
      cancelled = true;
    };
  }, [source, siteId, manifest]);

  const currentAssets =
    assetsState !== null &&
    assetsState.source === source &&
    assetsState.siteId === siteId &&
    assetsState.manifest === manifest
      ? assetsState
      : null;
  const assets = currentAssets?.assets ?? null;
  const assetsError = currentAssets?.error ?? null;

  const visibleRunIds = useMemo(() => {
    const ids = new Set<string>();
    for (const run of [...slots.map((slot) => slot.run), baselineRun]) {
      if (run !== undefined && wantsFrames(run)) {
        ids.add(run.run_id);
      }
    }
    return [...ids];
  }, [slots, baselineRun]);

  // One bitmap set per run for the whole session, shared by every tile.
  const store = useMemo(
    () => (sessionId ? new RunFramesStore(source, sessionId) : null),
    [source, sessionId],
  );
  useEffect(() => () => store?.clear(), [store]);
  useSyncExternalStore(
    store?.subscribe ?? noSubscribe,
    store?.getVersion ?? noVersion,
  );
  useEffect(() => {
    store?.request(visibleRunIds);
  }, [store, visibleRunIds]);

  const doNothingFlooded = baselineRun?.flooded_buildings ?? null;

  const baselineSlot: WallSlot | undefined = baselineRun
    ? {
        index: 0,
        row: 0,
        col: 0,
        runId: baselineRun.run_id,
        run: baselineRun,
        escalated: false,
        isBestOfRound: false,
        state: tileState(baselineRun),
        pending: false,
      }
    : undefined;

  const armRounds = view.info?.arm.rounds ?? 0;
  const roundsTotal = Math.max(
    armRounds > 0 ? armRounds : view.rounds.length,
    round,
  );

  return (
    <div className="flex h-full min-h-0 flex-col gap-2">
      <div className="flex shrink-0 items-center gap-2 text-xs text-muted">
        <button
          type="button"
          aria-label="Previous round"
          className="rounded border border-control px-1.5 py-0.5 text-text disabled:opacity-50"
          disabled={round <= 1}
          onClick={() => onChangeRound(Math.max(1, round - 1))}
        >
          ◀
        </button>
        <span>
          Round {round} of {roundsTotal}
        </span>
        <button
          type="button"
          aria-label="Next round"
          className="rounded border border-control px-1.5 py-0.5 text-text disabled:opacity-50"
          disabled={round >= latestRound}
          onClick={() => onChangeRound(nextPinnedRound(round, latestRound))}
        >
          ▶
        </button>
        {baselineSlot && (
          <div className="ml-auto h-16 w-44 [@media(min-height:960px)]:h-24">
            <Tile
              slot={baselineSlot}
              bitmaps={store?.bitmaps(baselineSlot.run!.run_id) ?? null}
              framesFailed={store?.failed(baselineSlot.run!.run_id) ?? false}
              doNothingFlooded={doNothingFlooded}
              assets={assets}
              grid={grid}
              renderGrid={renderGrid}
              selected={
                baselineRun !== undefined &&
                baselineRun.run_id === selectedRunId
              }
              onSelect={onSelectRun}
            />
          </div>
        )}
      </div>

      {assetsError !== null && (
        <p role="alert" className="text-xs text-flooded">
          Failed to load site assets: {assetsError}
        </p>
      )}

      <div
        data-testid="wall-grid"
        className="grid min-h-[324px] flex-1 grid-cols-4 grid-rows-4 gap-1 [@media(min-height:900px)]:gap-2"
      >
        {slots.map((slot) => {
          const hasTile = slot.run !== undefined || slot.pending;
          if (!hasTile) {
            return (
              <div
                key={slot.index}
                className="min-h-0 rounded border border-rule/60"
              />
            );
          }
          return (
            <Tile
              key={slot.index}
              slot={slot}
              bitmaps={
                slot.runId !== undefined
                  ? (store?.bitmaps(slot.runId) ?? null)
                  : null
              }
              framesFailed={
                slot.runId !== undefined && (store?.failed(slot.runId) ?? false)
              }
              doNothingFlooded={doNothingFlooded}
              assets={assets}
              grid={grid}
              renderGrid={renderGrid}
              selected={
                slot.runId !== undefined && slot.runId === selectedRunId
              }
              onSelect={onSelectRun}
            />
          );
        })}
      </div>
    </div>
  );
}
