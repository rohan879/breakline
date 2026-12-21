import type { ReactNode } from "react";

import type { Brief, Diagnostic, RunMetrics } from "../contracts";
import type { Stage, XY } from "../stage/types";
import { briefFailures, costBand, diagnosticXY, verdictLines, type Cluster } from "./result";
import { onScreen } from "./stageHooks";

export function Verdict({
  eyebrow,
  metrics,
  sentence,
  brief,
  children,
}: {
  eyebrow: string;
  metrics: RunMetrics;
  sentence: string;
  brief: Brief;
  children?: ReactNode;
}) {
  const lines = verdictLines(metrics);
  const failures = briefFailures(metrics, brief);
  const { cost, band } = costBand(metrics.cost_gbp);
  return (
    <section aria-label="Result" className="glass-dense w-[34rem] animate-morph p-7">
      <p className="label text-mist">{eyebrow}</p>
      <h2 className="mt-3 font-display text-verdict" aria-live="polite">
        <span className={`block ${metrics.properties_protected > 0 ? "text-kept" : "text-paper"}`}>{lines.dry}</span>
        <span className={`block text-[3rem] leading-tight ${metrics.properties_newly_flooded > 0 ? "text-newly" : "text-mist"}`}>{lines.instead}</span>
      </h2>
      <p className="mt-4 text-lead text-paper">{sentence}</p>
      <p className="mt-5 flex flex-wrap gap-2 text-ui">
        {failures.length > 0 ? (
          <span className="rounded-full border border-flooded/60 px-3 py-1 text-flooded">
            ✕ Fails your brief · {failures.join(" · ")}
          </span>
        ) : (
          <span className="rounded-full border border-kept/60 px-3 py-1 text-kept">✓ Meets your brief</span>
        )}
      </p>
      <p className="mt-3 text-ui">
        <span className="rounded-full bg-white/5 px-3 py-1" title={`Screening estimate ±50%: ${band}`}>
          <span className="font-semibold">{cost}</span> <span className="text-mist">screening ±50% ({band})</span>
        </span>
      </p>
      {children && <div className="mt-6 flex flex-wrap items-center gap-3">{children}</div>}
    </section>
  );
}

/** A glass lens anchored to a point on the terrain by a thin leader. */
function Lens({
  stage,
  xy,
  dx,
  dy,
  tone,
  title,
  body,
}: {
  stage: Stage;
  xy: XY;
  dx: number;
  dy: number;
  tone: "kept" | "newly" | "defence" | "flooded";
  title: string;
  body: string;
}) {
  const p = stage.project(xy);
  if (!onScreen(p, 0)) return null;
  const color = `var(--color-${tone})`;
  // Lean away from the verdict glass on the left; keep the box on screen.
  const W = window.innerWidth;
  const right = p.x + Math.abs(dx) < W - 340 && (p.x < W * 0.55 || p.x - Math.abs(dx) < 640);
  dx = right ? Math.abs(dx) : -Math.abs(dx);
  const bx = right ? Math.max(p.x + dx, 640) : Math.max(p.x + dx, 980);
  // Stay clear of the compare labels above and the timeline below.
  const by = Math.min(Math.max(p.y + dy, 250), window.innerHeight - 220);
  return (
    <>
      <svg className="pointer-events-none fixed inset-0 h-full w-full" aria-hidden>
        <line x1={p.x} y1={p.y} x2={bx} y2={by} stroke={color} strokeWidth={1.5} />
        <circle cx={p.x} cy={p.y} r={6} fill="none" stroke={color} strokeWidth={1.5} />
      </svg>
      <div className="glass-dense fixed max-w-[20rem] animate-condense px-4 py-3 text-ui"
        style={{ left: bx, top: by, transform: `translate(${dx < 0 ? "-100%" : "0"}, -50%)`, borderRadius: "var(--radius-lens)" }}>
        <p className="font-semibold" style={{ color }}>{title}</p>
        <p className="text-mist">{body}</p>
      </div>
    </>
  );
}

export interface OffscreenChip {
  key: string;
  text: string;
  tone: "kept" | "newly";
  xy: XY;
}

