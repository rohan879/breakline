import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useStore } from "zustand";

import { methodLabel } from "../app/landing";
import { dataSource } from "../datasource";
import { formatGbpCompact, formatScore } from "../lib/format";
import { useStage } from "../stage/StageProvider";
import type { StageLayer } from "../stage/types";
import { wallBuildingStatuses } from "../wall/buildingStatus";
import { buildWallSlots, type WallRun, type WallSlot } from "../wall/layout";
import { AiUnderTheHood } from "./AiUnderTheHood";
import { Anchored } from "./Anchored";
import { useRandomComparison } from "./randomCompare";
import { createReplayStore } from "./replay";
import {
  bestFeasibleRun,
  failureReasons,
  feasibleSummary,
  featuredFailedRun,
  lineMidpoint,
  payoffSentence,
  roundStrip,
  runLines,
  searchCounts,
  searchHeadline,
  searchLines,
  stageBuildings,
  tileReason,
  type ProposalMark,
  type RoundStripEntry,
} from "./search";
import { prefersReducedMotion, useBuildingUnits, useMaxDepth } from "./stageData";

const STRATEGIST_ROWS = ["Direct", "Setback", "Targeted", "Explorer"];
const AI_ARMS = new Set(["ultrafast", "standard", "frontier", "oneshot"]);

function secs(t: number): string {
  return `${t.toFixed(1)} s`;
}

function capitalise(text: string): string {
  return text.charAt(0).toUpperCase() + text.slice(1);
}

export interface SearchChapterProps {
  sessionId: string;
}

/**
 * Chapter 3, the AI's search (J11, J12): every proposal drawn on the terrain
 * as it arrives on the replay clock, the round strip, the payoff beat (the
 * best-looking proposal the simulator rejected) and the 4 × 4 grid view.
 */
