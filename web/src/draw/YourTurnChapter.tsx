import { useEffect, useMemo, useReducer, useRef, useState } from "react";

import "./draw.css";
import type { Diagnostic, RunRecord } from "../contracts";
import { dataSource } from "../datasource";
import { ApiError } from "../datasource/shared";
import type { DecodedFrames } from "../datasource/types";
import { useStageInput } from "../stage/layers";
import { useStage } from "../stage/StageProvider";
import type { BuildingState, Stage, StageLine, XY } from "../stage/types";
import { adhocFrames, loadSandboxData, type SandboxData } from "./data";
import { completeLines, draftReducer, emptyDraft, MAX_LINES, type DraftLine } from "./draft";
import { distance, lineLength, nearestVertex, sameXY, snapToCell } from "./geometry";
import { BriefCard, ChapterHeading, DrawPanel, ModeSwitch, StrengthenPanel, type SandboxMode } from "./panels";
import { crestFor, lineProfile, type LineProfile } from "./profile";
import { ReplayExamples } from "./ReplayExamples";
import { buildRunRequest, buildStrengthenRequest, type SandboxLine, type SandboxRaise } from "./request";
import { ResultScene } from "./ResultScene";
import { blockingIssues, diagnosticXY, windowHours, windowLabel } from "./result";
import { focusPose, onScreen, prefersReducedMotion, useStageFrame } from "./stageHooks";
import { DEFAULT_RAISE_M, formatRaise, nearestTemplate, orderTemplates, templateName } from "./templates";

interface SandboxRun {
  n: number;
  mode: SandboxMode;
  /** Drawn lines, for a "draw" run. */
  lines: SandboxLine[];
  /** Selected existing defences and raises, for a "strengthen" run. */
  templates: SandboxRaise[];
  status: "running" | "done" | "error";
  record?: RunRecord;
  frames?: DecodedFrames;
  error?: string;
}

/** Milliseconds, for the elapsed-seconds counter (called from handlers, not render). */
function clock(): number {
  return performance.now();
}

const NEUTRAL: ReadonlyMap<number, BuildingState> = new Map();

type View = { kind: "draw" } | { kind: "result"; n: number };

/** Chapter 2, "Your turn" (WEB §4.7, F-17): raise existing defences or draw a new line, then simulate. */
export function YourTurnChapter({ siteId }: { siteId?: string | null }) {
  const stage = useStage();
  const [data, setData] = useState<SandboxData | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    loadSandboxData(dataSource, controller.signal, siteId ?? null).then(setData, (e: unknown) => {
      if (!controller.signal.aborted) setError(e instanceof Error ? e.message : String(e));
    });
    return () => controller.abort();
  }, [siteId]);

  if (error) {
    return (
      <div className="fixed left-12 top-[120px] glass-dense max-w-md p-6" role="alert">
        <p className="label text-flooded">Couldn't load the sandbox</p>
        <p className="mt-2 text-ui text-mist">{error}</p>
      </div>
    );
  }
  if (!data) {
    return (
      <div className="fixed left-12 top-[120px]">
        <ChapterHeading eyebrow="Chapter 2 · Your turn" title="Try Bewdley's real defence lines." />
        <p className="mt-6 text-ui text-mist" role="status">Loading the November 2000 flood…</p>
      </div>
    );
  }
  return dataSource.mode === "live" && dataSource.runScheme ? (
    <Sandbox stage={stage} data={data} />
  ) : (
    <ReplayExamples stage={stage} data={data} />
  );
}

function lineIssues(
  run: SandboxRun | undefined,
  lines: readonly DraftLine[],
  crests: ReadonlyMap<string, number>,
): { d: Diagnostic; lineId: string | null }[] {
  if (!run?.record || run.mode !== "draw") return [];
  const issues = blockingIssues(run.record);
  const unchanged = (s: SandboxLine) => {
    const now = lines.find((l) => l.id === s.line.id);
    return (
      now !== undefined &&
      now.kind === s.line.kind &&
      crests.get(now.id) === s.crestMAod &&
      now.coords.length === s.line.coords.length &&
      now.coords.every((c, i) => sameXY(c, s.line.coords[i]!))
    );
  };
  return issues.flatMap((d): { d: Diagnostic; lineId: string | null }[] => {
    const own = d.element_index != null ? run.lines[d.element_index] : undefined;
    if (own) return unchanged(own) ? [{ d, lineId: own.line.id }] : [];
    // Scheme-wide (e.g. too many elements): open until any line changes.
    return run.lines.every(unchanged) && run.lines.length === lines.length ? [{ d, lineId: null }] : [];
  });
}

