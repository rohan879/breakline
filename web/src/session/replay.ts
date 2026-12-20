import { createStore, type StoreApi } from "zustand/vanilla";

import type { SessionEvent, SessionInfo } from "../contracts";
import type { DataSource } from "../datasource";
import { parseEventsJsonl } from "../datasource/replay";
import { initialSessionView, reduce, reduceAll, type SessionView } from "../lib/reducer";
import { clockAt } from "../race/model";

export type ReplayLoad = "loading" | "playing" | "done" | "error";

export interface ReplayState {
  readonly info: SessionInfo | null;
  readonly view: SessionView;
  /** The whole recording reduced, for results that must not depend on playback. */
  readonly final: SessionView | null;
  readonly events: readonly SessionEvent[];
  /** Replay clock in session seconds since `session.started`. */
  readonly clockT: number;
  readonly endT: number;
  readonly load: ReplayLoad;
  readonly error: string | null;
  start(): Promise<void>;
  stop(): void;
  restart(): void;
  skipToEnd(): void;
}

export type ReplayStore = StoreApi<ReplayState>;

function startedAt(events: readonly SessionEvent[]): number {
  return events.find((e) => e.type === "session.started")?.t ?? events[0]?.t ?? 0;
}

/**
 * Replays one recorded session against a real-time clock (1× the recorded
 * pace), reducing events into the view as their time comes. A session that is
 * still running streams live instead (the API paces it).
 */
export function createReplayStore(source: DataSource, sessionId: string): ReplayStore {
  let generation = 0;
  let rafId: number | null = null;
  let controller: AbortController | null = null;

  const cancelLoop = () => {
    if (rafId !== null) cancelAnimationFrame(rafId);
    rafId = null;
  };

  return createStore<ReplayState>()((set, get) => {
    const play = (g: number, speed: number) => {
      cancelLoop();
      const events = get().events;
      const t0 = startedAt(events);
      const endT = get().endT;
      let index = 0;
      let view = initialSessionView();
      const wall0 = performance.now();
      const tick = () => {
        rafId = null;
        if (g !== generation) return;
        const clockT = clockAt(performance.now() - wall0, speed, endT);
        while (index < events.length && events[index]!.t - t0 <= clockT) {
          view = reduce(view, events[index]!);
          index++;
        }
        const done = clockT >= endT;
        set({ view, clockT, load: done ? "done" : "playing" });
        if (!done) rafId = requestAnimationFrame(tick);
      };
      rafId = requestAnimationFrame(tick);
    };

    const streamLive = async (g: number) => {
      controller = new AbortController();
      const signal = controller.signal;
      const t0 = performance.now();
      try {
        for await (const event of source.events(sessionId, { speed: 1, signal })) {
          if (g !== generation) return;
          set((s) => ({
            view: reduce(s.view, event),
            events: [...s.events, event],
            clockT: (performance.now() - t0) / 1000,
            endT: (performance.now() - t0) / 1000,
          }));
        }
        if (g === generation) set((s) => ({ load: "done", final: s.view }));
      } catch (error) {
        if (g === generation && !signal.aborted) {
          set({ load: "error", error: error instanceof Error ? error.message : String(error) });
        }
      }
    };

    return {
      info: null,
      view: initialSessionView(),
      final: null,
      events: [],
      clockT: 0,
      endT: 0,
      load: "loading",
      error: null,

      start: async () => {
        const g = ++generation;
        set({ load: "loading", error: null, view: initialSessionView(), clockT: 0 });
        try {
          const info = await source.session(sessionId);
          if (g !== generation) return;
          set({ info });
          if (info.status === "running" && source.mode === "live") {
            set({ load: "playing" });
            await streamLive(g);
            return;
          }
          const events = parseEventsJsonl(await source.eventsText(sessionId));
          if (g !== generation) return;
          const t0 = startedAt(events);
          const endT = Math.max(0, (events[events.length - 1]?.t ?? t0) - t0);
          set({ events, endT, final: reduceAll(events) });
          const reduced =
            typeof window !== "undefined" &&
            window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
          play(g, reduced ? Infinity : 1);
        } catch (error) {
          if (g === generation) {
            set({ load: "error", error: error instanceof Error ? error.message : String(error) });
          }
        }
      },

      stop: () => {
        generation++;
        cancelLoop();
        controller?.abort();
      },

      restart: () => {
        if (get().final === null || get().events.length === 0) return;
        play(generation, 1);
      },

      skipToEnd: () => {
        if (get().final === null || get().events.length === 0) return;
        play(generation, Infinity);
      },
    };
  });
}
