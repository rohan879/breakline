import { createStore, type StoreApi } from "zustand/vanilla";

import type { SessionInfo, SiteManifest } from "../contracts";
import type { DataSource } from "../datasource";
import { ApiError } from "../datasource/shared";
import {
  applyParsedBrief,
  buildSessionRequest,
  defaultForm,
  validateBrief,
  type BriefErrors,
  type BriefForm,
} from "./form";

export type BriefLoad = "loading" | "ready" | "error";

export interface BriefState {
  readonly load: BriefLoad;
  readonly error: string | null;
  readonly manifest: SiteManifest | null;
  readonly nexus: boolean;
  readonly form: BriefForm | null;
  readonly errors: BriefErrors;
  readonly parsing: boolean;
  readonly parseError: string | null;
  /** Model Nexus reported for the last parsed brief; null until one succeeds. */
  readonly parsedModel: string | null;
  readonly starting: boolean;
  readonly startError: string | null;
  begin(): Promise<void>;
  stop(): void;
  update(patch: Partial<BriefForm>): void;
  toggleArea(areaId: string): void;
  parse(text: string): Promise<void>;
  run(): Promise<SessionInfo | null>;
}

export type BriefStore = StoreApi<BriefState>;

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

/** The API's `detail` is what the user should see (WEB §4.4: 422 shows `detail`). */
function apiErrorText(error: unknown): string {
  return error instanceof ApiError ? error.detail : errorMessage(error);
}

/**
 * Brief panel state for `#/new/:siteId`: loads the site manifest and the
 * health check, validates the form, parses free text through Nexus when
 * available and starts a live session.
 */
export function createBriefStore(
  source: DataSource,
  siteId: string,
): BriefStore {
  let generation = 0;
  let stopped = false;

  return createStore<BriefState>()((set, get) => ({
    load: "loading",
    error: null,
    manifest: null,
    nexus: false,
    form: null,
    errors: {},
    parsing: false,
    parseError: null,
    parsedModel: null,
    starting: false,
    startError: null,

    begin: async () => {
      const g = ++generation;
      stopped = false;
      set({ load: "loading", error: null });
      try {
        const manifest = await source.manifest(siteId);
        if (g !== generation || stopped) {
          return;
        }
        set({ manifest, form: defaultForm(manifest) });
        let nexus = false;
        if (source.health !== undefined) {
          try {
            nexus = (await source.health()).nexus;
          } catch {
            // A failed health check hides the free-text box only.
            nexus = false;
          }
        }
        if (g !== generation || stopped) {
          return;
        }
        set({ nexus, load: "ready" });
      } catch (error) {
        if (g === generation && !stopped) {
          set({ load: "error", error: errorMessage(error) });
        }
      }
    },

    stop: () => {
      stopped = true;
      generation++;
    },

    update: (patch) => {
      const form = get().form;
      if (form === null) {
        return;
      }
      set({ form: { ...form, ...patch }, errors: {}, startError: null });
    },

    toggleArea: (areaId) => {
      const form = get().form;
      if (form === null) {
        return;
      }
      const selected = form.priorityAreas.includes(areaId);
      const priorityAreas = selected
        ? form.priorityAreas.filter((id) => id !== areaId)
        : [...form.priorityAreas, areaId];
      set({
        form: { ...form, priorityAreas },
        errors: {},
        startError: null,
      });
    },

    parse: async (text) => {
      const form = get().form;
      if (form === null || source.parseBrief === undefined) {
        return;
      }
      const g = generation;
      set({ parsing: true, parseError: null });
      try {
        const result = await source.parseBrief(siteId, text);
        if (g !== generation || stopped) {
          return;
        }
        const current = get().form ?? form;
        set({
          form: applyParsedBrief(current, result.brief),
          parsedModel: result.served_model,
          errors: {},
          startError: null,
        });
      } catch (error) {
        if (g === generation && !stopped) {
          set({ parseError: apiErrorText(error), parsedModel: null });
        }
      } finally {
        if (g === generation && !stopped) {
          set({ parsing: false });
        }
      }
    },

    run: async () => {
      const form = get().form;
      if (
        form === null ||
        source.startSession === undefined ||
        get().starting
      ) {
        return null;
      }
      const errors = validateBrief(form);
      if (Object.keys(errors).length > 0) {
        set({ errors, startError: null });
        return null;
      }
      set({ starting: true, startError: null, errors: {} });
      try {
        const info = await source.startSession(
          buildSessionRequest(siteId, form),
        );
        set({ starting: false });
        return info;
      } catch (error) {
        set({ starting: false, startError: apiErrorText(error) });
        return null;
      }
    },
  }));
}