/** Anchored callouts for kept and newly flooded clusters and pinned diagnostics. */
export function Callouts({
  stage,
  kept,
  newly,
  keptProperties,
  keptBuildings,
  keptAreaNames,
  diagnostics,
  onShow,
}: {
  stage: Stage;
  kept: Cluster[];
  newly: Cluster[];
  keptProperties: number;
  keptBuildings: number;
  keptAreaNames: string;
  diagnostics: Diagnostic[];
  onShow: (xy: XY) => void;
}) {
  const chips: (OffscreenChip & { above: boolean })[] = [];
  const lenses: ReactNode[] = [];
  const place = (c: Cluster, i: number, tone: "kept" | "newly", lens: () => ReactNode, chip: string) => {
    const p = stage.project(c.centroid);
    if (onScreen(p)) lenses.push(lens());
    else chips.push({ key: `${tone}-${i}`, text: chip, tone, xy: c.centroid, above: p.y < window.innerHeight / 2 });
  };
  kept.forEach((c, i) =>
    place(c, i, "kept", () => (
      i === 0 ? (
        <Lens key={`k${i}`} stage={stage} xy={c.centroid} dx={-260} dy={-110} tone="kept"
          title={`✓ ${keptProperties} ${keptProperties === 1 ? "property stays" : "properties stay"} dry`}
          body={`${keptBuildings} ${keptBuildings === 1 ? "building" : "buildings"}${keptAreaNames ? ` · ${keptAreaNames}` : ""}`} />
      ) : null
    ), `${c.units} more ${c.units === 1 ? "property stays" : "properties stay"} dry off screen`),
  );
  newly.forEach((c, i) =>
    place(c, i, "newly", () => (
      <Lens key={`n${i}`} stage={stage} xy={c.centroid} dx={i % 2 ? -200 : 160} dy={i % 2 ? -60 : 120} tone="newly"
        title="+ Newly flooded"
        body={`${c.units} ${c.units === 1 ? "property" : "properties"} in ${c.ids.length} ${c.ids.length === 1 ? "building" : "buildings"} · ${i + 1} of ${newly.length} ${newly.length === 1 ? "place" : "places"}`} />
    ), `${c.ids.length} more newly flooded ${c.ids.length === 1 ? "building" : "buildings"} off screen`),
  );
  diagnostics.slice(0, 3).forEach((d, i) => {
    const xy = diagnosticXY(d)!;
    const [title, ...rest] = d.message.split(": ");
    if (d.severity === "critical") {
      lenses.push(
        <Lens key={`d${i}`} stage={stage} xy={xy} dx={-180} dy={-170 + i * 40} tone={d.code === "transfers_flooding" ? "newly" : "defence"}
          title={rest.length ? title! : d.message} body={rest.join(": ")} />,
      );
    }
  });
  return (
    <>
      {lenses}
      {chips.map((c, i) => (
        <div key={c.key} className="glass-dense fixed left-1/2 flex -translate-x-1/2 items-center gap-2 px-4 py-1.5 text-ui"
          style={{ top: c.above ? 230 + i * 44 : undefined, bottom: c.above ? undefined : 170 + i * 44, borderRadius: "var(--radius-lens)" }}>
          <span className={c.tone === "kept" ? "text-kept" : "text-newly"}>{c.above ? "↑" : "↓"} {c.text}</span>
          <button type="button" className="text-lumen hover:underline" onClick={() => onShow(c.xy)}>Show</button>
        </div>
      ))}
    </>
  );
}

/** Warning pins at their locations; the message on hover or focus. */
export function DiagnosticPins({ stage, diagnostics }: { stage: Stage; diagnostics: Diagnostic[] }) {
  return (
    <>
      {diagnostics.filter((d) => d.severity === "warning").map((d, i) => {
        const p = stage.project(diagnosticXY(d)!);
        if (!onScreen(p, 0)) return null;
        return (
          <button key={`${d.code}-${i}`} type="button" title={d.message} aria-label={d.message}
            className="group fixed h-4 w-4 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-defence bg-abyss/70"
            style={{ left: p.x, top: p.y }}>
            <span className="glass-dense pointer-events-none absolute left-5 top-1/2 hidden w-64 -translate-y-1/2 px-3 py-2 text-left text-label font-normal text-paper group-hover:block group-focus:block"
              style={{ borderRadius: "var(--radius-lens)" }}>
              {d.message}
            </span>
          </button>
        );
      })}
    </>
  );
}