export function SearchChapter({ sessionId }: SearchChapterProps) {
  const store = useMemo(() => createReplayStore(dataSource, sessionId), [sessionId]);
  useEffect(() => {
    void store.getState().start();
    return () => store.getState().stop();
  }, [store]);
  const { info, view, final, clockT, endT, load, error } = useStore(store);
  const stage = useStage();
  const [mode, setMode] = useState<"terrain" | "grid">("terrain");
  const [selected, setSelected] = useState<string | null>(null);
  const [pinnedRound, setPinnedRound] = useState<number | null>(null);
  const [hoodRunId, setHoodRunId] = useState<string | null>(null);
  const closeHood = useCallback(() => setHoodRunId(null), []);
  const openHood = useCallback((runId: string) => {
    setSelected(runId);
    setHoodRunId(runId);
  }, []);

  const latestRound = view.rounds.reduce((n, r) => Math.max(n, r.round), 0);
  const round = pinnedRound !== null ? Math.min(pinnedRound, Math.max(latestRound, 1)) : latestRound;
  const roundsTotal = Math.max(info?.arm.rounds ?? 0, latestRound);
  const counts = searchCounts(view);
  const done = load === "done";
  // The payoff beat lands once the search rounds are over (verification may still run).
  const searchOver = view.status !== "idle" && view.status !== "running";
  const featured = searchOver ? featuredFailedRun(view) : null;
  const best = bestFeasibleRun(view);
  const baseline = (final ?? view).runs["b-nothing"] ?? null;
  const random = useRandomComparison(searchOver ? (info ?? null) : null);
  const units = useBuildingUnits(info?.site_id ?? null);
  const ghost = useMaxDepth(sessionId, baseline);
  const events = useStore(store, (s) => s.events);
  const t0 = events.find((e) => e.type === "session.started")?.t ?? events[0]?.t ?? 0;
  const searchEndT = final?.rounds.at(-1)?.endedT ?? null;
  const selectedRun: WallRun | null = selected !== null ? (view.runs[selected] ?? null) : null;
  const hoodRun = hoodRunId !== null ? (view.runs[hoodRunId] ?? final?.runs[hoodRunId] ?? null) : null;

  // Stage: search pose, calm ghost of the do-nothing flood, proposals as lines.
  useEffect(() => {
    if (stage === null) return;
    stage.setCompare(null);
    stage.setOutline(false);
    void stage.flyTo("search", prefersReducedMotion() ? 0 : 1200);
  }, [stage]);

  useEffect(() => {
    stage?.setDim(mode === "grid" ? 0.6 : 0.08);
  }, [stage, mode]);

  const layer: StageLayer = useMemo(() => {
    const unitsOrEmpty = units ?? [];
    const statuses =
      units === null || baseline === null
        ? null
        : selectedRun !== null && selectedRun.simulated
          ? wallBuildingStatuses(unitsOrEmpty, selectedRun.flooded_buildings, baseline.flooded_buildings)
          : wallBuildingStatuses(unitsOrEmpty, baseline.flooded_buildings, null);
    return {
      depth: ghost,
      ghost: ghost !== null,
      buildings: stageBuildings(statuses),
      lines: searchLines(view, round, selected),
    };
  }, [units, baseline, selectedRun, ghost, view, round, selected]);

  useEffect(() => {
    stage?.setLayer(layer);
  }, [stage, layer]);

  const labelRun = selectedRun ?? best;
  const label = useMemo(() => {
    if (labelRun === null) return null;
    const lines = runLines(labelRun);
    if (lines.length === 0) return null;
    return { xy: lineMidpoint(lines[0]!) };
  }, [labelRun]);
  // The scheme's own name carries its length; the lens adds only the verdict or counts.
  const labelDetail =
    labelRun === null
      ? null
      : labelRun.metrics?.feasible
        ? counts.feasible === 1
          ? "The only line that passed"
          : null
        : labelRun.metrics !== null
          ? `${labelRun.metrics.properties_protected} stay dry · ${labelRun.metrics.properties_newly_flooded} newly flooded`
          : null;

  if (load === "error") {
    return (
      <ChapterFrame>
        <div role="alert" className="glass-dense mx-auto mt-24 max-w-lg p-8">
          <p className="font-display text-title">This recording could not be loaded.</p>
          <p className="mt-2 text-ui text-mist">{error}</p>
        </div>
      </ChapterFrame>
    );
  }

  const arm = info?.arm.arm_id ?? "";

  return (
    <ChapterFrame>
      {/* Left: what this chapter shows. */}
      <section className="pointer-events-auto absolute top-0 left-12 w-[600px] animate-condense">
        {mode === "terrain" && (
          <>
        <p className="label text-mist">
          Chapter 3 · The AI's search
          {arm !== "" && <span className="text-ultrafast"> · ● {methodLabel(arm)} model</span>}
        </p>
        <h1 className="mt-3 font-display text-chapter text-paper" data-testid="search-headline">
          {load === "loading" ? "Loading the recorded search…" : searchHeadline(counts, !searchOver)}
        </h1>
        <p className="mt-4 max-w-[540px] text-lead text-mist">
          Every line is a defence the model proposed on this terrain, arriving round by round
          {searchEndT !== null ? ` in ${Math.round(Math.max(0, searchEndT - t0))} seconds` : ""}.
          Coral lines failed the brief. Dashed lines never reached the simulator: duplicates, or lines
          the checker rejected first.
        </p>
        <ul className="mt-4 flex gap-6 text-ui text-mist" aria-label="Line key">
          <li className="flex items-center gap-2">
            <span className="inline-block h-0.5 w-6 bg-flooded" /> Failed the brief ✕
          </li>
          <li className="flex items-center gap-2">
            <span className="inline-block h-0.5 w-6 bg-kept" /> Feasible ✓
          </li>
          <li className="flex items-center gap-2">
            <span className="inline-block w-6 border-t-2 border-dashed border-mist" /> Not simulated
          </li>
        </ul>
          </>
        )}
        <div className="mt-6 inline-flex rounded-full p-1 glass" role="group" aria-label="View">
          {(["terrain", "grid"] as const).map((m) => (
            <button
              key={m}
              type="button"
              aria-pressed={mode === m}
              onClick={() => setMode(m)}
              className={`rounded-full px-4 py-1.5 text-ui ${mode === m ? "bg-lumen/15 text-paper" : "text-mist hover:text-paper"}`}
            >
              {m === "terrain" ? "On the terrain" : "Grid"}
            </button>
          ))}
        </div>
      </section>

      {/* Right: the payoff beat, then the honest best feasible. */}
      {mode === "terrain" && (
        <aside className="pointer-events-auto absolute top-0 right-12 flex max-h-[calc(100%-150px)] w-[440px] flex-col gap-4 overflow-y-auto">
          {featured !== null && info !== null && (
            <PayoffCard
              run={featured}
              reasons={failureReasons(featured, info.brief)}
              selected={selected === featured.run_id}
              onShow={() => setSelected(selected === featured.run_id ? null : featured.run_id)}
              onHood={() => openHood(featured.run_id)}
            />
          )}
          <BestCard
            run={best}
            t0={t0}
            doNothingFlooded={baseline?.metrics?.properties_flooded ?? null}
            onlyOne={counts.feasible === 1}
            selected={best !== null && selected === best.run_id}
            onShow={() => best && setSelected(selected === best.run_id ? null : best.run_id)}
            onHood={() => best && openHood(best.run_id)}
            sessionId={sessionId}
            random={random}
            loading={load === "loading"}
          />
        </aside>
      )}

      {mode === "terrain" && labelRun !== null && label !== null && (
        <Anchored stage={stage} xy={label.xy}>
          <div className="glass-dense max-w-[300px] rounded-[14px] px-4 py-3 text-ui">
            <p className={labelRun.metrics?.feasible ? "font-semibold text-defence" : labelRun.simulated ? "font-semibold text-flooded" : "font-semibold text-paper"}>
              {labelRun.metrics?.feasible ? "Best" : labelRun.simulated ? "Failed the brief" : "Not simulated"}:{" "}
              {labelRun.scheme.label ?? labelRun.run_id}
            </p>
            {(labelDetail !== null) && <p className="text-mist">{labelDetail}</p>}
          </div>
        </Anchored>
      )}

      {mode === "grid" && (
        <GridView
          view={view}
          round={Math.max(round, 1)}
          roundsTotal={roundsTotal}
          latest={latestRound}
          ai={AI_ARMS.has(arm)}
          selected={selected}
          doNothingFlooded={baseline?.metrics?.properties_flooded ?? null}
          onSelect={setSelected}
          onHood={openHood}
          onRound={(r) => setPinnedRound(r >= latestRound ? null : r)}
          onShowOnTerrain={() => setMode("terrain")}
        />
      )}

      {mode === "terrain" && (
        <RoundStrip
          entries={roundStrip(view, t0)}
          clockT={clockT}
          endT={endT}
          done={done}
          roundsTotal={roundsTotal}
          strategists={info?.arm.strategists ?? null}
          perCall={info?.arm.schemes_per_call ?? null}
          current={pinnedRound}
          onRound={(r) => setPinnedRound(pinnedRound === r || r >= latestRound ? null : r)}
          onReplay={() => {
            setPinnedRound(null);
            store.getState().restart();
          }}
          onSkip={() => store.getState().skipToEnd()}
        />
      )}

      {hoodRun !== null && info !== null && (
        <div className="pointer-events-auto">
          <AiUnderTheHood key={hoodRun.run_id} sessionId={sessionId} info={info} run={hoodRun} onClose={closeHood} />
        </div>
      )}
    </ChapterFrame>
  );
}

