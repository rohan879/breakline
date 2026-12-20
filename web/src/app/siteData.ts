import { useEffect, useState } from "react";
import { create } from "zustand";

import type { DataIndex, Event, SessionInfo, SiteManifest, SiteSummary } from "../contracts";
import { dataSource } from "../datasource";
import { reduceAll, countsAsSimulation, type SessionView } from "../lib/reducer";
import type { SessionEvent } from "../contracts";
import { resolveStory } from "./landing";

/** The site the stage shows. Null until the index names a default. */
export const useSiteStore = create<{ siteId: string | null; setSiteId: (id: string) => void }>((set) => ({
  siteId: null,
  setSiteId: (siteId) => set({ siteId }),
}));

const cache = new Map<string, Promise<unknown>>();
function once<T>(key: string, load: () => Promise<T>): Promise<T> {
  let p = cache.get(key) as Promise<T> | undefined;
  if (p === undefined) {
    p = load();
    p.catch(() => cache.delete(key));
    cache.set(key, p);
  }
  return p;
}

export const loadIndex = () => once("index", () => dataSource.index());
export const loadManifest = (siteId: string) => once(`m:${siteId}`, () => dataSource.manifest(siteId));
export const loadEvent = (siteId: string, eventId: string) =>
  once(`e:${siteId}:${eventId}`, () => dataSource.event(siteId, eventId));

/** A recorded session folded through the session reducer (all events at once). */
export const loadSessionView = (sessionId: string) =>
  once(`s:${sessionId}`, async () => {
    const events: SessionEvent[] = [];
    for await (const ev of dataSource.events(sessionId, { speed: Infinity, signal: new AbortController().signal })) {
      events.push(ev);
    }
    return reduceAll(events);
  });

/** Feasible and simulated scheme screens (WEB §3 counting rule). */
export function screenCounts(view: SessionView): { feasible: number; simulated: number } {
  const runs = Object.values(view.runs).filter((r) => countsAsSimulation(r, view.baselineRunId));
  return { feasible: runs.filter((r) => r.metrics?.feasible).length, simulated: runs.length };
}

/** Sites with at least one completed recording; the synthetic test site has none. */
export function playableSites(index: DataIndex): SiteSummary[] {
  const withRecordings = new Set(index.sessions.filter((s) => s.status === "completed").map((s) => s.site_id));
  return index.sites.filter((s) => withRecordings.has(s.site_id));
}

/** The story recording for a site: the landing rule (WEB §4) restricted to that site. */
export function storyFor(index: DataIndex, siteId: string): SessionInfo | undefined {
  const story = resolveStory(index);
  if (story.replay?.site_id === siteId) return story.replay;
  const sub = { ...index, sessions: index.sessions.filter((s) => s.site_id === siteId) };
  return resolveStory(sub).replay;
}

export type Async<T> = { kind: "loading" } | { kind: "error"; message: string } | { kind: "ready"; value: T };

export function useAsync<T>(key: string | null, load: () => Promise<T>): Async<T> {
  const [state, setState] = useState<{ key: string | null; value: Async<T> }>({ key: null, value: { kind: "loading" } });
  useEffect(() => {
    if (key === null) return;
    let cancelled = false;
    load().then(
      (value) => !cancelled && setState({ key, value: { kind: "ready", value } }),
      (error: unknown) =>
        !cancelled && setState({ key, value: { kind: "error", message: error instanceof Error ? error.message : String(error) } }),
    );
    return () => {
      cancelled = true;
    };
    // `load` is keyed by `key`.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  return state.key === key ? state.value : { kind: "loading" };
}

export interface SiteInfo {
  summary: SiteSummary;
  manifest: SiteManifest;
  event: Event;
}

export function useSiteInfo(siteId: string | null): Async<SiteInfo> {
  return useAsync(siteId, async () => {
    const index = await loadIndex();
    const summary = index.sites.find((s) => s.site_id === siteId);
    if (!summary) throw new Error(`site ${siteId} is not in the index`);
    const manifest = await loadManifest(summary.site_id);
    const event = await loadEvent(summary.site_id, manifest.default_event);
    return { summary, manifest, event };
  });
}

/** River short name for copy: "River Severn" → "the Severn". */
export function riverShort(river: string): string {
  return river.startsWith("River ") ? `the ${river.slice(6)}` : river;
}
