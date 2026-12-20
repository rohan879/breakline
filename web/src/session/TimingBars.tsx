import {
  Bar,
  BarChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import type { SessionView } from "../lib/reducer";
import { roundTimings, type RoundTiming } from "./timing";

const LLM_COLOUR = "#a371f7";
const SIM_COLOUR = "#9ecae1";

function TimingTooltip({
  active,
  payload,
}: {
  active?: boolean;
  payload?: Array<{ payload?: RoundTiming }>;
}) {
  if (!active || !payload || payload.length === 0) {
    return null;
  }
  const timing = payload[0]?.payload;
  if (timing === undefined) {
    return null;
  }
  return (
    <div className="max-w-[300px] rounded border border-rule bg-raised px-2 py-1 text-caption text-text">
      <div className="font-semibold">Round {timing.round}</div>
      <div className="text-muted">
        LLM {timing.llmS.toFixed(1)} s · sim {timing.simS.toFixed(1)} s
      </div>
      {timing.calls.map((call, index) => (
        <div key={`${call.strategist}-${index}`} className="text-muted">
          <span className="text-text">{call.strategist}</span> · {call.model} ·
          TTFT{" "}
          {call.ttftS === null ? "—" : `${call.ttftS.toFixed(2)} s`} ·{" "}
          {call.tokPerS === null ? "—" : `${Math.round(call.tokPerS)} tok/s`}
        </div>
      ))}
    </div>
  );
}

/**
 * Round timing bars (WEB §4.3): per round, stacked LLM seconds (purple) and
 * simulation seconds (blue); hovering a round shows each call's model, TTFT
 * and tok/s.
 */
export function TimingBars({ view }: { view: SessionView }) {
  const timings = roundTimings(view);
  if (timings.length === 0) {
    return (
      <span className="text-xs text-muted">No completed rounds yet.</span>
    );
  }
  return (
    <div className="flex h-full flex-col gap-1">
      <div className="h-24 w-full text-xs">
        <ResponsiveContainer width="100%" height="100%">
          <BarChart
            data={timings}
            margin={{ top: 4, right: 8, bottom: 0, left: -12 }}
          >
            <XAxis
              dataKey="round"
              tick={{ fill: "var(--color-muted)", fontSize: 12 }}
              tickFormatter={(value: number) => `R${value}`}
              stroke="var(--color-muted)"
            />
            <YAxis
              tick={{ fill: "var(--color-muted)", fontSize: 12 }}
              tickFormatter={(value: number) => `${value}`}
              stroke="var(--color-muted)"
              width={32}
            />
            <Tooltip
              content={<TimingTooltip />}
              cursor={{ fill: "rgba(255, 255, 255, 0.05)" }}
            />
            <Bar
              dataKey="llmS"
              stackId="timing"
              name="LLM"
              fill={LLM_COLOUR}
              isAnimationActive={false}
            />
            <Bar
              dataKey="simS"
              stackId="timing"
              name="Simulation"
              fill={SIM_COLOUR}
              isAnimationActive={false}
            />
          </BarChart>
        </ResponsiveContainer>
      </div>
      <div className="flex items-center gap-3 text-caption text-muted">
        <span className="flex items-center gap-1">
          <span
            className="inline-block h-2 w-2 rounded-sm"
            style={{ background: LLM_COLOUR }}
          />
          LLM
        </span>
        <span className="flex items-center gap-1">
          <span
            className="inline-block h-2 w-2 rounded-sm"
            style={{ background: SIM_COLOUR }}
          />
          Simulation
        </span>
        <span>seconds</span>
      </div>
    </div>
  );
}
