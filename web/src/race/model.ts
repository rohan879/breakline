import type { DataIndex, SessionEvent, SessionInfo } from "../contracts";
import {
  countsAsSimulation,
  reduceAll,
  type SessionView,
} from "../lib/reducer";
import { bestRunOfRound, type WallRun, type WallSlot } from "../wall/layout";
import { tileState } from "../wall/tileInfo";
import { sameComparisonBrief } from "../session/chart";

/** Recorded race pair (WEB §4.5): left session `a`, right session `b`. */
export interface RacePair {
  a: string;
  b: string;
}

/** Pair marker in a session title: `race:<pair>`. */
const RACE_TITLE = /(?:^|\s)race:(\S+)/;

/** Export markers route the story but aren't part of the public title. */
export function displayTitle(session: SessionInfo): string {
  return (session.title ?? "").replace(RACE_TITLE, "").trim();
}

function pairIdOf(session: SessionInfo): string | null {
  const match = RACE_TITLE.exec(session.title ?? "");
  return match === null ? null : match[1]!;
}

/**
 * The recorded race pair in `index.json` (WEB §4.5): sessions whose title
 * contains `race:<pair>`. A pair is exactly two sessions with one `ultrafast`
 * arm, which becomes left `a`. Story links use the first matching export
 * token in lexical order, independent of recording and index order.
 */
export function racePair(
  index: DataIndex,
  order: "newest" | "story" = "newest",
): RacePair | null {
  const groups = new Map<string, SessionInfo[]>();
  for (const session of index.sessions) {
    const id = pairIdOf(session);
    if (id === null) {
      continue;
    }
    const group = groups.get(id);
    if (group === undefined) {
      groups.set(id, [session]);
    } else {
      group.push(session);
    }
  }
  let best: { pair: RacePair; created: string } | null = null;
  for (const token of [...groups.keys()].sort()) {
    const group = groups.get(token)!;
    if (group.length !== 2) {
      continue;
    }
    const ultrafast = group.filter((session) => session.arm.arm_id === "ultrafast");
    if (ultrafast.length !== 1) {
      continue;
    }
    const a = ultrafast[0]!;
    const b = group.find((session) => session !== a)!;
    if (order === "story") {
      if (
        a.status !== "completed" || b.status !== "completed" ||
        b.arm.arm_id !== "standard" ||
        a.session_id === b.session_id || !sameComparisonBrief(a, b) ||
        (a.brief.climate_uplift_pct ?? 0) !== (b.brief.climate_uplift_pct ?? 0) ||
        (a.brief.max_new_flooded_properties ?? 0) !== (b.brief.max_new_flooded_properties ?? 0) ||
        (a.brief.max_downstream_rise_m ?? 0.05) !== (b.brief.max_downstream_rise_m ?? 0.05)
      ) {
        continue;
      }
      return { a: a.session_id, b: b.session_id };
    }
    const created =
      a.created_utc >= b.created_utc ? a.created_utc : b.created_utc;
    if (best === null || created > best.created) {
      best = { pair: { a: a.session_id, b: b.session_id }, created };
    }
  }
  return best === null ? null : best.pair;
}

export function racePath(pair: RacePair): string {
  return `/race?a=${encodeURIComponent(pair.a)}&b=${encodeURIComponent(pair.b)}`;
}

/** Best feasible screen score at session end (EVALUATION §4 best@128). */
export function finalBest(view: SessionView): number | null {
  const last = view.best[view.best.length - 1];
  return last === undefined ? null : last.score;
}

/**
 * WEB §4.5 default target: the lower of the two sessions' final best feasible
 * scores (`best@128`, EVALUATION §4). When only one session has a feasible
 * score, that score is the target; null when neither has one.
 */
export function targetScore(bests: readonly (number | null)[]): number | null {
  let target: number | null = null;
  for (const score of bests) {
    if (score !== null && (target === null || score < target)) {
      target = score;
    }
  }
  return target;
}

