import { useEffect, useState } from "react";

import type { DataIndex, SessionInfo } from "../contracts";
import { dataSource, type DataSource } from "../datasource";
import { parseEventsJsonl } from "../datasource/replay";
import { reduceAll, type SessionView } from "../lib/reducer";
import { sameComparisonBrief } from "./chart";
import { bestFeasibleRun, searchCounts } from "./search";

/**
 * The random-search session to compare an AI session with: a completed
 * `random` session on the same brief (site, event, budget, priority areas,
 * climate uplift and flooding limits), first by session ID.
 */
export function pickRandomComparison(index: DataIndex, current: SessionInfo): SessionInfo | null {
  const same = (s: SessionInfo) =>
    sameComparisonBrief(s, current) &&
    (s.brief.climate_uplift_pct ?? 0) === (current.brief.climate_uplift_pct ?? 0) &&
    (s.brief.max_new_flooded_properties ?? 0) === (current.brief.max_new_flooded_properties ?? 0) &&
    (s.brief.max_downstream_rise_m ?? 0.05) === (current.brief.max_downstream_rise_m ?? 0.05);
  const candidates = index.sessions
    .filter((s) => s.arm.arm_id === "random" && s.status === "completed" && s.session_id !== current.session_id && same(s))
    .sort((a, b) => a.session_id.localeCompare(b.session_id));
  return candidates[0] ?? null;
}

export interface MethodResult {
  info: SessionInfo;
  simulated: number;
  feasible: number;
  /** Properties kept dry by the best feasible screen run; null without one. */
  bestProtected: number | null;
}

export function methodResult(info: SessionInfo, view: SessionView): MethodResult {
  const counts = searchCounts(view);
  const best = bestFeasibleRun(view);
  return {
    info,
    simulated: counts.simulated,
    feasible: counts.feasible,
    bestProtected: best?.metrics?.properties_protected ?? null,
  };
}

/** Loads and reduces a whole recorded session. */
export async function loadMethodResult(source: DataSource, sessionId: string): Promise<MethodResult> {
  const [info, text] = await Promise.all([source.session(sessionId), source.eventsText(sessionId)]);
  return methodResult(info, reduceAll(parseEventsJsonl(text)));
}

/** The random-search comparison for `current`, or null when the data has none. */
export function useRandomComparison(current: SessionInfo | null, source: DataSource = dataSource): MethodResult | null {
  const [result, setResult] = useState<{ for: string; value: MethodResult | null } | null>(null);
  const currentId = current?.session_id ?? null;
  useEffect(() => {
    if (current === null) return;
    let cancelled = false;
    (async () => {
      try {
        const pick = pickRandomComparison(await source.index(), current);
        const value = pick === null ? null : await loadMethodResult(source, pick.session_id);
        if (!cancelled) setResult({ for: current.session_id, value });
      } catch {
        if (!cancelled) setResult({ for: current.session_id, value: null });
      }
    })();
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [currentId, source]);
  return result !== null && result.for === currentId ? result.value : null;
}
