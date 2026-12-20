import type {
  Escalated,
  LlmCall,
  RunRecord,
  Scheme,
  SessionEvent,
  SessionInfo,
  SessionTotals,
} from "../contracts";

const BASELINE_ID = "b-nothing";

export interface SessionRound {
  round: number;
  startedT: number;
  endedT?: number;
  llmS?: number;
  simS?: number;
  calls: Record<string, LlmCall | null>;
  /** Parsed schemes per strategist, in proposal order (one run each). */
  proposed: Record<string, Scheme[]>;
  runIds: string[];
}

export interface BestPoint {
  t: number;
  sims: number;
  score: number;
  runId: string;
}

export interface SessionView {
  info?: SessionInfo;
  status:
    | "idle"
    | "running"
    | "verifying"
    | "completed"
    | "cancelled"
    | "failed";
  rounds: SessionRound[];
  runs: Record<string, RunRecord & { t: number; round: number | null }>;
  baselineRunId?: string;
  best: BestPoint[];
  escalations: Escalated[];
  verified: string[];
  shortlist: string[];
  totals?: SessionTotals;
  memo?: string | null;
  error?: string;
}

export function initialSessionView(): SessionView {
  return {
    status: "idle",
    rounds: [],
    runs: {},
    best: [],
    escalations: [],
    verified: [],
    shortlist: [],
  };
}

function isBaselineRun(record: RunRecord, baselineRunId?: string): boolean {
  return (
    record.run_id === BASELINE_ID ||
    record.scheme.scheme_id === BASELINE_ID ||
    (baselineRunId !== undefined && record.run_id === baselineRunId)
  );
}

// Same rule as EVALUATION §4: screen-window run.completed with simulated=true,
// excluding b-nothing, v-* and duplicates (duplicates have simulated=false).
export function countsAsSimulation(
  record: RunRecord,
  baselineRunId?: string,
): boolean {
  return (
    record.simulated &&
    record.window === "screen" &&
    !isBaselineRun(record, baselineRunId) &&
    !record.run_id.startsWith("v-")
  );
}

function countSimulations(view: SessionView): number {
  return Object.values(view.runs).filter((run) =>
    countsAsSimulation(run, view.baselineRunId),
  ).length;
}

function updateRound(
  rounds: SessionRound[],
  roundNumber: number,
  update: (round: SessionRound) => SessionRound,
): SessionRound[] {
  return rounds.map((round) =>
    round.round === roundNumber ? update(round) : round,
  );
}

export function reduce(state: SessionView, ev: SessionEvent): SessionView {
  switch (ev.type) {
    case "session.started":
      return { ...state, info: ev.session, status: "running" };

    case "round.started":
      return {
        ...state,
        rounds: [
          ...state.rounds,
          {
            round: ev.round,
            startedT: ev.t,
            calls: {},
            proposed: {},
            runIds: [],
          },
        ],
      };

    case "proposals.received": {
      const exists = state.rounds.some((round) => round.round === ev.round);
      const baseRounds = exists
        ? state.rounds
        : [
            ...state.rounds,
            {
              round: ev.round,
              startedT: ev.t,
              calls: {} as Record<string, LlmCall | null>,
              proposed: {} as Record<string, Scheme[]>,
              runIds: [] as string[],
            },
          ];
      return {
        ...state,
        rounds: updateRound(baseRounds, ev.round, (round) => ({
          ...round,
          calls: { ...round.calls, [ev.strategist]: ev.call },
          proposed: {
            ...round.proposed,
            [ev.strategist]: ev.schemes,
          },
        })),
      };
    }

    case "run.completed": {
      const record = ev.record;
      const runs = {
        ...state.runs,
        [record.run_id]: { ...record, t: ev.t, round: ev.round },
      };
      const baselineRunId =
        record.run_id === BASELINE_ID ? record.run_id : state.baselineRunId;
      const rounds =
        ev.round === null
          ? state.rounds
          : updateRound(state.rounds, ev.round, (round) =>
              round.runIds.includes(record.run_id)
                ? round
                : { ...round, runIds: [...round.runIds, record.run_id] },
            );
      const verified =
        record.run_id.startsWith("v-") &&
        !state.verified.includes(record.run_id)
          ? [...state.verified, record.run_id]
          : state.verified;

      const next: SessionView = {
        ...state,
        runs,
        baselineRunId,
        rounds,
        verified,
      };

      const metrics = record.metrics;
      if (
        metrics !== null &&
        metrics.feasible &&
        countsAsSimulation(record, baselineRunId)
      ) {
        const currentBest = next.best[next.best.length - 1];
        if (currentBest === undefined || metrics.score > currentBest.score) {
          next.best = [
            ...next.best,
            {
              t: ev.t,
              sims: countSimulations(next),
              score: metrics.score,
              runId: record.run_id,
            },
          ];
        }
      }
      return next;
    }

    case "round.completed":
      return {
        ...state,
        rounds: updateRound(state.rounds, ev.round, (round) => ({
          ...round,
          endedT: ev.t,
          llmS: ev.round_llm_s,
          simS: ev.round_sim_s,
        })),
      };

    case "escalated":
      return { ...state, escalations: [...state.escalations, ev] };

    case "verification.started":
      return { ...state, status: "verifying" };

    case "session.completed":
      return {
        ...state,
        status: ev.cancelled ? "cancelled" : "completed",
        shortlist: ev.shortlist,
        totals: ev.totals,
        memo: ev.memo ?? null,
      };

    case "session.failed":
      return { ...state, status: "failed", error: ev.error };

    default:
      return state;
  }
}

export function reduceAll(events: Iterable<SessionEvent>): SessionView {
  let view = initialSessionView();
  for (const event of events) {
    view = reduce(view, event);
  }
  return view;
}
