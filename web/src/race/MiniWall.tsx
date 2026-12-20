import { useEffect, useMemo, useSyncExternalStore } from "react";

import type { SiteManifest } from "../contracts";
import type { DataSource } from "../datasource";
import type { SessionView } from "../lib/reducer";
import { latestRound } from "../session/selection";
import type { SiteAssets } from "../wall/assets";
import { RunFramesStore } from "../wall/frames";
import { Tile } from "../wall/Tile";
import { miniSlots } from "./model";

const noSubscribe = () => () => {};
const noVersion = () => 0;

export interface MiniWallProps {
  view: SessionView;
  source: DataSource;
  sessionId: string;
  manifest: SiteManifest;
  assets: SiteAssets | null;
}

/**
 * The 2 x 2 miniature wall (WEB §4.5): the current round's best four runs,
 * drawn with the same tiles as the full wall.
 */
export function MiniWall({
  view,
  source,
  sessionId,
  manifest,
  assets,
}: MiniWallProps) {
  const round = latestRound(view);
  const slots = useMemo(() => miniSlots(view, round), [view, round]);

  const store = useMemo(
    () => new RunFramesStore(source, sessionId),
    [source, sessionId],
  );
  useEffect(() => () => store.clear(), [store]);
  useSyncExternalStore(
    store?.subscribe ?? noSubscribe,
    store?.getVersion ?? noVersion,
  );

  const runIds = useMemo(
    () =>
      slots
        .filter(
          (slot) =>
            slot.run !== undefined &&
            slot.run.simulated &&
            slot.run.frames_file !== null,
        )
        .map((slot) => slot.runId!),
    [slots],
  );
  useEffect(() => {
    store.request(runIds);
  }, [store, runIds]);

  const baselineRunId =
    view.baselineRunId ??
    (view.runs["b-nothing"] !== undefined ? "b-nothing" : undefined);
  const doNothingFlooded =
    baselineRunId !== undefined
      ? (view.runs[baselineRunId]?.flooded_buildings ?? null)
      : null;

  return (
    <div
      data-testid="race-mini-wall"
      className="mx-auto grid h-[clamp(13rem,27vh,20rem)] w-full max-w-96 [@media(min-height:980px)]:h-80 grid-cols-2 grid-rows-2 gap-1"
    >
      {slots.map((slot) =>
        slot.run === undefined ? (
          <div
            key={slot.index}
            className="min-h-0 rounded border border-rule/60"
          />
        ) : (
          <Tile
            key={slot.index}
            slot={slot}
            bitmaps={store.bitmaps(slot.runId!)}
            framesFailed={store.failed(slot.runId!)}
            doNothingFlooded={doNothingFlooded}
            assets={assets}
            grid={manifest.grid}
            renderGrid={manifest.render_grid}
          />
        ),
      )}
    </div>
  );
}