export interface SessionClock {
  /** Seconds from `session.started` to the first scheme run with feasible score ≥ T; null = not reached. */
  reachedT: number | null;
  /** Session length in seconds: last event minus `session.started` (censoring time). */
  endT: number;
}

/**
 * WEB §4.5 time to target: seconds from `session.started` to the first
 * `run.completed` whose feasible score ≥ target. Counts the same scheme
 * screen runs as the simulation count (EVALUATION §4: `simulated = true`,
 * excluding `b-nothing`, `v-*` and duplicates), so the do-nothing baseline
 * never reaches the target. Censored at the session's last event.
 */
export function timeToTarget(
  events: readonly SessionEvent[],
  target: number | null,
): SessionClock {
  let startedT = events[0]?.t ?? 0;
  for (const event of events) {
    if (event.type === "session.started") {
      startedT = event.t;
      break;
    }
  }
  const lastT = events[events.length - 1]?.t ?? startedT;
  const endT = Math.max(0, lastT - startedT);
  if (target === null) {
    return { reachedT: null, endT };
  }
  for (const event of events) {
    if (event.type !== "run.completed") {
      continue;
    }
    const record = event.record;
    if (!countsAsSimulation(record)) {
      continue;
    }
    const metrics = record.metrics;
    if (metrics !== null && metrics.feasible && metrics.score >= target) {
      return { reachedT: Math.max(0, event.t - startedT), endT };
    }
  }
  return { reachedT: null, endT };
}

export interface RaceSummary {
  target: number | null;
  a: SessionClock;
  b: SessionClock;
}

/** Target and time to target for both sessions, from their full event logs. */
export function raceSummary(
  aEvents: readonly SessionEvent[],
  bEvents: readonly SessionEvent[],
): RaceSummary {
  const bestA = finalBest(reduceAll(aEvents));
  const bestB = finalBest(reduceAll(bEvents));
  const target = targetScore([bestA, bestB]);
  return {
    target,
    a: timeToTarget(aEvents, target),
    b: timeToTarget(bEvents, target),
  };
}

function seconds(value: number): string {
  return `${value.toFixed(1).replace(/\.0$/, "")} s`;
}

/**
 * WEB §4.5 time-to-target text, e.g. "reached at 41 s vs 132 s → 3.2× faster".
 * A side without a feasible run, or that did not reach the target, shows
 * "not reached"; with no feasible score in either session there is no target.
 */
export function speedupText(
  a: SessionClock,
  b: SessionClock,
  target: number | null,
): string {
  if (target === null) {
    return "no feasible run in either session";
  }
  const aReached = a.reachedT !== null;
  const bReached = b.reachedT !== null;
  if (aReached && bReached) {
    const aTxt = seconds(a.reachedT!);
    const bTxt = seconds(b.reachedT!);
    if (a.reachedT === 0 || b.reachedT === 0 || a.reachedT === b.reachedT) {
      return `reached at ${aTxt} vs ${bTxt}`;
    }
    if (a.reachedT! <= b.reachedT!) {
      return `reached at ${aTxt} vs ${bTxt} → ${(b.reachedT! / a.reachedT!).toFixed(1)}× faster`;
    }
    return `reached at ${aTxt} vs ${bTxt} → ${(a.reachedT! / b.reachedT!).toFixed(1)}× slower`;
  }
  if (aReached) {
    return `reached at ${seconds(a.reachedT!)} vs not reached`;
  }
  if (bReached) {
    return `not reached vs reached at ${seconds(b.reachedT!)}`;
  }
  return "not reached vs not reached";
}

/** The default target is reachable by every arm with a feasible screen. */
export function finalResultLabel(
  summary: RaceSummary | null,
  nameA: string,
  nameB: string,
): string | null {
  if (summary === null) return null;
  const { a, b, target } = summary;
  if (target !== null && (a.reachedT === null || b.reachedT === null)) {
    const result = (time: number | null) =>
      time === null ? "not reached (no feasible run)" : `reached at ${seconds(time)}`;
    return `${nameA} ${result(a.reachedT)} · ${nameB} ${result(b.reachedT)}`;
  }
  return `${nameA} vs ${nameB} · ${speedupText(a, b, target)}`;
}

