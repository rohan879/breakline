import { useEffect, useMemo, useState, type ReactNode } from "react";
import { useSearchParams } from "react-router-dom";

import { methodLabel, resolveStory } from "../app/landing";
import type { DataIndex, Event, SessionInfo, SiteManifest } from "../contracts";
import { dataSource } from "../datasource";
import { parseEventsJsonl } from "../datasource/replay";
import { reduceAll, type SessionView } from "../lib/reducer";
import { Anchored } from "../session/Anchored";
import { ChapterFrame } from "../session/SearchChapter";
import { loadMethodResult, useRandomComparison, type MethodResult } from "../session/randomCompare";
import { prefersReducedMotion, sessionFileUrl, useMaxDepth } from "../session/stageData";
import { useStage } from "../stage/StageProvider";
import type { StageLayer, XY } from "../stage/types";
import {
  formatSeconds,
  foundClause,
  foundFigure,
  screenTiming,
  screenVsFull,
  screenVsFullSentence,
  windowHours,
} from "./chapter";
import { loadSummary, Results } from "./EvidencePage";
import { publicUrl, sourceUrl, validationSourcePath } from "./model";
import type { NormalisedEvidenceSummary } from "./types";

const NO_BUILDINGS = new Map<number, never>();

interface Loaded {
  index: DataIndex;
  info: SessionInfo;
  manifest: SiteManifest;
  event: Event;
  view: SessionView;
  methods: { name: string; result: MethodResult }[];
}

async function loadEvidence(sessionId: string, others: string[]): Promise<Loaded> {
  const [index, info, text] = await Promise.all([
    dataSource.index(),
    dataSource.session(sessionId),
    dataSource.eventsText(sessionId),
  ]);
  const [manifest, event] = await Promise.all([
    dataSource.manifest(info.site_id),
    dataSource.event(info.site_id, info.brief.event_id),
  ]);
  const view = reduceAll(parseEventsJsonl(text));
  const methods = await Promise.all(
    [sessionId, ...others].map(async (id) => {
      const result = await loadMethodResult(dataSource, id);
      return { name: methodLabel(result.info.arm.arm_id), result };
    }),
  );
  return { index, info, manifest, event, view, methods };
}

/**
 * Chapter 5, evidence (J14): the plan view of the simulated maximum extent
 * against the recorded outline, and plain-question cards whose numbers come
 * from the data tree and link to their sources. Benchmarks not yet generated
 * show the calm pending state.
 */
