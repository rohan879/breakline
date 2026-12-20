import type { LlmCall } from "../contracts";
import { modelLabel } from "../lib/format";
import type { SessionView } from "../lib/reducer";

export interface CallTiming {
  strategist: string;
  model: string;
  ttftS: number | null;
  tokPerS: number | null;
}

export interface RoundTiming {
  round: number;
  llmS: number;
  simS: number;
  calls: CallTiming[];
}

/** Per-call throughput for display (WEB §3): tokens_out / (latency_s − ttft_s). */
export function callThroughput(call: LlmCall): number | null {
  const ttft = call.ttft_s;
  if (ttft === null || ttft === undefined) {
    return null;
  }
  const seconds = call.latency_s - ttft;
  if (!(seconds > 0)) {
    return null;
  }
  return call.tokens_out / seconds;
}

/** LLM and simulation seconds per completed round, with its calls (WEB §4.3). */
export function roundTimings(view: SessionView): RoundTiming[] {
  return view.rounds
    .filter((round) => round.endedT !== undefined)
    .map((round) => ({
      round: round.round,
      llmS: round.llmS ?? 0,
      simS: round.simS ?? 0,
      calls: Object.entries(round.calls)
        .filter((entry): entry is [string, LlmCall] => entry[1] !== null)
        .map(([strategist, call]) => ({
          strategist,
          model: modelLabel(call.model_requested || call.model_served),
          ttftS: call.ttft_s ?? null,
          tokPerS: callThroughput(call),
        })),
    }));
}
