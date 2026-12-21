import { useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useStore } from "zustand";

import { methodLabel } from "../app/landing";
import type { SessionInfo } from "../contracts";
import { dataSource } from "../datasource";
import { formatScore, modelLabel } from "../lib/format";
import type { SessionView } from "../lib/reducer";
import { ChapterFrame } from "../session/SearchChapter";
import { searchCounts, searchLines } from "../session/search";
import { prefersReducedMotion, useMaxDepth } from "../session/stageData";
import { useStage } from "../stage/StageProvider";
import type { StageLayer } from "../stage/types";
import { llmNote, raceNote, sideResult, targetProtected, type SideResult } from "./copy";
import { racePair, type RacePair, type RaceSummary } from "./model";
import { createRaceStore } from "./store";

const NO_BUILDINGS = new Map<number, never>();

function secs(t: number): string {
  return `${t.toFixed(1)} s`;
}

function latestRound(view: SessionView): number {
  return view.rounds.reduce((n, r) => Math.max(n, r.round), 0);
}

function sideLayer(view: SessionView, depth: Float32Array | null): StageLayer {
  return {
    depth,
    ghost: depth !== null,
    buildings: NO_BUILDINGS,
    lines: searchLines(view, latestRound(view), null),
  };
}

/** `session.started` time of a side: its last event time minus its session length. */
function startOf(endT: number, summary: RaceSummary | null, side: "a" | "b"): number {
  return summary === null ? 0 : endT - summary[side].endT;
}

/**
 * Chapter 4, the race (J13): Ultra-fast and Standard replay on one clock in
 * two side-by-side viewports with the same camera over the whole town, each
 * with its own proposals. The time to target and target follow WEB §4.5
 * (race/model.ts) from the full logs.
 */
export function RaceChapter({ pair }: { pair: RacePair }) {
  const store = useMemo(() => createRaceStore(dataSource, pair.a, pair.b), [pair.a, pair.b]);
  useEffect(() => {
    void store.getState().start();
    return () => store.getState().stop();
  }, [store]);
  const s = useStore(store);
  const stage = useStage();

  const baseA = s.finalA?.runs["b-nothing"] ?? null;
  const baseB = s.finalB?.runs["b-nothing"] ?? null;
  const depthA = useMaxDepth(pair.a, baseA);
  const depthB = useMaxDepth(pair.b, baseB);

  // Split: the search pose rises, the stage divides into two viewports.
  useEffect(() => {
    if (stage === null) return;
    stage.setOutline(false);
    stage.setDim(0.3);
    void stage.flyTo("race", prefersReducedMotion() ? 0 : 1400);
    return () => stage.setCompare(null);
  }, [stage]);

  const left = useMemo(() => sideLayer(s.viewA, depthA), [s.viewA, depthA]);
  const right = useMemo(() => sideLayer(s.viewB, depthB), [s.viewB, depthB]);
  useEffect(() => {
    stage?.setCompare({ mode: "twin", left, right });
  }, [stage, left, right]);

  if (s.load === "error") {
    return (
      <ChapterFrame>
        <div role="alert" className="glass-dense mx-auto mt-24 max-w-lg p-8">
          <p className="font-display text-title">The race recordings could not be loaded.</p>
          <p className="mt-2 text-ui text-mist">{s.error}</p>
        </div>
      </ChapterFrame>
    );
  }

  const nameA = s.infoA ? methodLabel(s.infoA.arm.arm_id) : "Left";
  const nameB = s.infoB ? methodLabel(s.infoB.arm.arm_id) : "Right";
  const summary = s.summary;
  const feasibleA = s.finalA !== null && s.finalA.best.length > 0;
  const feasibleB = s.finalB !== null && s.finalB.best.length > 0;
  const note =
    summary !== null
      ? raceNote(summary, nameA, nameB, feasibleA, feasibleB, targetProtected(summary.target, s.finalA, s.finalB))
      : null;
  const llm = summary !== null ? llmNote(s.finalA, s.finalB, nameA, nameB) : null;
  const maxT = Math.max(s.endA, s.endB);
  const done = s.load === "done";

  return (
    <ChapterFrame>
      <header className="pointer-events-auto absolute inset-x-0 top-0 text-center">
        <p className="label text-mist">Chapter 4 · The race</p>
        <h1 className="mt-2 font-display text-chapter text-paper">Same town. Same brief. One clock.</h1>
        <p className="mx-auto mt-2 max-w-[1400px] text-lead text-mist" data-testid="race-note">
          {note ?? "Loading both recordings…"}
        </p>
        {llm !== null && (
          <p className="mt-1 text-ui text-mist" data-testid="race-llm">
            {llm}
          </p>
        )}
      </header>

      <div className="absolute inset-x-8 top-[164px] bottom-[240px] grid grid-cols-2 gap-4">
        <Viewport
          side="a"
          info={s.infoA}
          view={s.viewA}
          final={s.finalA}
          summary={summary}
          clockT={s.clockT}
          endT={s.endA}
        />
        <Viewport
          side="b"
          info={s.infoB}
          view={s.viewB}
          final={s.finalB}
          summary={summary}
          clockT={s.clockT}
          endT={s.endB}
        />
      </div>

      <ClockPanel
        clockT={s.clockT}
        maxT={maxT}
        done={done}
        viewA={s.viewA}
        viewB={s.viewB}
        finalA={s.finalA}
        finalB={s.finalB}
        nameA={nameA}
        nameB={nameB}
        summary={summary}
        endA={s.endA}
        endB={s.endB}
        onRestart={() => store.getState().restart()}
      />
    </ChapterFrame>
  );
}