/** Route wrapper for `/s/:sessionId`. */
export function SearchChapterRoute() {
  const { sessionId } = useParams();
  return sessionId ? <SearchChapter key={sessionId} sessionId={sessionId} /> : null;
}

/** Chapter overlay filling the shell's main area (between header and footer). */
export function ChapterFrame({ children }: { children: React.ReactNode }) {
  return <div className="pointer-events-none absolute inset-x-0 top-6 bottom-3">{children}</div>;
}

function PayoffCard({
  run,
  reasons,
  selected,
  onShow,
  onHood,
}: {
  run: WallRun;
  reasons: string[];
  selected: boolean;
  onShow: () => void;
  onHood: () => void;
}) {
  const m = run.metrics!;
  return (
    <article className="glass p-6 animate-condense" data-testid="payoff">
      <p className="label text-mist">What the checker caught</p>
      <h2 className="mt-2 font-display text-[2.25rem] leading-[1.05] text-paper">
        {m.properties_protected} stay dry.{" "}
        {m.properties_newly_flooded > 0 && <span className="text-newly">{m.properties_newly_flooded} flood instead.</span>}
      </h2>
      <p className="mt-3 text-ui text-paper">{payoffSentence(run)}</p>
      <p className="mt-3 text-ui text-mist">
        {run.scheme.label ?? run.run_id} · round {run.round ?? "—"}
        {run.scheme.origin.strategist ? ` · ${run.scheme.origin.strategist} strategist` : ""}
      </p>
      <h3 className="mt-4 label text-flooded">✕ Why it failed the brief</h3>
      <ul className="mt-2 space-y-1 text-ui text-paper">
        {reasons.map((reason) => (
          <li key={reason} className="flex gap-2">
            <span aria-hidden className="text-flooded">·</span>
            {reason}
          </li>
        ))}
      </ul>
      <div className="mt-4 flex flex-wrap items-center gap-x-4 gap-y-2">
        <button type="button" onClick={onShow} aria-pressed={selected} className="rounded-full border border-glass-edge px-4 py-2 text-ui text-paper hover:border-lumen">
          {selected ? "Hide on terrain" : "Show who it floods"}
        </button>
        <button type="button" onClick={onHood} className="text-ui font-semibold text-lumen hover:underline">
          Under the hood ›
        </button>
        <span className="font-mono text-[0.8125rem] text-fog">
          {formatScore(m.score)} · {formatGbpCompact(m.cost_gbp)}
        </span>
      </div>
    </article>
  );
}

