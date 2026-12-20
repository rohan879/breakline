import { createStore, type StoreApi } from "zustand/vanilla";

import type { SessionInfo } from "../contracts";
import type { DataSource } from "../datasource";
import { parseEventsJsonl } from "../datasource/replay";
import { initialSessionView, reduce, reduceAll, type SessionView } from "../lib/reducer";
import type { ReplaySpeed } from "../session/store";
import {
  clockAt,
  dueEntries,
  mergeTimeline,
  raceSummary,
  type RaceEntry,
  type RaceSummary,
} from "./model";

export type RaceLoad = "loading" | "streaming" | "done" | "error";

export interface RaceState {
  readonly aId: string;
  readonly bId: string;
  readonly speed: ReplaySpeed;
  readonly load: RaceLoad;
  readonly error: string | null;
  readonly infoA: SessionInfo | null;
  readonly infoB: SessionInfo | null;
  readonly viewA: SessionView;
  readonly viewB: SessionView;
  /** Shared clock in session seconds (WEB §4.5). */
  readonly clockT: number;
  /** Last event time of each session; a column's clock stops there. */
  readonly endA: number;
  readonly endB: number;
  /** Target and time to target from the full event logs. */
  readonly summary: RaceSummary | null;
  /** Each whole recording reduced, for end-of-race counts. */
  readonly finalA: SessionView | null;
  readonly finalB: SessionView | null;
  start(): Promise<void>;
  stop(): void;
  setSpeed(speed: ReplaySpeed): void;
  /** Replays both sessions from t = 0 at the current speed. */
  restart(): void;
}

export type RaceStore = StoreApi<RaceState>;

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

/**
 * One store for the race view (WEB §4.5): loads both sessions' event logs and
 * replays them against one shared requestAnimationFrame clock, reducing each
 * session's events into its own SessionView when their time comes.
 */
export function createRaceStore(
  source: DataSource,
  aId: string,
  bId: string,
): RaceStore {
  let generation = 0;
  let started = false;
  let stopped = false;
  let rafId: number | null = null;
  let timeline: RaceEntry[] = [];
  let loaded = false;

  const cancelLoop = () => {
    if (rafId !== null) {
      cancelAnimationFrame(rafId);
      rafId = null;
    }
  };

  return createStore<RaceState>()((set, get) => {
    const run = (g: number, speed: ReplaySpeed) => {
      cancelLoop();
      const maxT =
        timeline.length === 0 ? 0 : timeline[timeline.length - 1]!.event.t;
      let index = 0;
      let viewA = initialSessionView();
      let viewB = initialSessionView();
      const startWall = performance.now();
      const tick = () => {
        rafId = null;
        if (g !== generation) {
          return;
        }
        const clockT = clockAt(performance.now() - startWall, speed, maxT);
        const due = dueEntries(timeline, index, clockT);
        index = due.next;
        for (const entry of due.entries) {
          if (entry.side === "a") {
            viewA = reduce(viewA, entry.event);
          } else {
            viewB = reduce(viewB, entry.event);
          }
        }
        const done = clockT >= maxT;
        set({ viewA, viewB, clockT, load: done ? "done" : "streaming" });
        if (!done) {
          rafId = requestAnimationFrame(tick);
        }
      };
      rafId = requestAnimationFrame(tick);
    };

    return {
      aId,
      bId,
      speed: 1,
      load: "loading",
      error: null,
      infoA: null,
      infoB: null,
      viewA: initialSessionView(),
      viewB: initialSessionView(),
      clockT: 0,
      endA: 0,
      endB: 0,
      summary: null,
      finalA: null,
      finalB: null,

      start: async () => {
        if (started && !stopped) {
          return;
        }
        started = true;
        stopped = false;
        const g = ++generation;
        loaded = false;
        set({
          load: "loading",
          error: null,
          viewA: initialSessionView(),
          viewB: initialSessionView(),
          clockT: 0,
        });
        try {
          const [infoA, infoB] = await Promise.all([
            source.session(aId),
            source.session(bId),
          ]);
          const [textA, textB] = await Promise.all([
            source.eventsText(aId),
            source.eventsText(bId),
          ]);
          if (g !== generation) {
            return;
          }
          const eventsA = parseEventsJsonl(textA);
          const eventsB = parseEventsJsonl(textB);
          timeline = mergeTimeline(eventsA, eventsB);
          loaded = true;
          set({
            infoA,
            infoB,
            endA: eventsA[eventsA.length - 1]?.t ?? 0,
            endB: eventsB[eventsB.length - 1]?.t ?? 0,
            summary: raceSummary(eventsA, eventsB),
            finalA: reduceAll(eventsA),
            finalB: reduceAll(eventsB),
          });
          run(g, get().speed);
        } catch (error) {
          if (g === generation) {
            set({ load: "error", error: errorMessage(error) });
          }
        }
      },

      stop: () => {
        stopped = true;
        generation++;
        cancelLoop();
      },

      restart: () => {
        if (started && !stopped && loaded) {
          set({ viewA: initialSessionView(), viewB: initialSessionView(), clockT: 0 });
          run(generation, get().speed);
        }
      },

      setSpeed: (speed) => {
        if (get().speed === speed) {
          return;
        }
        set({ speed });
        // Like the session replay, a speed change restarts from t = 0.
        if (started && !stopped && loaded) {
          set({
            viewA: initialSessionView(),
            viewB: initialSessionView(),
            clockT: 0,
          });
          run(generation, speed);
        }
      },
    };
  });
}