function Viewport({
  side,
  info,
  view,
  final,
  summary,
  clockT,
  endT,
}: {
  side: "a" | "b";
  info: SessionInfo | null;
  view: SessionView;
  final: SessionView | null;
  summary: RaceSummary | null;
  clockT: number;
  endT: number;
}) {
  const counts = searchCounts(view);
  const start = startOf(endT, summary, side);
  const result: SideResult | null =
    summary === null || final === null ? null : sideResult(summary[side], clockT, final.best.length > 0, start);
  const finished = clockT >= endT && endT > 0;
  const align = side === "a" ? "items-start text-left" : "items-end text-right";
  const accent = side === "a" ? "text-ultrafast" : "text-paper";
  return (
    <section
      className="relative flex flex-col justify-between rounded-[20px] bg-gradient-to-b from-transparent from-55% to-[rgb(4_18_26/0.6)] p-6 ring-1 ring-glass-edge"
      aria-label={info ? `${methodLabel(info.arm.arm_id)} viewport` : "Viewport"}
      data-testid="race-viewport"
    >
      <p className={`label ${accent}`}>
        {side === "a" ? "● " : "■ "}
        {info ? `${methodLabel(info.arm.arm_id)} · ${modelLabel(info.arm.proposer_model ?? "").replace(/ Ultra-fast$/, "")}` : "Loading…"}
      </p>
      <div className={`flex flex-col ${align}`}>
        {result !== null && (
          <>
            <p
              className={`font-display text-[6rem] leading-none tabular-nums ${result.state === "running" ? "text-fog" : "text-paper"}`}
              data-testid="race-result"
            >
              {result.figure}
            </p>
            <p className="mt-1 text-lead text-paper">{result.caption}</p>
          </>
        )}
        <p className="mt-1 text-ui text-mist tabular-nums">
          {counts.simulated} simulated · {counts.feasible} feasible ·{" "}
          {finished ? `finished ${secs(Math.max(0, endT - start))}` : `elapsed ${secs(Math.max(0, Math.min(clockT, endT) - start))}`}
        </p>
      </div>
    </section>
  );
}