function BestCard({
  run,
  t0,
  doNothingFlooded,
  onlyOne,
  selected,
  onShow,
  onHood,
  sessionId,
  random,
  loading,
}: {
  run: WallRun | null;
  t0: number;
  doNothingFlooded: number | null;
  onlyOne: boolean;
  selected: boolean;
  onShow: () => void;
  onHood: () => void;
  sessionId: string;
  random: ReturnType<typeof useRandomComparison>;
  loading: boolean;
}) {
  return (
    <article className="glass p-6 animate-condense" data-testid="best-feasible">
      <p className="label text-mist">{onlyOne ? "The only feasible line" : "Best feasible so far"}</p>
      {run === null ? (
        <p className="mt-2 font-display text-[2rem] leading-tight text-paper">
          {loading ? "Loading…" : "No feasible line yet."}
        </p>
      ) : (
        <>
          <h2 className="mt-2 font-display text-[1.875rem] leading-tight text-paper">{run.scheme.label ?? run.run_id}</h2>
          <p className="text-ui text-mist">
            Round {run.round ?? "—"}
            {run.scheme.origin.strategist ? ` · ${run.scheme.origin.strategist} strategist` : ""} · found at {secs(Math.max(0, run.t - t0))}
          </p>
          <p className="mt-2 font-display text-[2.75rem] leading-none text-defence">
            {run.metrics!.properties_protected} stay dry
          </p>
          <p className="mt-3 text-ui text-paper">{feasibleSummary(run, doNothingFlooded)}</p>
          <div className="mt-4 flex flex-wrap items-center gap-x-4 gap-y-2">
            <button type="button" onClick={onShow} aria-pressed={selected} className="rounded-full border border-glass-edge px-4 py-2 text-ui text-paper hover:border-lumen">
              {selected ? "Hide on terrain" : "Show on terrain"}
            </button>
            <button type="button" onClick={onHood} className="text-ui font-semibold text-lumen hover:underline">
              Under the hood ›
            </button>
            {run.frames_file && (
              <Link to={`/hero/${encodeURIComponent(sessionId)}?run=${encodeURIComponent(run.run_id)}`} className="text-ui text-lumen hover:underline">
                Watch its flood ›
              </Link>
            )}
          </div>
        </>
      )}
      {random !== null && (
        <p className="mt-4 border-t border-glass-edge pt-4 text-ui text-mist">
          A different method, <strong className="text-paper">random search</strong>,{" "}
          {random.bestProtected === null
            ? `found no feasible line in ${random.simulated} simulations.`
            : `found a feasible line that keeps ${random.bestProtected} ${random.bestProtected === 1 ? "property" : "properties"} dry (${random.feasible} of ${random.simulated} feasible).`}{" "}
          <Link to={`/s/${encodeURIComponent(random.info.session_id)}`} className="text-lumen hover:underline">
            Compare ↗
          </Link>
        </p>
      )}
    </article>
  );
}