export function EvidenceChapter({ sessionId, raceWith }: { sessionId: string; raceWith?: string | null }) {
  const stage = useStage();
  const [state, setState] = useState<{ key: string; data: Loaded | null; error: string | null } | null>(null);
  const key = `${sessionId}/${raceWith ?? ""}`;
  useEffect(() => {
    let cancelled = false;
    loadEvidence(sessionId, raceWith ? [raceWith] : [])
      .then((data) => !cancelled && setState({ key, data, error: null }))
      .catch((error: unknown) =>
        !cancelled && setState({ key, data: null, error: error instanceof Error ? error.message : String(error) }),
      );
    return () => {
      cancelled = true;
    };
  }, [key, sessionId, raceWith]);
  const loaded = state?.key === key ? state : null;
  const data = loaded?.data ?? null;

  const [summary, setSummary] = useState<{ value: NormalisedEvidenceSummary | null; failed: boolean } | null>(null);
  const [tablesOpen, setTablesOpen] = useState(false);
  const base = import.meta.env.BASE_URL;
  useEffect(() => {
    const controller = new AbortController();
    loadSummary(publicUrl(base, "evidence/summary.json"), controller.signal)
      .then((value) => setSummary({ value, failed: false }))
      .catch(() => !controller.signal.aborted && setSummary({ value: null, failed: true }));
    return () => controller.abort();
  }, [base]);

  const random = useRandomComparison(data?.info ?? null);

  // Simulated maximum extent: the do-nothing full-window run when verified, else the screening one.
  const extentRun = data === null ? null : (data.view.runs["v-b-nothing"] ?? data.view.runs["b-nothing"] ?? null);
  const depth = useMaxDepth(sessionId, extentRun);
  const hasOutline = data !== null && data.manifest.validation_events.includes(data.event.event_id);

  // Tilt-to-plan: from the race's oblique pose to straight down.
  useEffect(() => {
    if (stage === null) return;
    stage.setCompare(null);
    stage.setDim(0);
    void stage.flyTo("plan", prefersReducedMotion() ? 0 : 1800);
  }, [stage]);
  useEffect(() => {
    if (stage === null) return;
    stage.setOutline(hasOutline);
    const layer: StageLayer = { depth, ghost: false, buildings: NO_BUILDINGS, lines: [] };
    stage.setLayer(layer);
  }, [stage, depth, hasOutline]);

  const site = data?.index.sites.find((s) => s.site_id === data.info.site_id) ?? null;
  const eventLabel = data?.event.label ?? "the recorded flood";
  const screenH = data ? windowHours(data.event.screen_window) : null;
  const fullH = data ? windowHours(data.event.full_window) : null;
  const pair = data ? screenVsFull(data.view) : null;
  const timing = data ? screenTiming(data.view) : null;
  const methods = data ? [...data.methods] : [];
  if (random !== null) methods.push({ name: "Random search", result: random });
  const gaugeXy = data?.manifest.gauge.xy as readonly number[] | undefined;
  const gauge = useMemo<XY | null>(
    () => (gaugeXy && gaugeXy.length >= 2 ? [Number(gaugeXy[0]), Number(gaugeXy[1])] : null),
    [gaugeXy],
  );
  const benchmarksReady = summary?.value != null;

  return (
    <ChapterFrame>
      {/* Scrim: the plan view's water is pale blue under the left copy. */}
      <div className="pointer-events-none fixed inset-y-0 left-0 w-[760px] bg-gradient-to-r from-abyss/85 via-abyss/55 to-transparent" />
      <section className="pointer-events-auto absolute top-0 left-12 w-[440px] animate-condense [text-shadow:0_1px_12px_rgb(4_18_26/0.7)]">
        <p className="label text-mist">Chapter 5 · Evidence</p>
        <h1 className="mt-3 font-display text-chapter text-paper">Can you trust it?</h1>
        <p className="mt-4 text-lead text-paper">
          Seen from above: the simulated flood (blue) against the extent recorded in {eventLabel}
          {hasOutline ? " (white dashed)" : ""}. Every number on the right opens its source.
        </p>
        <ul className="mt-5 space-y-2 text-ui text-paper">
          <li className="flex items-center gap-3">
            <span className="inline-block h-2.5 w-7 rounded-sm bg-gradient-to-r from-water-0 to-water-2" />
            Simulated maximum extent{extentRun?.run_id === "v-b-nothing" && fullH !== null ? `, ${fullH} h, no defences` : ", no defences"}
          </li>
          {hasOutline && (
            <li className="flex items-center gap-3">
              <span className="inline-block w-7 border-t-2 border-dashed border-outline" />
              Recorded outline, {eventLabel}
            </li>
          )}
        </ul>
        {loaded?.error && (
          <p role="alert" className="mt-4 text-ui text-flooded">
            Could not load the evidence data. {loaded.error}
          </p>
        )}
      </section>

      {data !== null && gauge !== null && (
        <Anchored stage={stage} xy={gauge} offset={[-300, 72]}>
          <div className="glass-dense max-w-[300px] rounded-[14px] px-4 py-3 text-ui">
            <p className="font-semibold text-paper">
              {data.manifest.gauge.name} gauge, station {data.manifest.gauge.station_id}
            </p>
            <p className="text-mist">Recorded inflow and level that drive the replay</p>
          </div>
        </Anchored>
      )}

      <aside className="pointer-events-auto absolute top-0 right-12 bottom-0 flex w-[600px] flex-col gap-2 overflow-y-auto pb-2">
        {data === null && !loaded?.error && <Card question="Loading the evidence…" figure="—" />}

        {data !== null && site !== null && site.csi !== null && hasOutline && (
          <Card
            question={`Does the simulator reproduce ${eventLabel}?`}
            figure={`CSI ${site.csi.toFixed(2)}`}
            sentence="Overlap of simulated and recorded extent. A flat plane at the gauge level scores similarly, so this confirms terrain and levels, not hydraulic skill."
            sources={[
              ["site index", `${dataSource.mode === "live" ? "/api/data" : "./replays"}/index.json`],
              [`${site.name} validation ↗`, sourceUrl("main", validationSourcePath({ site_id: site.site_id }))],
              [`outline_${data.event.event_id}.geojson ↗`, dataSource.assetUrl(site.site_id, `outline_${data.event.event_id}.geojson`)],
            ]}
          />
        )}

        {data !== null && pair !== null && screenH !== null && fullH !== null && (
          <Card
            question={`Does the ${screenH} h screening run agree with the full ${fullH} h run?`}
            figure={`${fmtScore(pair.screen.metrics!.score)} → ${fmtScore(pair.full.metrics!.score)}`}
            sentence={screenVsFullSentence(pair, screenH, fullH)}
            sources={[
              [`session ${sessionId.slice(0, 8)}`, sessionFileUrl(sessionId, "session.json")],
              ["events.jsonl ↗", sessionFileUrl(sessionId, "events.jsonl")],
            ]}
          />
        )}

        {data !== null && timing !== null && screenH !== null && (
          <Card
            question="How long does one flood take?"
            figure={`${formatSeconds(timing.medianS)} median`}
            sentence={`Per ${screenH} h screening simulation, ${timing.runs} runs in the ${methodLabel(data.info.arm.arm_id)} session.`}
            sources={[["events.jsonl · sim_wall_s ↗", sessionFileUrl(sessionId, "events.jsonl")]]}
          />
        )}

        {data !== null && methods.length > 0 && (
          <Card
            question="What did the AI actually find?"
            figure={foundFigure(methods.map((m) => m.result))}
            sentence={methods
              .map((m) =>
                m.name === "Random search"
                  ? `Random search, a different method: ${m.result.feasible} of ${m.result.simulated}${m.result.bestProtected === null ? ", none feasible" : `, best protects ${m.result.bestProtected}`}.`
                  : foundClause(m.name, m.result),
              )
              .join(" ")}
            sources={methods.map((m) => [`${m.name} ↗`, sessionFileUrl(m.result.info.session_id, "events.jsonl")] as [string, string])}
          />
        )}

        {summary !== null && (
          <Card
            question="Batch speed, robustness and cost benchmarks"
            figure={summary.failed ? "Unavailable" : benchmarksReady ? "Published" : "Pending"}
            sentence={
              summary.failed
                ? "The benchmark report could not be loaded."
                : benchmarksReady
                  ? "Every table links to its source file in the repository."
                  : "Published here with their source files once the benchmark run completes."
            }
            pending={!benchmarksReady}
            sources={benchmarksReady ? [] : [["bench/results · not yet generated", null]]}
          >
            {benchmarksReady && (
              <button type="button" onClick={() => setTablesOpen(true)} className="mt-3 rounded-full border border-glass-edge px-4 py-1.5 text-ui text-paper hover:border-lumen">
                Open the tables
              </button>
            )}
          </Card>
        )}
      </aside>

      {tablesOpen && summary?.value != null && (
        <div role="dialog" aria-label="Benchmark tables" className="pointer-events-auto fixed inset-y-0 right-0 z-20 w-[min(1100px,90vw)] overflow-y-auto bg-[rgb(4_18_26/0.92)] p-8 backdrop-blur-[16px] animate-condense">
          <button type="button" onClick={() => setTablesOpen(false)} className="mb-4 text-ui text-lumen hover:underline">
            ‹ Back to the evidence
          </button>
          <div className="space-y-5">
            <Results summary={summary.value} base={base} />
          </div>
        </div>
      )}
    </ChapterFrame>
  );
}