function Sandbox({ stage, data }: { stage: Stage | null; data: SandboxData }) {
  useStageFrame(stage);
  const brief = data.session.brief;
  const templates = useMemo(() => orderTemplates(data.templates, brief), [data, brief]);
  // Strengthen is the default mode when the site has existing EA defences.
  const [mode, setMode] = useState<SandboxMode>(() => (templates.length > 0 ? "strengthen" : "draw"));
  const [selection, setSelection] = useState<Record<string, number>>({});
  const [draft, dispatch] = useReducer(draftReducer, emptyDraft);
  const [runs, setRuns] = useState<SandboxRun[]>([]);
  const [view, setView] = useState<View>({ kind: "draw" });
  const [busy, setBusy] = useState<{ n: number; startedAt: number } | null>(null);
  const [elapsed, setElapsed] = useState(0);
  const [hover, setHover] = useState<{ x: number; y: number; xy: XY | null } | null>(null);
  const [apiError, setApiError] = useState<string | null>(null);
  const down = useRef<{ x: number; y: number } | null>(null);

  const profiles = useMemo(() => {
    const m = new Map<string, LineProfile | null>();
    for (const l of draft.lines) m.set(l.id, l.coords.length >= 2 ? lineProfile(data.grid, data.dem, data.base.hMax, l.coords) : null);
    return m;
  }, [draft.lines, data]);
  const crests = useMemo(() => {
    const m = new Map<string, number>();
    for (const l of draft.lines) {
      const p = profiles.get(l.id);
      if (p) m.set(l.id, crestFor(p.peakMax, l.freeboardM));
    }
    return m;
  }, [draft.lines, profiles]);

  const lastRun = runs.at(-1);
  const issues = lineIssues(lastRun, draft.lines, crests);
  const complete = completeLines(draft);
  const selected = draft.lines.find((l) => l.id === draft.selectedId) ?? null;
  const drawing = view.kind === "draw" && busy === null;
  const editing = drawing && mode === "draw";
  const issueLines = new Set(issues.map((i) => i.lineId));
  const chosen = templates.filter((t) => selection[t.id] !== undefined);
  const chosenRaise = chosen.map((t) => selection[t.id]!);

  // Left clicks add points while drawing, so left-drag doesn't pan (wheel and right-drag still do).
  useEffect(() => {
    useStageInput.setState({ leftPan: !editing });
    return () => useStageInput.setState({ leftPan: true });
  }, [editing]);

  // The stage while making a scheme: where water reached with no defence, the
  // existing defences (strengthen mode) or your lines (draw mode).
  useEffect(() => {
    if (!stage || view.kind !== "draw") return;
    let lines: StageLine[];
    if (mode === "strengthen") {
      lines = templates.map((t) => {
        const on = selection[t.id] !== undefined;
        return { id: `t-${t.id}`, coords: t.coords, style: on ? (busy ? "best" : "defence") : "unsimulated" };
      });
    } else {
      lines = draft.lines
        .filter((l) => l.coords.length >= 1)
        .map((l) => ({
          id: l.id,
          coords: l.coords.length === 1 ? [l.coords[0]!, l.coords[0]!] : l.coords,
          style: busy ? "best" : issueLines.has(l.id) ? "failed" : "draft",
        }));
    }
    stage.setCompare(null);
    // Buildings stay neutral while choosing (J05): status colours belong to a result.
    stage.setLayer({ depth: data.base.hMax, ghost: true, buildings: NEUTRAL, lines });
    stage.setDim(busy ? 0.45 : 0);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- issueLines is derived from issues
  }, [stage, view.kind, mode, draft.lines, selection, templates, busy, data, issues.length]);

  // Seconds since Simulate, while the API works (no invented percentages).
  useEffect(() => {
    if (!busy) return;
    const id = window.setInterval(() => setElapsed((clock() - busy.startedAt) / 1000), 100);
    return () => window.clearInterval(id);
  }, [busy]);

  // Clicks on the terrain: include/remove a defence (strengthen) or add a
  // point (draw). A drag orbits the camera instead.
  useEffect(() => {
    if (!stage || !drawing) return;
    const onCanvas = (e: Event) => e.target instanceof HTMLCanvasElement;
    const ground = (e: MouseEvent) => stage.pickGround(e.clientX, e.clientY);
    const pick = (e: MouseEvent) => {
      const g = ground(e);
      return g ? snapToCell(data.grid, g) : null;
    };
    const pd = (e: PointerEvent) => {
      if (onCanvas(e)) down.current = { x: e.clientX, y: e.clientY };
    };
    const click = (e: MouseEvent) => {
      if (!onCanvas(e) || !down.current) return;
      const moved = Math.hypot(e.clientX - down.current.x, e.clientY - down.current.y) > 5;
      down.current = null;
      if (moved || e.detail > 1) return;
      if (mode === "strengthen") {
        const g = ground(e);
        const hit = g ? nearestTemplate(g, templates) : null;
        if (!hit) return;
        const id = hit.template.id;
        setSelection((s) => {
          const next = { ...s };
          if (next[id] === undefined) next[id] = DEFAULT_RAISE_M;
          else delete next[id];
          return next;
        });
        return;
      }
      const xy = pick(e);
      if (xy) dispatch({ type: "add", xy, kind: selected?.kind ?? "wall" });
    };
    const dbl = (e: MouseEvent) => {
      if (onCanvas(e) && mode === "draw") dispatch({ type: "finish" });
    };
    const move = (e: PointerEvent) => {
      setHover(onCanvas(e) ? { x: e.clientX, y: e.clientY, xy: pick(e) } : null);
    };
    window.addEventListener("pointerdown", pd);
    window.addEventListener("click", click);
    window.addEventListener("dblclick", dbl);
    window.addEventListener("pointermove", move);
    return () => {
      window.removeEventListener("pointerdown", pd);
      window.removeEventListener("click", click);
      window.removeEventListener("dblclick", dbl);
      window.removeEventListener("pointermove", move);
    };
  }, [stage, drawing, mode, data.grid, selected?.kind, templates]);

  useEffect(() => {
    if (!editing) return;
    const key = (e: KeyboardEvent) => {
      const t = e.target;
      if (t instanceof HTMLInputElement || t instanceof HTMLTextAreaElement) return;
      if (e.key === "Backspace" || e.key === "Delete") {
        e.preventDefault();
        dispatch({ type: "removeVertex" });
      } else if (e.key === "Escape") {
        dispatch(draft.activeId ? { type: "cancel" } : { type: "select", lineId: null });
      } else if (e.key === "Enter") dispatch({ type: "finish" });
      else if ((e.ctrlKey || e.metaKey) && e.key === "z") {
        e.preventDefault();
        dispatch({ type: "undo" });
      }
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [editing, draft.activeId]);

  async function simulate() {
    if (!dataSource.runScheme || busy) return;
    const n = runs.length + 1;
    let request;
    let lines: SandboxLine[] = [];
    let raises: SandboxRaise[] = [];
    if (mode === "strengthen") {
      raises = chosen.map((t) => ({ id: t.id, raiseM: selection[t.id]! }));
      if (raises.length === 0) return;
      request = buildStrengthenRequest(brief, raises, data.manifest.areas, n);
    } else {
      dispatch({ type: "finish" });
      lines = complete.map((line) => ({ line, crestMAod: crests.get(line.id)! }));
      if (lines.length === 0) return;
      request = buildRunRequest(brief, lines, n);
    }
    const startedAt = clock();
    setApiError(null);
    setElapsed(0);
    setBusy({ n, startedAt });
    setRuns((r) => [...r, { n, mode, lines, templates: raises, status: "running" }]);
    const finish = (patch: Partial<SandboxRun>) => setRuns((r) => r.map((x) => (x.n === n ? { ...x, ...patch } : x)));
    try {
      const record = await dataSource.runScheme(request);
      const frames = record.simulated ? await adhocFrames(dataSource, record) : undefined;
      finish({ status: "done", record, frames });
      if (record.simulated && record.metrics) setView({ kind: "result", n });
      else if (mode === "strengthen") {
        // Drawn lines show their rejections as cards beside the stage.
        const first = blockingIssues(record)[0];
        setApiError(first ? first.message : "The simulator did not run this scheme.");
      }
    } catch (e) {
      const message = e instanceof ApiError ? e.detail : e instanceof Error ? e.message : String(e);
      finish({ status: "error", error: message });
      setApiError(message);
    } finally {
      setBusy(null);
      stage?.setDim(0);
    }
  }

  const show = (xy: XY) => void stage?.flyTo(focusPose(data.grid, data.dem, xy), prefersReducedMotion() ? 0 : 900);
  const totalLength = complete.reduce((s, l) => s + lineLength(l.coords), 0);
  const segments = complete.reduce((s, l) => s + l.coords.length - 1, 0);
  const viewing = view.kind === "result" ? runs.find((r) => r.n === view.n) : undefined;

  if (view.kind === "result" && viewing?.record && viewing.frames) {
    const strengthen = viewing.mode === "strengthen";
    return (
      <>
        <RunChips runs={runs} current={view.n} onPick={(n) => setView(n ? { kind: "result", n } : { kind: "draw" })} />
        <ResultScene key={viewing.n} stage={stage} data={data} brief={brief} record={viewing.record} frames={viewing.frames}
          eyebrow={`Result · ${data.event.label} · ${windowHours(data.event.screen_window)} around the peak`}
          subject={strengthen ? "This scheme" : "Your line"}
          provenance={strengthen
            ? "existing EA defences raised · chosen in this browser · source user"
            : "your line · drawn in this browser · source user"}
          actions={(openHood) => (
            <>
              {strengthen ? (
                <button type="button" className="rounded-full border border-mist/40 px-4 py-2 text-ui"
                  onClick={() => {
                    setSelection(Object.fromEntries(viewing.templates.map((t) => [t.id, t.raiseM])));
                    setMode("strengthen");
                    setView({ kind: "draw" });
                  }}>
                  Edit defences
                </button>
              ) : (
                <>
                  <button type="button" className="rounded-full border border-mist/40 px-4 py-2 text-ui"
                    onClick={() => {
                      dispatch({ type: "load", lines: viewing.lines.map((s) => s.line) });
                      setMode("draw");
                      setView({ kind: "draw" });
                    }}>
                    Edit line
                  </button>
                  <button type="button" className="rounded-full border border-mist/40 px-4 py-2 text-ui"
                    onClick={() => {
                      dispatch({ type: "load", lines: viewing.lines.map((s) => ({ ...s.line, freeboardM: Math.round((s.line.freeboardM + 0.2) * 10) / 10 })) });
                      setMode("draw");
                      setView({ kind: "draw" });
                    }}>
                    Raise crest 0.2 m
                  </button>
                </>
              )}
              <button type="button" className="text-ui font-semibold text-lumen" onClick={openHood}>Under the hood ›</button>
            </>
          )} />
      </>
    );
  }

  const finished = runs.filter((r) => r.status !== "running").length;
  const isEditing = finished > 0;
  const blocked = mode === "draw" && issues.length > 0;
  const strengthen = mode === "strengthen";
  const hoverHit = strengthen && hover?.xy ? nearestTemplate(hover.xy, templates) : null;
  const canSimulate = strengthen ? chosen.length > 0 : complete.length > 0 && !blocked;
  const raiseText = chosen.length === 0
    ? "No defence selected"
    : `${chosen.length} ${chosen.length === 1 ? "defence" : "defences"} · raised ${
        Math.min(...chosenRaise) === Math.max(...chosenRaise)
          ? formatRaise(chosenRaise[0]!)
          : `${formatRaise(Math.min(...chosenRaise))}–${formatRaise(Math.max(...chosenRaise))}`
      }`;

  return (
    <>
      <div className="pointer-events-none fixed left-12 top-[110px] flex flex-col gap-2.5">
        <ChapterHeading
          eyebrow={`Chapter 2 · Your turn${isEditing ? ` · editing run ${finished + 1}` : ""}`}
          title={
            isEditing
              ? strengthen ? "Change your defences, and try again." : "Change your line, and try again."
              : strengthen
                ? "Try Bewdley's real defence lines."
                : "Draw a line the water can't cross."
          }
          lead={isEditing
            ? undefined
            : strengthen
              ? `Pick the Environment Agency defence lines to put up, then run the ${data.event.label} flood again.`
              : `The pale blue film shows where water reached in ${data.event.label}. Place a wall or embankment, then run the real flood.`}
        />
        <div className="pointer-events-auto"><RunChips runs={runs} current={null} onPick={(n) => n && setView({ kind: "result", n })} /></div>
        <div className={`pointer-events-auto flex max-h-[calc(100vh-390px)] flex-col gap-2 overflow-y-auto pr-1 transition-[filter,opacity] ${busy ? "opacity-40 blur-[3px]" : ""}`}>
          <ModeSwitch mode={mode} onChange={(m) => { setMode(m); setApiError(null); }} disabled={!!busy} />
          {!isEditing && <BriefCard brief={brief} areas={data.manifest.areas} />}
          {strengthen ? (
            <StrengthenPanel templates={templates} areas={data.manifest.areas} selection={selection}
              disabled={!!busy}
              onToggle={(id) =>
                setSelection((s) => {
                  const next = { ...s };
                  if (next[id] === undefined) next[id] = DEFAULT_RAISE_M;
                  else delete next[id];
                  return next;
                })
              }
              onRaise={(id, raiseM) => setSelection((s) => ({ ...s, [id]: raiseM }))} />
          ) : (
            <DrawPanel line={selected} profile={selected ? (profiles.get(selected.id) ?? null) : null}
              crest={selected ? (crests.get(selected.id) ?? null) : null} disabled={!!busy}
              onKind={(kind) => dispatch({ type: "kind", kind })}
              onFreeboard={(value) => dispatch({ type: "freeboard", value })} />
          )}
        </div>
      </div>

      {stage && editing && <Handles stage={stage} data={data} lines={draft.lines} selectedId={draft.selectedId}
        vertex={draft.vertex} dispatch={dispatch} />}
      {stage && drawing && hover?.xy && mode === "strengthen" && (
        <span className="glass-dense pointer-events-none fixed whitespace-nowrap px-3 py-1.5 text-ui"
          style={{ left: hover.x + 16, top: hover.y - 44, borderRadius: 10 }}>
          {hoverHit
            ? `${templateName(hoverHit.template.id, data.manifest.areas)} · click to ${selection[hoverHit.template.id] !== undefined ? "remove" : "include"}`
            : "click a defence line to include it"}
        </span>
      )}
      {stage && drawing && mode === "draw" && hover?.xy && (
        <HoverReadout x={hover.x} y={hover.y} xy={hover.xy} lines={draft.lines} activeId={draft.activeId} />
      )}
      {stage && drawing && issues.map(({ d, lineId }, i) => (
        <IssueCard key={`${d.code}-${i}`} stage={stage} d={d} offset={i} onShow={show}
          onDelete={lineId ? () => dispatch({ type: "deleteLine", lineId }) : undefined} />
      ))}

      {busy && (
        <SimulatingCard data={data} elapsed={elapsed}
          title={strengthen ? "Replaying November 2000 against the raised defences…" : `Replaying ${data.event.label} against your line…`}
          sent={strengthen
            ? `Sent ${chosen.length} existing ${chosen.length === 1 ? "defence" : "defences"}, raised ${Math.min(...chosenRaise) === Math.max(...chosenRaise) ? formatRaise(chosenRaise[0]!) : `${formatRaise(Math.min(...chosenRaise))}–${formatRaise(Math.max(...chosenRaise))}`} above as built, to the simulator`
            : `Sent ${complete.length} ${complete.length === 1 ? "line" : "lines"}, ${Math.round(totalLength)} m, to the simulator`} />
      )}

      {!busy && (
        <div className="pointer-events-auto glass fixed bottom-[72px] left-1/2 flex -translate-x-1/2 items-center gap-5 px-6 py-3" style={{ borderRadius: 999 }}>
          <p className="whitespace-nowrap text-ui">
            {strengthen ? (
              chosen.length === 0 ? <span className="text-mist">{raiseText}</span> : <b>{raiseText}</b>
            ) : complete.length === 0 ? (
              <span className="text-mist">No line yet</span>
            ) : (
              <>
                {complete.length > 1 && <b>{complete.length} lines · </b>}
                <b>{Math.round(totalLength)} m</b> · {segments} {segments === 1 ? "segment" : "segments"}
                {complete.length === 1 ? ` · ${complete[0]!.kind}` : ""}
                {blocked && <span className="text-flooded"> · {issues.length} {issues.length === 1 ? "issue" : "issues"}</span>}
              </>
            )}
          </p>
          <span className="h-6 w-px bg-glass-edge" aria-hidden />
          <p className={`text-ui text-mist ${apiError ? "max-w-[28rem]" : "whitespace-nowrap"}`} role={apiError ? "alert" : undefined}>
            {apiError ? <span className="text-flooded">The simulator refused the run: {apiError}</span>
              : !strengthen && draft.lines.length >= MAX_LINES && !draft.activeId ? `Up to ${MAX_LINES} lines per run`
              : "Checked against the brief after the simulation"}
          </p>
          {strengthen ? (
            <button type="button" className="rounded-full border border-mist/40 px-4 py-2 text-ui disabled:opacity-40"
              disabled={chosen.length === 0} onClick={() => setSelection({})}>Clear</button>
          ) : (
            <>
              <button type="button" className="rounded-full border border-mist/40 px-4 py-2 text-ui disabled:opacity-40"
                disabled={draft.past.length === 0} onClick={() => dispatch({ type: "undo" })}>Undo</button>
              <button type="button" className="rounded-full border border-mist/40 px-4 py-2 text-ui disabled:opacity-40"
                disabled={draft.lines.length === 0} onClick={() => dispatch({ type: "clear" })}>Clear</button>
            </>
          )}
          <button type="button" onClick={() => void simulate()} disabled={!canSimulate || !stage}
            className="whitespace-nowrap rounded-full bg-lumen px-6 py-3 text-ui font-semibold text-abyss shadow-[0_0_32px_rgb(143_243_255/0.35)] disabled:bg-white/10 disabled:text-mist disabled:shadow-none">
            {blocked ? `Fix ${issues.length} ${issues.length === 1 ? "issue" : "issues"} to simulate` : `Simulate ${data.event.label} ▶`}
          </button>
        </div>
      )}
      {!stage && (
        <p className="glass-dense fixed bottom-[150px] left-1/2 -translate-x-1/2 px-4 py-2 text-ui text-mist" role="status">
          The 3D town is loading; choosing defences starts when it appears.
        </p>
      )}
    </>
  );
}

function RunChips({ runs, current, onPick }: { runs: SandboxRun[]; current: number | null; onPick: (n: number | null) => void }) {
  if (runs.length === 0) return null;
  return (
    <div className={`flex flex-wrap gap-2 ${current !== null ? "pointer-events-auto fixed left-12 top-[110px]" : ""}`}>
      {runs.map((r) => {
        const m = r.record?.metrics;
        const text = r.status === "running" ? "simulating…"
          : r.status === "error" ? "refused"
          : m ? `${m.properties_protected} dry · ${m.properties_newly_flooded} newly flooded · ${m.feasible ? "✓" : "✕"}`
          : "not simulated";
        return (
          <button key={r.n} type="button" disabled={!m} aria-current={current === r.n}
            onClick={() => onPick(r.n)}
            className={`glass-dense px-3 py-1.5 text-ui ${current === r.n ? "outline outline-1 outline-lumen" : ""}`}
            style={{ borderRadius: 10 }}>
            Run {r.n} · {text}
          </button>
        );
      })}
      {current !== null && (
        <button type="button" onClick={() => onPick(null)} className="glass-dense px-3 py-1.5 text-ui text-lumen" style={{ borderRadius: 10 }}>
          Run {runs.length + 1} · draft
        </button>
      )}
    </div>
  );
}

function Handles({
  stage,
  data,
  lines,
  selectedId,
  vertex,
  dispatch,
}: {
  stage: Stage;
  data: SandboxData;
  lines: DraftLine[];
  selectedId: string | null;
  vertex: number | null;
  dispatch: React.Dispatch<Parameters<typeof draftReducer>[1]>;
}) {
  return (
    <>
      {lines.flatMap((l) =>
        l.coords.map((c, i) => {
          const p = stage.project(c);
          if (!onScreen(p, 0)) return null;
          const end = i === 0 || i === l.coords.length - 1;
          const sel = l.id === selectedId && vertex === i;
          return (
            <button key={`${l.id}-${i}`} type="button"
              aria-label={`Point ${i + 1} of line ${l.id.slice(1)}; drag to move, Backspace removes`}
              className={`fixed -translate-x-1/2 -translate-y-1/2 cursor-grab touch-none rounded-full border-2 ${sel ? "border-lumen bg-lumen/40" : "border-defence bg-abyss/80"} ${end ? "h-5 w-5" : "h-3.5 w-3.5"}`}
              style={{ left: p.x, top: p.y }}
              onClick={(e) => e.stopPropagation()}
              onFocus={() => dispatch({ type: "select", lineId: l.id, vertex: i })}
              onPointerDown={(e) => {
                e.stopPropagation();
                e.currentTarget.setPointerCapture(e.pointerId);
                dispatch({ type: "select", lineId: l.id, vertex: i });
              }}
              onPointerMove={(e) => {
                if (!e.currentTarget.hasPointerCapture(e.pointerId)) return;
                const g = stage.pickGround(e.clientX, e.clientY);
                const xy = g && snapToCell(data.grid, g);
                if (xy && !sameXY(xy, c)) dispatch({ type: "move", lineId: l.id, index: i, xy, commit: false });
              }}
              onPointerUp={(e) => {
                if (!e.currentTarget.hasPointerCapture(e.pointerId)) return;
                e.currentTarget.releasePointerCapture(e.pointerId);
                dispatch({ type: "move", lineId: l.id, index: i, xy: c, commit: true });
              }} />
          );
        }),
      )}
    </>
  );
}

function HoverReadout({ x, y, xy, lines, activeId }: { x: number; y: number; xy: XY; lines: DraftLine[]; activeId: string | null }) {
  const active = lines.find((l) => l.id === activeId);
  const last = active?.coords.at(-1);
  const near = lines.some((l) => nearestVertex(l.coords, xy, 1) >= 0);
  const text = last ? `+${Math.round(distance(last, xy))} m · click to place` : near ? "drag a point to move it" : "click to start a line";
  return (
    <span className="glass-dense pointer-events-none fixed px-3 py-1.5 text-ui" style={{ left: x + 16, top: y - 44, borderRadius: 10 }}>
      {text}
    </span>
  );
}

function IssueCard({
  stage,
  d,
  offset,
  onShow,
  onDelete,
}: {
  stage: Stage;
  d: Diagnostic;
  offset: number;
  onShow: (xy: XY) => void;
  onDelete?: () => void;
}) {
  const xy = diagnosticXY(d);
  const p = xy ? stage.project(xy) : null;
  const placed = p && onScreen(p);
  // Stacked to the right of the stage centre so several issues never overlap.
  const left = placed ? Math.max(460, p.x + 40) : window.innerWidth - 440;
  return (
    <div role="alert" className="pointer-events-auto glass-dense fixed w-[24rem] px-5 py-4 text-ui"
      style={{ left, top: 140 + offset * 190, borderRadius: "var(--radius-lens)" }}>
      <p className="font-semibold text-flooded">✕ This line can't be simulated</p>
      <p className="mt-1 text-paper">{d.message}</p>
      <p className="mt-1 text-mist">Move it, change its crest, or delete it.</p>
      <div className="mt-3 flex gap-2">
        {xy && (
          <button type="button" className="rounded-full border border-mist/40 px-3 py-1.5" onClick={() => onShow(xy)}>
            {d.code === "crosses_building" ? "Show buildings" : "Show"}
          </button>
        )}
        {onDelete && (
          <button type="button" className="rounded-full border border-mist/40 px-3 py-1.5" onClick={onDelete}>Delete line</button>
        )}
      </div>
    </div>
  );
}

function SimulatingCard({ data, elapsed, title, sent }: { data: SandboxData; elapsed: number; title: string; sent: string }) {
  const w = data.event.screen_window;
  return (
    <section role="status" aria-live="polite" className="pointer-events-auto glass-dense fixed left-[440px] top-[560px] w-[37rem] animate-condense p-8">
      <p className="label text-defence">Simulating</p>
      <h2 className="mt-3 font-display text-[3.25rem] leading-[1.05]">{title}</h2>
      <div className="relative mt-6 h-1.5 overflow-hidden rounded-full bg-white/10" aria-hidden>
        <div className="absolute inset-y-0 w-1/3 rounded-full bg-defence motion-safe:animate-[sweep_1200ms_linear_infinite]" />
      </div>
      <p className="mt-2 flex justify-between text-ui text-mist">
        <span>{windowHours(w)} around the peak · {windowLabel(data.event, w)}</span>
        <span className="font-mono text-paper">{elapsed.toFixed(1)} s</span>
      </p>
      <ul className="mt-5 space-y-1.5 text-ui">
        <li><span className="text-kept">✓</span> {sent}</li>
        <li><span className="text-defence">●</span> Fitting it to the terrain, running the flood on the C++ engine and checking every building against do nothing</li>
      </ul>
      <p className="mt-4 text-label text-mist">Runs on this machine; the result appears as soon as the simulator answers.</p>
    </section>
  );
}