const MARK_CLASS: Record<ProposalMark, string> = {
  failed: "bg-flooded",
  feasible: "bg-kept",
  unsimulated: "bg-fog/50 h-1 w-1",
  pending: "bg-fog/20 h-1 w-1",
};

function RoundStrip({
  entries,
  clockT,
  endT,
  done,
  roundsTotal,
  strategists,
  perCall,
  current,
  onRound,
  onReplay,
  onSkip,
}: {
  entries: RoundStripEntry[];
  clockT: number;
  endT: number;
  done: boolean;
  roundsTotal: number;
  strategists: number | null;
  perCall: number | null;
  current: number | null;
  onRound: (round: number) => void;
  onReplay: () => void;
  onSkip: () => void;
}) {
  const completed = entries.filter((e) => e.endedT !== null).length;
  const slots = Array.from({ length: roundsTotal }, (_, i) => entries.find((e) => e.round === i + 1) ?? null);
  return (
    <section
      className="pointer-events-auto absolute inset-x-12 bottom-0 flex items-stretch gap-2 rounded-[20px] p-4 glass-dense"
      aria-label="Rounds"
      data-testid="round-strip"
    >
      <div className="flex w-[240px] shrink-0 flex-col justify-center pl-2">
        <p className="font-display text-[2rem] leading-none tabular-nums text-paper" aria-live="off">
          {secs(Math.min(clockT, endT))}
        </p>
        <p className="mt-1 text-[0.8125rem] text-mist">
          {completed} {completed === 1 ? "round" : "rounds"} complete
          {strategists !== null && perCall !== null && (
            <>
              <br />
              {strategists} strategists × {perCall} proposals
            </>
          )}
        </p>
        <div className="mt-2 flex gap-3 text-[0.8125rem]">
          <button type="button" onClick={onReplay} className="text-lumen hover:underline">
            Replay
          </button>
          {!done && (
            <button type="button" onClick={onSkip} className="text-lumen hover:underline">
              Skip to end
            </button>
          )}
        </div>
      </div>
      {slots.map((entry, i) => {
        const round = i + 1;
        const active = current === round || (current === null && entry !== null && round === entries.at(-1)?.round);
        return (
          <button
            key={round}
            type="button"
            disabled={entry === null}
            onClick={() => onRound(round)}
            aria-pressed={current === round}
            className={`flex min-w-0 flex-1 flex-col rounded-[14px] px-3 py-2 text-left transition-colors ${active ? "bg-lumen/10 ring-1 ring-lumen/40" : "hover:bg-paper/5"} disabled:opacity-40`}
          >
            <span className="flex justify-between text-[0.8125rem]">
              <span className="font-semibold text-paper">R{round}</span>
              <span className="tabular-nums text-mist">{entry?.endedT != null ? secs(entry.endedT) : ""}</span>
            </span>
            <span className="mt-2 flex h-3 flex-wrap items-center gap-[3px]" aria-hidden>
              {(entry?.marks ?? []).map((mark, k) => (
                <span
                  key={k}
                  className={`inline-block rounded-[1px] ${mark === "failed" || mark === "feasible" ? "h-3 w-1.5" : ""} ${MARK_CLASS[mark]}`}
                />
              ))}
            </span>
            <span className="mt-2 text-[0.8125rem] text-mist">
              {entry === null ? "" : `${entry.simulated} sim`}
              {entry !== null && entry.feasible > 0 && <span className="text-kept"> · {entry.feasible} ✓</span>}
            </span>
          </button>
        );
      })}
    </section>
  );
}