function ClockPanel({
  clockT,
  maxT,
  done,
  viewA,
  viewB,
  finalA,
  finalB,
  nameA,
  nameB,
  summary,
  endA,
  endB,
  onRestart,
}: {
  endA: number;
  endB: number;
  clockT: number;
  maxT: number;
  done: boolean;
  viewA: SessionView;
  viewB: SessionView;
  finalA: SessionView | null;
  finalB: SessionView | null;
  nameA: string;
  nameB: string;
  summary: RaceSummary | null;
  onRestart: () => void;
}) {
  const W = 1640;
  const x = (t: number) => 80 + (Math.max(0, t) / Math.max(maxT, 1)) * (W - 160);
  const yA = 56;
  const yB = 98;
  const startA = startOf(endA, summary, "a");
  const startB = startOf(endB, summary, "b");
  const lane = (view: SessionView, start: number, y: number, colour: string, square: boolean) =>
    view.rounds
      .filter((r) => r.endedT !== undefined)
      .map((r) =>
        square ? (
          <rect key={r.round} x={x(r.endedT! - start) - 4} y={y - 4} width={8} height={8} fill="none" stroke={colour} strokeWidth={1.5} />
        ) : (
          <g key={r.round}>
            <line x1={x(r.endedT! - start)} x2={x(r.endedT! - start)} y1={y - 22} y2={y + 14} stroke={colour} strokeWidth={1.5} />
            <text x={x(r.endedT! - start)} y={y - 28} textAnchor="middle" fontSize={12} fill={colour}>
              R{r.round}
            </text>
          </g>
        ),
      );
  const reached = (clock: RaceSummary["a"] | undefined, start: number) =>
    clock?.reachedT != null && clockT - start >= clock.reachedT ? clock.reachedT : null;
  const reachedA = reached(summary?.a, startA);
  const reachedB = reached(summary?.b, startB);
  const target = summary?.target ?? null;
  const noFeasible = (final: SessionView | null, side: "a" | "b") =>
    final !== null && final.best.length === 0 && summary !== null && clockT >= (side === "a" ? endA : endB);
  return (
    <section className="pointer-events-auto absolute inset-x-12 bottom-0 h-[220px] rounded-[20px] px-6 pt-4 glass-dense" aria-label="Replay clock">
      <div className="flex items-baseline gap-4">
        <p className="font-display text-[2rem] leading-none tabular-nums text-paper">{secs(Math.min(clockT, maxT))}</p>
        <p className="text-ui text-mist">replay clock · {done ? "finished" : "playing"}</p>
        <p className="ml-auto text-ui text-mist">Time to the target score on one clock · rounds marked</p>
        <button type="button" onClick={onRestart} className="rounded-full border border-glass-edge px-4 py-1.5 text-ui text-paper hover:border-lumen">
          Replay from start
        </button>
      </div>
      <svg viewBox={`0 0 ${W} 150`} className="mt-1 h-[150px] w-full" role="img" aria-label={`${nameA} and ${nameB} on one clock`}>
        {target !== null && (
          <text x={70} y={yA + 4} textAnchor="end" fontSize={12} fill="var(--color-mist)" fontFamily="var(--font-mono)">
            {formatScore(target).replace("-", "−")}
          </text>
        )}
        <line x1={80} x2={W - 80} y1={yA} y2={yA} stroke="var(--color-fog)" strokeDasharray="6 6" strokeWidth={1} />
        <line x1={80} x2={W - 80} y1={yB} y2={yB} stroke="var(--color-fog)" strokeDasharray="2 6" strokeWidth={1} />
        {lane(viewA, startA, yA, "var(--color-ultrafast)", false)}
        {lane(viewB, startB, yB, "var(--color-mist)", true)}
        {reachedA !== null && (
          <g>
            <line x1={x(reachedA)} x2={x(Math.min(clockT - startA, summary!.a.endT))} y1={yA} y2={yA} stroke="var(--color-ultrafast)" strokeWidth={4} strokeLinecap="round" />
            <circle cx={x(reachedA)} cy={yA} r={7} fill="var(--color-ultrafast)" />
            <text x={x(reachedA) + 12} y={yA + 24} fontSize={13} fontWeight={600} fill="var(--color-paper)">
              {nameA} · reached the target {secs(reachedA)}
            </text>
          </g>
        )}
        {reachedB !== null && (
          <g>
            <line x1={x(reachedB)} x2={x(Math.min(clockT - startB, summary!.b.endT))} y1={yB} y2={yB} stroke="var(--color-paper)" strokeWidth={4} strokeLinecap="round" />
            <circle cx={x(reachedB)} cy={yB} r={7} fill="var(--color-paper)" />
            <text x={x(reachedB) + 12} y={yB + 24} fontSize={13} fontWeight={600} fill="var(--color-paper)">
              {nameB} · reached the target {secs(reachedB)}
            </text>
          </g>
        )}
        {noFeasible(finalA, "a") && (
          <text x={x(summary!.a.endT)} y={yA + 24} textAnchor="end" fontSize={13} fontWeight={600} fill="var(--color-paper)">
            {nameA} · no feasible run in {searchCounts(finalA!).simulated}
          </text>
        )}
        {noFeasible(finalB, "b") && (
          <text x={x(summary!.b.endT)} y={yB + 24} textAnchor="end" fontSize={13} fontWeight={600} fill="var(--color-paper)">
            {nameB} · no feasible run in {searchCounts(finalB!).simulated}
          </text>
        )}
        <line x1={x(clockT)} x2={x(clockT)} y1={20} y2={118} stroke="var(--color-lumen)" strokeWidth={1} opacity={done ? 0 : 0.7} />
        <text x={80} y={140} fontSize={12} fill="var(--color-mist)">0 s</text>
        <text x={W - 80} y={140} textAnchor="end" fontSize={12} fill="var(--color-mist)">{secs(maxT)}</text>
      </svg>
    </section>
  );
}

/**
 * Route wrapper: `?a=&b=` when given (WEB §4.5), else the exported story pair.
 */
export function RaceChapterRoute() {
  const [params] = useSearchParams();
  const a = params.get("a");
  const b = params.get("b");
  const [story, setStory] = useState<RacePair | null | undefined>(undefined);
  useEffect(() => {
    if (a !== null && b !== null) return;
    let cancelled = false;
    dataSource
      .index()
      .then((index) => !cancelled && setStory(racePair(index, "story")))
      .catch(() => !cancelled && setStory(null));
    return () => {
      cancelled = true;
    };
  }, [a, b]);
  const pair = a !== null && b !== null ? { a, b } : story;
  if (pair === undefined) return null;
  if (pair === null) {
    return (
      <ChapterFrame>
        <div role="status" className="glass mx-auto mt-24 max-w-lg p-8 text-center">
          <p className="font-display text-title text-paper">Race recording unavailable.</p>
          <Link to="/evidence" className="mt-3 inline-block text-ui text-lumen hover:underline">
            View evidence
          </Link>
        </div>
      </ChapterFrame>
    );
  }
  return <RaceChapter pair={pair} />;
}
