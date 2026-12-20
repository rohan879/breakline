import { useState } from "react";
import { useStore } from "zustand";

import type { SessionInfo } from "../contracts";
import { formatGbpCompact } from "../lib/format";
import {
  ARM_CHOICES,
  BUDGET_MAX_GBP,
  BUDGET_MIN_GBP,
  BUDGET_STEP_GBP,
  areaOptions,
  climateOptions,
  type ArmChoice,
} from "./form";
import type { BriefStore } from "./store";

const ARM_LABELS: Record<ArmChoice, string> = {
  ultrafast: "Ultra-fast",
  standard: "Standard",
  frontier: "Frontier",
  nsga: "NSGA-II",
  random: "Random",
};

const inputClass =
  "rounded border border-control bg-bg px-2 py-1 text-sm text-text";

function numberOr(value: number, fallback: number): number {
  return Number.isFinite(value) ? value : fallback;
}

export function BriefPanel({
  store,
  onStarted,
}: {
  store: BriefStore;
  onStarted: (info: SessionInfo) => void;
}) {
  const manifest = useStore(store, (state) => state.manifest);
  const form = useStore(store, (state) => state.form);
  const nexus = useStore(store, (state) => state.nexus);
  const errors = useStore(store, (state) => state.errors);
  const parsing = useStore(store, (state) => state.parsing);
  const parseError = useStore(store, (state) => state.parseError);
  const parsedModel = useStore(store, (state) => state.parsedModel);
  const starting = useStore(store, (state) => state.starting);
  const startError = useStore(store, (state) => state.startError);
  const update = useStore(store, (state) => state.update);
  const toggleArea = useStore(store, (state) => state.toggleArea);
  const parse = useStore(store, (state) => state.parse);
  const run = useStore(store, (state) => state.run);

  const [text, setText] = useState("");

  if (manifest === null || form === null) {
    return <span className="text-xs">Loading brief…</span>;
  }

  const onRun = async () => {
    const info = await run();
    if (info !== null) {
      onStarted(info);
    }
  };

  return (
    <form
      className="flex flex-col gap-3 text-xs"
      onSubmit={(event) => {
        event.preventDefault();
        void onRun();
      }}
    >
      <div className="flex justify-between gap-2">
        <span className="text-muted">Site</span>
        <span>{manifest.name}</span>
      </div>

      {nexus && (
        <div className="flex flex-col gap-1 border-b border-rule pb-3">
          <label htmlFor="brief-text" className="text-muted">
            Describe the brief
          </label>
          <textarea
            id="brief-text"
            className={`${inputClass} min-h-16`}
            value={text}
            onChange={(event) => setText(event.target.value)}
          />
          <button
            type="button"
            className="self-start rounded border border-control px-2 py-1 text-text disabled:opacity-50"
            disabled={parsing || text.trim() === ""}
            onClick={() => void parse(text)}
          >
            {parsing ? "Parsing…" : "Describe the brief"}
          </button>
          {parseError !== null && (
            <p role="alert" className="text-flooded">
              {parseError}
            </p>
          )}
          {parsedModel !== null && (
            <p className="text-muted">
              Parsed by Nexus Auto · served by {parsedModel}
            </p>
          )}
        </div>
      )}

      <label className="flex flex-col gap-1">
        <span className="text-muted">Event</span>
        <select
          className={inputClass}
          value={form.eventId}
          onChange={(event) => update({ eventId: event.target.value })}
        >
          {manifest.events.map((eventId) => (
            <option key={eventId} value={eventId}>
              {eventId}
            </option>
          ))}
        </select>
      </label>

      <label className="flex flex-col gap-1">
        <span className="text-muted">Climate</span>
        <select
          className={inputClass}
          value={form.climateUpliftPct}
          onChange={(event) =>
            update({ climateUpliftPct: Number(event.target.value) })
          }
        >
          {climateOptions(manifest, form.climateUpliftPct).map((option) => (
            <option key={option.uplift_pct} value={option.uplift_pct}>
              {option.label}
            </option>
          ))}
        </select>
      </label>

      <label className="flex flex-col gap-1">
        <span className="flex justify-between text-muted">
          <span>Budget</span>
          <span className="tabular-nums text-text">
            {formatGbpCompact(form.budgetGbp)}
          </span>
        </span>
        <input
          type="range"
          min={BUDGET_MIN_GBP}
          max={BUDGET_MAX_GBP}
          step={BUDGET_STEP_GBP}
          value={form.budgetGbp}
          onChange={(event) =>
            update({ budgetGbp: Number(event.target.value) })
          }
        />
        {errors.budget !== undefined && (
          <span role="alert" className="text-flooded">
            {errors.budget}
          </span>
        )}
      </label>

      <fieldset className="flex flex-col gap-1">
        <legend className="text-muted">Priority areas</legend>
        {areaOptions(manifest, form.priorityAreas).map((area) => (
          <label key={area.id} className="flex items-center gap-2">
            <input
              type="checkbox"
              checked={form.priorityAreas.includes(area.id)}
              onChange={() => toggleArea(area.id)}
            />
            <span>{area.name}</span>
            {area.propertyCount !== null && (
              <span className="text-muted">
                ({area.propertyCount} properties)
              </span>
            )}
          </label>
        ))}
        {errors.priorityAreas !== undefined && (
          <span role="alert" className="text-flooded">
            {errors.priorityAreas}
          </span>
        )}
      </fieldset>

      <label className="flex items-center justify-between gap-2">
        <span className="text-muted">Max new flooded properties</span>
        <input
          type="number"
          min={0}
          step={1}
          className={`${inputClass} w-20`}
          value={form.maxNewFloodedProperties}
          onChange={(event) =>
            update({
              maxNewFloodedProperties: numberOr(
                event.target.valueAsNumber,
                0,
              ),
            })
          }
        />
      </label>

      <label className="flex items-center justify-between gap-2">
        <span className="text-muted">Max downstream rise (m)</span>
        <input
          type="number"
          min={0}
          step="any"
          className={`${inputClass} w-20`}
          value={form.maxDownstreamRiseM}
          onChange={(event) =>
            update({
              maxDownstreamRiseM: numberOr(
                event.target.valueAsNumber,
                form.maxDownstreamRiseM,
              ),
            })
          }
        />
      </label>

      <label className="flex flex-col gap-1">
        <span className="text-muted">Arm</span>
        <select
          className={inputClass}
          value={form.armId}
          onChange={(event) =>
            update({ armId: event.target.value as ArmChoice })
          }
        >
          {ARM_CHOICES.map((armId) => (
            <option key={armId} value={armId}>
              {ARM_LABELS[armId]}
            </option>
          ))}
        </select>
      </label>

      <label className="flex items-center justify-between gap-2">
        <span className="text-muted">Rounds</span>
        <input
          type="number"
          min={1}
          step={1}
          className={`${inputClass} w-20`}
          value={form.rounds}
          onChange={(event) =>
            update({ rounds: numberOr(event.target.valueAsNumber, form.rounds) })
          }
        />
      </label>

      {startError !== null && (
        <p role="alert" className="text-flooded">
          {startError}
        </p>
      )}

      <button
        type="submit"
        className="rounded border border-ultrafast px-3 py-1.5 font-semibold text-ultrafast disabled:opacity-50"
        disabled={starting}
      >
        {starting ? "Starting…" : "Run"}
      </button>
    </form>
  );
}