function GridView({
  view,
  round,
  roundsTotal,
  latest,
  ai,
  selected,
  doNothingFlooded,
  onSelect,
  onHood,
  onRound,
  onShowOnTerrain,
}: {
  view: Parameters<typeof buildWallSlots>[0];
  round: number;
  roundsTotal: number;
  latest: number;
  ai: boolean;
  selected: string | null;
  doNothingFlooded: number | null;
  onSelect: (runId: string | null) => void;
  onHood: (runId: string) => void;
  onRound: (round: number) => void;
  onShowOnTerrain: () => void;
}) {
  const slots = buildWallSlots(view, round);
  const roundInfo = view.rounds.find((r) => r.round === round);
  const proposals = roundInfo ? Object.values(roundInfo.proposed).reduce((n, s) => n + s.length, 0) : 0;
  const runs = (roundInfo?.runIds ?? []).map((id) => view.runs[id]).filter((r) => r !== undefined);
  const simulated = runs.filter((r) => r.simulated && !r.run_id.startsWith("v-") && r.run_id !== "b-nothing").length;
  const feasible = runs.filter((r) => r.simulated && r.metrics?.feasible).length;
  const rows = [0, 1, 2, 3];
  return (
    <section
      className="pointer-events-auto absolute top-0 right-12 left-[300px] rounded-[20px] p-8 glass-dense animate-condense"
      aria-label={`Round ${round} grid`}
      data-testid="search-grid"
    >
      <header className="flex items-center gap-4">
        <button type="button" aria-label="Previous round" disabled={round <= 1} onClick={() => onRound(round - 1)} className="grid h-11 w-11 place-items-center rounded-full border border-glass-edge text-paper disabled:opacity-40">
          ‹
        </button>
        <h2 className="font-display text-[2.75rem] leading-none text-paper">
          Round {round} of {roundsTotal}
        </h2>
        <button type="button" aria-label="Next round" disabled={round >= latest} onClick={() => onRound(round + 1)} className="grid h-11 w-11 place-items-center rounded-full border border-glass-edge text-paper disabled:opacity-40">
          ›
        </button>
        <p className="text-ui text-mist">
          {proposals} proposals · {simulated} simulated · {feasible} feasible
        </p>
        {doNothingFlooded !== null && (
          <p className="ml-auto rounded-[10px] border border-glass-edge px-3 py-1.5 text-ui text-paper">
            Do nothing · <span className="font-semibold text-flooded">{doNothingFlooded} flooded</span>
          </p>
        )}
      </header>
      <div className="mt-6 grid grid-cols-[120px_repeat(4,minmax(0,1fr))] gap-3">
        {rows.map((row) => (
          <Row key={row} label={ai ? STRATEGIST_ROWS[row]! : ""} slots={slots.filter((s) => s.row === row)} selected={selected} onSelect={onSelect} onHood={onHood} />
        ))}
      </div>
      <footer className="mt-5 flex justify-between text-ui text-mist">
        <p>
          Each tile leads with homes: <strong className="text-paper">dry · newly flooded</strong>. Score and cost (±50%) sit below in mono.
        </p>
        <p>
          Selected tile = selected line on the terrain ·{" "}
          <button type="button" onClick={onShowOnTerrain} className="text-lumen hover:underline">
            Show on terrain
          </button>
        </p>
      </footer>
    </section>
  );
}