function fmtScore(score: number): string {
  return score.toFixed(2).replace("-", "−");
}

function Card({
  question,
  figure,
  sentence,
  sources = [],
  pending = false,
  children,
}: {
  question: string;
  figure: string;
  sentence?: string;
  sources?: [string, string | null][];
  pending?: boolean;
  children?: ReactNode;
}) {
  return (
    <article className="glass-dense shrink-0 px-6 py-3 animate-condense" data-testid="evidence-card">
      <h2 className="text-ui text-paper">{question}</h2>
      <p className={`font-display text-[2.25rem] leading-tight tabular-nums ${pending ? "text-mist" : "text-paper"}`}>{figure}</p>
      {sentence && <p className="mt-1 text-ui text-mist">{sentence}</p>}
      {sources.length > 0 && (
        <p className="mt-2 font-mono text-[0.8125rem] text-lumen">
          {sources.map(([label, href], i) => (
            <span key={label}>
              {i > 0 && <span className="text-fog"> · </span>}
              {href === null ? (
                <span className="text-fog">{label}</span>
              ) : (
                <a href={href} target="_blank" rel="noreferrer" className="hover:underline">
                  {label}
                </a>
              )}
            </span>
          ))}
        </p>
      )}
      {children}
    </article>
  );
}

/**
 * Route wrapper: `?a=&b=` (the race pair) when given, else the exported story
 * pair, else the story's search session alone.
 */
export function EvidenceChapterRoute() {
  const [params] = useSearchParams();
  const a = params.get("a");
  const b = params.get("b");
  const [story, setStory] = useState<{ a: string; b: string | null } | null | undefined>(undefined);
  useEffect(() => {
    if (a !== null) return;
    let cancelled = false;
    dataSource
      .index()
      .then((index) => {
        if (cancelled) return;
        const { search, pair } = resolveStory(index);
        setStory(pair ? { a: pair.a, b: pair.b } : search ? { a: search.session_id, b: null } : null);
      })
      .catch(() => !cancelled && setStory(null));
    return () => {
      cancelled = true;
    };
  }, [a]);
  const chosen = a !== null ? { a, b } : story;
  if (chosen === undefined) return null;
  if (chosen === null) {
    return (
      <ChapterFrame>
        <p role="status" className="glass mx-auto mt-24 max-w-lg p-8 text-center font-display text-title text-paper">
          No recorded session to show evidence from.
        </p>
      </ChapterFrame>
    );
  }
  return <EvidenceChapter sessionId={chosen.a} raceWith={chosen.b} />;
}
