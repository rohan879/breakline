import { create } from "zustand";

import type { SiteData } from "./site";
import type { StageLayer } from "./types";

/** The site data the stage was built from (buildings, DEMs), once loaded. */
export const useStageSite = create<{ site: SiteData | null; setSite: (site: SiteData | null) => void }>((set) => ({
  site: null,
  setSite: (site) => set({ site }),
}));

/** Camera input a chapter can restrict: off while left clicks on the ground draw a line. */
export const useStageInput = create<{ leftPan: boolean }>(() => ({ leftPan: true }));

/** The river in its channel, no event water, every building neutral. */
export const RIVER_LAYER: StageLayer = { depth: null, buildings: new Map(), lines: [] };

export interface BuildingFacts {
  /** Highest water depth (m) at the building over the shown run, if known. */
  peakDepthM?: number | null;
  /** When water first reached it, as display text (e.g. "02:00 Wed 1 Nov"). */
  firstReached?: string | null;
}

/**
 * Optional per-building facts the active chapter knows (peak depth, first
 * reached); the building lens shows them alongside the stage's own state.
 */
export const useBuildingFacts = create<{
  facts: ((id: number) => BuildingFacts) | null;
  setFacts: (facts: ((id: number) => BuildingFacts) | null) => void;
}>((set) => ({ facts: null, setFacts: (facts) => set({ facts }) }));