function Row({
  label,
  slots,
  selected,
  onSelect,
  onHood,
}: {
  label: string;
  slots: WallSlot[];
  selected: string | null;
  onSelect: (runId: string | null) => void;
  onHood: (runId: string) => void;
}) {
  return (
    <>
      <p className="self-center font-display text-[1.75rem] text-paper italic">{label}</p>
      {slots.map((slot) => (
        <GridTile key={slot.index} slot={slot} selected={slot.runId !== undefined && slot.runId === selected} onSelect={onSelect} onHood={onHood} />
      ))}
    </>
  );
}

function GridTile({
  slot,
  selected,
  onSelect,
  onHood,
}: {
  slot: WallSlot;
  selected: boolean;
  onSelect: (runId: string | null) => void;
  onHood: (runId: string) => void;
}) {
  const run = slot.run;
  if (run === undefined) {
    return (
      <div className={`h-[132px] rounded-[14px] border border-glass-edge ${slot.pending ? "shimmer" : ""}`} data-testid="grid-tile">
        {slot.pending && <p className="p-4 text-[0.8125rem] text-mist">Simulating…</p>}
      </div>
    );
  }
  const m = run.metrics;
  const state = slot.state;
  const head =
    state === "feasible" ? (
      <span className="text-kept">✓ Feasible</span>
    ) : state === "infeasible" ? (
      <span className="text-flooded">✕ Failed the brief</span>
    ) : (
      <span className="text-paper">✕ Not simulated</span>
    );
  const border = selected
    ? "border-lumen ring-1 ring-lumen"
    : state === "feasible"
      ? "border-kept/70"
      : "border-glass-edge";
  return (
    <div
      className={`relative h-[132px] rounded-[14px] border bg-deep/40 ${border} ${state === "not_simulated" ? "bg-[repeating-linear-gradient(135deg,transparent_0_10px,rgb(255_255_255/0.025)_10px_20px)]" : ""}`}
    >
      <button
        type="button"
        data-testid="grid-tile"
        aria-pressed={selected}
        onClick={() => onSelect(selected ? null : run.run_id)}
        className="flex h-full w-full flex-col items-start rounded-[14px] px-4 py-3 text-left"
      >
        <span className="text-ui font-semibold">{head}</span>
        {run.simulated && m !== null && (
          <span className="mt-1 font-display text-[1.6rem] leading-tight text-paper">
            {m.properties_protected} dry · {m.properties_newly_flooded} newly flooded
          </span>
        )}
        <span className="mt-1 line-clamp-1 text-[0.8125rem] text-mist" title={tileReason(run) ?? undefined}>{capitalise(tileReason(run) ?? "")}</span>
        {run.simulated && m !== null && (
          <span className="mt-auto font-mono text-[0.75rem] text-fog">
            {formatScore(m.score)} · {formatGbpCompact(m.cost_gbp)}
          </span>
        )}
      </button>
      <button
        type="button"
        aria-label={`Under the hood: ${run.scheme.label ?? run.run_id}`}
        onClick={() => onHood(run.run_id)}
        className="absolute right-3 bottom-2.5 font-mono text-[0.7rem] text-lumen hover:underline"
      >
        Under the hood ›
      </button>
    </div>
  );
}