export type RaceSide = "a" | "b";

export interface RaceEntry {
  side: RaceSide;
  event: SessionEvent;
}

/**
 * Both sessions' events on one clock (WEB §4.5): by event time `t`, ties
 * with `a` before `b`, then by `seq`.
 */
export function mergeTimeline(
  a: readonly SessionEvent[],
  b: readonly SessionEvent[],
): RaceEntry[] {
  const entries: RaceEntry[] = [
    ...a.map((event): RaceEntry => ({ side: "a", event })),
    ...b.map((event): RaceEntry => ({ side: "b", event })),
  ];
  entries.sort(
    (x, y) =>
      x.event.t - y.event.t ||
      (x.side === y.side ? 0 : x.side === "a" ? -1 : 1) ||
      x.event.seq - y.event.seq,
  );
  return entries;
}

/** Events due at shared clock time `clockT` (session seconds), from index `from`. */
export function dueEntries(
  timeline: readonly RaceEntry[],
  from: number,
  clockT: number,
): { next: number; entries: RaceEntry[] } {
  let next = from;
  while (next < timeline.length && timeline[next]!.event.t <= clockT) {
    next++;
  }
  return { next, entries: timeline.slice(from, next) };
}

/** Shared clock reading in session seconds: elapsed wall time times speed, capped at `endT`. */
export function clockAt(elapsedMs: number, speed: number, endT: number): number {
  if (speed === Infinity) {
    return endT;
  }
  return Math.min((elapsedMs / 1000) * speed, endT);
}

/** A column's clock stops at its own last event when the shared clock runs on. */
export function columnClock(clockT: number, endT: number): number {
  return Math.min(clockT, endT);
}

/**
 * The current round's best four runs for the miniature wall (WEB §4.5):
 * feasible runs first, then score, then the earlier finish.
 */
export function bestFourOfRound(view: SessionView, round: number): WallRun[] {
  const roundInfo = view.rounds.find((entry) => entry.round === round);
  if (roundInfo === undefined) {
    return [];
  }
  const runs: WallRun[] = [];
  for (const runId of roundInfo.runIds) {
    const run = view.runs[runId];
    if (run !== undefined && run.simulated && run.metrics !== null) {
      runs.push(run);
    }
  }
  runs.sort((x, y) => {
    const fx = x.metrics!.feasible ? 1 : 0;
    const fy = y.metrics!.feasible ? 1 : 0;
    if (fx !== fy) {
      return fy - fx;
    }
    if (x.metrics!.score !== y.metrics!.score) {
      return y.metrics!.score - x.metrics!.score;
    }
    return x.t - y.t;
  });
  return runs.slice(0, 4);
}

/** 2 x 2 miniature wall slots of the current round's best four runs. */
export function miniSlots(view: SessionView, round: number): WallSlot[] {
  const runs = bestFourOfRound(view, round);
  const roundInfo = view.rounds.find((entry) => entry.round === round);
  const bestRunId = bestRunOfRound(view, round);
  const slots: WallSlot[] = [];
  for (let index = 0; index < 4; index++) {
    const row = Math.floor(index / 2);
    const col = index % 2;
    const run = runs[index];
    if (run === undefined) {
      slots.push({
        index,
        row,
        col,
        escalated: false,
        isBestOfRound: false,
        state: "pending",
        pending: false,
      });
      continue;
    }
    const strategist = run.scheme.origin.strategist ?? undefined;
    const escalated =
      strategist !== undefined &&
      view.escalations.some(
        (event) => event.round + 1 === round && event.strategist === strategist,
      );
    slots.push({
      index,
      row,
      col,
      runId: run.run_id,
      run,
      strategist,
      call: strategist !== undefined ? (roundInfo?.calls[strategist] ?? null) : null,
      escalated,
      isBestOfRound: run.run_id === bestRunId,
      state: tileState(run),
      pending: false,
    });
  }
  return slots;
}