export function Timeline({
  frameTimes,
  index,
  playing,
  label,
  startLabel,
  endLabel,
  onIndex,
  onPlay,
}: {
  frameTimes: readonly number[];
  index: number;
  playing: boolean;
  label: string;
  startLabel: string;
  endLabel: string;
  onIndex: (i: number) => void;
  onPlay: () => void;
}) {
  return (
    <div className="glass fixed bottom-[72px] left-[640px] right-12 flex items-center gap-6 px-5 py-3">
      <button type="button" onClick={onPlay} aria-label={playing ? "Pause" : "Play"}
        className="grid h-11 w-11 place-items-center rounded-full bg-lumen text-abyss">
        {playing ? "❚❚" : "▶"}
      </button>
      <span className="min-w-[8rem] font-display text-[2rem] leading-none">{label}</span>
      <div className="flex flex-1 flex-col">
        <span className="flex justify-between text-label text-mist"><span>{startLabel}</span><span>{endLabel}</span></span>
        <input type="range" min={0} max={frameTimes.length - 1} step={1} value={index} aria-label="Flood time"
          onChange={(e) => onIndex(Number(e.target.value))} className="w-full accent-lumen" />
      </div>
      <span className="text-ui text-mist">Same window, same clock on both sides</span>
    </div>
  );
}

export function CompareLabels({
  splitPx,
  withLabel,
  withCount,
  withoutCount,
  holding,
  onHold,
  top,
}: {
  splitPx: number;
  withLabel: string;
  withCount: number;
  withoutCount: number;
  holding: boolean;
  onHold: (on: boolean) => void;
  top: number;
}) {
  return (
    <>
      {!holding && (
        <span className="glass-dense fixed -translate-x-[calc(100%+12px)] whitespace-nowrap px-3 py-1.5 text-ui"
          style={{ top, left: splitPx, borderRadius: "var(--radius-lens)" }}>
          {withLabel} · <b>{withCount}</b> flooded
        </span>
      )}
      <span className="glass-dense fixed whitespace-nowrap px-3 py-1.5 text-ui"
        style={{ top, left: holding ? "50%" : splitPx + 12, borderRadius: "var(--radius-lens)" }}>
        Without · <b>{withoutCount}</b> flooded
      </span>
      <button type="button" aria-pressed={holding}
        onPointerDown={() => onHold(true)} onPointerUp={() => onHold(false)} onPointerLeave={() => holding && onHold(false)}
        onKeyDown={(e) => e.key === " " && onHold(true)} onKeyUp={(e) => e.key === " " && onHold(false)}
        className="glass-dense fixed flex -translate-x-1/2 items-center gap-2 whitespace-nowrap px-4 py-2 text-ui"
        style={{ top: top + 50, left: holding ? "50%" : splitPx, borderRadius: 999 }}>
        <span aria-hidden className="h-3 w-3 rounded-full" style={{ background: "linear-gradient(90deg, var(--color-kept) 50%, var(--color-flooded) 50%)" }} />
        Hold to see without <kbd className="rounded border border-mist/40 px-1 font-mono text-label">W</kbd>
      </button>
    </>
  );
}

export function SwipeHandle({ splitPx, onSplit }: { splitPx: number; onSplit: (px: number) => void }) {
  return (
    <>
      <div className="pointer-events-none fixed inset-y-0 w-px bg-paper/90" style={{ left: splitPx }} aria-hidden />
      <button type="button" aria-label="Drag to compare with and without your line (arrow keys move it)"
        className="pointer-events-auto fixed top-[66%] grid h-11 w-11 -translate-x-1/2 place-items-center rounded-full bg-paper text-abyss shadow-lg"
        style={{ left: splitPx }}
        onPointerDown={(e) => {
          e.currentTarget.setPointerCapture(e.pointerId);
        }}
        onPointerMove={(e) => {
          if (e.currentTarget.hasPointerCapture(e.pointerId)) onSplit(e.clientX);
        }}
        onKeyDown={(e) => {
          if (e.key === "ArrowLeft") onSplit(splitPx - 40);
          if (e.key === "ArrowRight") onSplit(splitPx + 40);
        }}>
        ⇆
      </button>
    </>
  );
}
