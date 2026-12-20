import { createStore, type StoreApi } from "zustand/vanilla";

import type { SessionInfo, SiteManifest } from "../contracts";
import type { DataSource } from "../datasource";
import { initialSessionView, reduce, type SessionView } from "../lib/reducer";

export type ReplaySpeed = 1 | 2 | 4 | 8 | typeof Infinity;

/** Speeds offered by the replay source (WEB §2). */
export const SPEEDS: readonly ReplaySpeed[] = [1, 2, 4, 8, Infinity];

export function formatSpeed(speed: ReplaySpeed): string {
  return speed === Infinity ? "∞" : `${speed}×`;
}

export type SessionLoad = "loading" | "streaming" | "done" | "error";

export interface SessionState {
  readonly sessionId: string;
  readonly speed: ReplaySpeed;
  readonly info: SessionInfo | null;
  readonly manifest: SiteManifest | null;
  readonly view: SessionView;
  readonly load: SessionLoad;
  readonly error: string | null;
  readonly selectedRunId: string | null;
  /** Round pinned by the scrubber; null follows the latest round. */
  readonly pinnedRound: number | null;
  readonly cancelRequested: boolean;
  readonly cancelError: string | null;
  start(): Promise<void>;
  stop(): void;
  setSpeed(speed: ReplaySpeed): void;
  selectRun(runId: string | null): void;
  setRound(round: number | null): void;
  cancel(): Promise<void>;
}

export type SessionStore = StoreApi<SessionState>;

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

function isAbort(error: unknown, signal: AbortSignal): boolean {
  return (
    signal.aborted || (error instanceof Error && error.name === "AbortError")
  );
}

/**
 * One Zustand store per session view (WEB §1, §3): loads the session info and
 * site manifest, streams the session's events through the pure reducer, and
 * holds the replay speed, round scrubber and Detail selection.
 */
export function createSessionStore(
  source: DataSource,
  sessionId: string,
): SessionStore {
  let controller: AbortController | null = null;
  let started = false;
  let stopped = false;
  // Bumped by stop(): an in-flight start or stream from an earlier mount
  // must not write into the store.
  let generation = 0;

  return createStore<SessionState>()((set, get) => {
    const stream = async (g: number): Promise<void> => {
      controller?.abort();
      const current = new AbortController();
      controller = current;
      set({ load: "streaming", error: null });
      try {
        for await (const event of source.events(sessionId, {
          speed: get().speed,
          signal: current.signal,
        })) {
          if (current.signal.aborted || g !== generation) {
            break;
          }
          set((state) => ({
            view: reduce(state.view, event),
            info: event.type === "session.started" ? event.session : state.info,
          }));
        }
        if (!current.signal.aborted && g === generation) {
          set({ load: "done" });
        }
      } catch (error) {
        if (isAbort(error, current.signal) || g !== generation) {
          return;
        }
        set({ load: "error", error: errorMessage(error) });
      }
    };

    return {
      sessionId,
      speed: 1,
      info: null,
      manifest: null,
      view: initialSessionView(),
      load: "loading",
      error: null,
      selectedRunId: null,
      pinnedRound: null,
      cancelRequested: false,
      cancelError: null,

      start: async () => {
        if (started && !stopped) {
          return;
        }
        started = true;
        stopped = false;
        const g = ++generation;
        set({ load: "loading", error: null, view: initialSessionView() });
        try {
          const info = await source.session(sessionId);
          if (g !== generation) {
            return;
          }
          set({ info });
          const manifest = await source.manifest(info.site_id);
          if (g !== generation) {
            return;
          }
          set({ manifest });
          await stream(g);
        } catch (error) {
          if (g === generation) {
            set({ load: "error", error: errorMessage(error) });
          }
        }
      },

      stop: () => {
        stopped = true;
        generation++;
        controller?.abort();
        controller = null;
      },

      setSpeed: (speed) => {
        if (get().speed === speed) {
          return;
        }
        set({ speed });
        // Replay restarts from the first event at the new speed; live ignores
        // speed (WEB §2).
        if (
          source.mode === "replay" &&
          started &&
          !stopped &&
          get().manifest !== null
        ) {
          set({ view: initialSessionView() });
          void stream(generation);
        }
      },

      selectRun: (runId) => {
        set({ selectedRunId: runId });
      },

      setRound: (round) => {
        set({ pinnedRound: round });
      },

      cancel: async () => {
        if (
          source.cancel === undefined ||
          get().cancelRequested ||
          stopped
        ) {
          return;
        }
        set({ cancelRequested: true, cancelError: null });
        try {
          const info = await source.cancel(sessionId);
          set({ info });
        } catch (error) {
          set({
            cancelRequested: false,
            cancelError: errorMessage(error),
          });
        }
      },
    };
  });
}
