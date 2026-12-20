import type { Event, RunRecord, SessionInfo, SiteManifest } from "../contracts";
import { dataSource } from "../datasource";
import type { DecodedFrames } from "../datasource/types";
import { VERIFIED_BASELINE_RUN, BASELINE_RUN } from "../hero3d/runs";
import type { SessionView } from "../lib/reducer";
import { loadEvent, loadIndex, loadManifest, loadSessionView, storyFor } from "./siteData";

export interface FloodStory {
  session: SessionInfo;
  view: SessionView;
  manifest: SiteManifest;
  event: Event;
  /** The do-nothing run shown: the full-window `v-b-nothing`, else the screen `b-nothing`. */
  run: RunRecord;
}

/** Do-nothing run to replay: full window first (whole event), else screening window. */
export function pickDoNothing(view: SessionView): RunRecord | null {
  for (const id of [VERIFIED_BASELINE_RUN, BASELINE_RUN]) {
    const r = view.runs[id];
    if (r && r.frames_file) return r;
  }
  return null;
}

const stories = new Map<string, Promise<FloodStory | null>>();

/** The site's story recording and its do-nothing run; null when the site has none. */
export function loadFloodStory(siteId: string): Promise<FloodStory | null> {
  let p = stories.get(siteId);
  if (!p) {
    p = (async () => {
      const index = await loadIndex();
      const session = storyFor(index, siteId);
      if (!session) return null;
      const [view, manifest] = await Promise.all([loadSessionView(session.session_id), loadManifest(siteId)]);
      const run = pickDoNothing(view);
      if (!run) return null;
      const event = await loadEvent(siteId, run.event_id);
      return { session, view, manifest, event, run };
    })();
    p.catch(() => stories.delete(siteId));
    stories.set(siteId, p);
  }
  return p;
}

const frames = new Map<string, Promise<DecodedFrames>>();
export function loadStoryFrames(story: FloodStory): Promise<DecodedFrames> {
  const key = `${story.session.session_id}/${story.run.run_id}`;
  let p = frames.get(key);
  if (!p) {
    p = dataSource.frames(story.session.session_id, story.run.run_id, `sessions/${story.session.session_id}/${story.run.frames_file}`);
    p.catch(() => frames.delete(key));
    frames.set(key, p);
  }
  return p;
}

export interface ReachedBuilding {
  id: number;
  units: number;
  /** Seconds from the run's window start of the first frame with water on any of its cells; null if never in a frame. */
  firstS: number | null;
}

/**
 * When water first reached each building that floods in the run (logged
 * `flooded_buildings`, homes only). Only buildings the run counts as flooded
 * are included, so the final count matches the logged metric's buildings.
 */
export function firstReached(
  buildings: readonly { id: number; units: number; cells: readonly number[] }[],
  flooded: readonly number[],
  frameList: readonly Uint8Array[],
  frameTimes: readonly number[],
): ReachedBuilding[] {
  const out: ReachedBuilding[] = [];
  for (const id of flooded) {
    const b = buildings[id];
    if (!b || b.units <= 0) continue;
    let firstS: number | null = null;
    for (let k = 0; k < frameList.length && firstS === null; k++) {
      const f = frameList[k]!;
      for (const c of b.cells) {
        if ((f[c] ?? 0) > 0) {
          firstS = frameTimes[k] ?? null;
          break;
        }
      }
    }
    out.push({ id, units: b.units, firstS });
  }
  return out;
}

/** Properties and buildings reached by window time `t` (s). */
export function reachedBy(reached: readonly ReachedBuilding[], t: number): { properties: number; buildings: number } {
  let properties = 0;
  let buildings = 0;
  for (const r of reached) {
    if (r.firstS !== null && r.firstS <= t) {
      properties += r.units;
      buildings += 1;
    }
  }
  return { properties, buildings };
}

/**
 * Milestones for the timeline: the frame times at which the reached count
 * first passes half, then most, then all of its final value (deduplicated).
 */
export function milestones(reached: readonly ReachedBuilding[]): { t: number; properties: number }[] {
  const times = [...new Set(reached.map((r) => r.firstS).filter((t): t is number => t !== null))].sort((a, b) => a - b);
  const final = reachedBy(reached, Infinity).properties;
  if (final === 0) return [];
  const out: { t: number; properties: number }[] = [];
  for (const share of [0.5, 0.85, 1]) {
    const t = times.find((x) => reachedBy(reached, x).properties >= share * final);
    if (t !== undefined && !out.some((m) => m.t === t)) out.push({ t, properties: reachedBy(reached, t).properties });
  }
  return out;
}

const dayFmt = new Intl.DateTimeFormat("en-GB", { timeZone: "UTC", weekday: "short", day: "numeric", month: "short" });
const timeFmt = new Intl.DateTimeFormat("en-GB", { timeZone: "UTC", hour: "2-digit", minute: "2-digit", hour12: false });
const yearFmt = new Intl.DateTimeFormat("en-GB", { timeZone: "UTC", weekday: "short", day: "numeric", month: "short", year: "numeric" });

/** Event-relative seconds → UTC date. */
export function eventDate(event: Event, s: number): Date {
  return new Date(Date.parse(event.start_utc) + s * 1000);
}
export const fmtTime = (d: Date) => timeFmt.format(d);
export const fmtDay = (d: Date) => dayFmt.format(d).replace(",", "");
export const fmtDayYear = (d: Date) => yearFmt.format(d).replace(",", "");
