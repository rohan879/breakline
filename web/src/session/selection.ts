import type { SessionView } from "../lib/reducer";
import { bestRunOfRound } from "../wall/layout";

/** Highest round number seen so far (at least 1). */
export function latestRound(view: SessionView): number {
  let latest = 1;
  for (const round of view.rounds) {
    latest = Math.max(latest, round.round);
  }
  return latest;
}

/** Total rounds the arm will run: its configured count or what was started. */
export function roundsTotal(view: SessionView): number {
  const configured = view.info?.arm.rounds ?? 0;
  return Math.max(configured > 0 ? configured : latestRound(view), latestRound(view));
}

/** The round shown: the pinned round clamped to the session, else the latest. */
export function displayedRound(
  view: SessionView,
  pinnedRound: number | null,
): number {
  const latest = latestRound(view);
  if (pinnedRound === null) {
    return latest;
  }
  return Math.min(Math.max(1, latest), Math.max(1, pinnedRound));
}

/**
 * Round pin after ▶: reaching the newest round unpins (null), so the wall
 * keeps following new rounds as they start.
 */
export function nextPinnedRound(round: number, latest: number): number | null {
  const next = round + 1;
  return next >= latest ? null : next;
}

/**
 * Run shown in Detail: the selected run while it is in the view, else the
 * round's best feasible run, else the round's first finished run.
 */
export function selectedRunId(
  view: SessionView,
  round: number,
  selected: string | null,
): string | null {
  if (selected !== null && view.runs[selected] !== undefined) {
    return selected;
  }
  const best = bestRunOfRound(view, round);
  if (best !== undefined) {
    return best;
  }
  const roundInfo = view.rounds.find((entry) => entry.round === round);
  for (const runId of roundInfo?.runIds ?? []) {
    if (view.runs[runId] !== undefined) {
      return runId;
    }
  }
  return null;
}
