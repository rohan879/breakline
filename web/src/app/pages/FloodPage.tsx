import { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";

import type { DecodedFrames } from "../../datasource/types";
import { blendDepths, DEFAULT_DEPTH_STEP_M, frameBlend } from "../../hero3d/water";
import { RIVER_LAYER, useBuildingFacts, useStageSite } from "../../stage/layers";
import type { SiteData } from "../../stage/site";
import { useStage } from "../../stage/StageProvider";
import type { BuildingState, XY } from "../../stage/types";
import {
  eventDate,
  firstReached,
  fmtDay,
  fmtDayYear,
  fmtTime,
  loadFloodStory,
  loadStoryFrames,
  milestones,
  reachedBy,
  type FloodStory,
  type ReachedBuilding,
} from "../floodStory";
import { useAsync, useSiteInfo, useSiteStore } from "../siteData";
import { BTN_PRIMARY, EmptyState } from "../ui";
import { FloodTimeline } from "./FloodTimeline";

/** Whole window plays in this many seconds. */
const PLAY_S = 24;
const WATER_HZ = 30;

function reducedMotion(): boolean {
  return window.matchMedia?.("(prefers-reduced-motion: reduce)").matches === true;
}

/** J03/J04: the do-nothing flood replayed on the stage. */
export function FloodPage() {
  const siteId = useSiteStore((s) => s.siteId);
  const story = useAsync(siteId && `flood:${siteId}`, () => loadFloodStory(siteId!));
  const site = useStageSite((s) => s.site);
  const [attempt, setAttempt] = useState(0);
  const frames = useAsync(
    story.kind === "ready" && story.value ? `frames:${story.value.session.session_id}:${attempt}` : null,
    () => loadStoryFrames((story as { value: FloodStory }).value),
  );

  if (story.kind === "error") {
    return (
      <EmptyState title="The flood didn't load" actions={[{ to: "/sites", label: "Choose a site" }]}>
        <code className="font-mono text-label text-lumen">{story.message}</code>
      </EmptyState>
    );
  }
  if (story.kind === "ready" && story.value === null) {
    return (
      <EmptyState title="No recorded flood here yet" actions={[{ to: "/sites", label: "Choose another site" }]}>
        This site has no recorded do-nothing run to replay.
      </EmptyState>
    );
  }
  if (story.kind !== "ready" || story.value === null || site === null || site.manifest.site_id !== story.value.manifest.site_id) {
    return null;
  }
  return (
    <FloodChapter
      key={story.value.session.session_id}
      story={story.value}
      site={site}
      frames={frames.kind === "ready" ? frames.value : null}
      framesError={frames.kind === "error" ? frames.message : null}
      retry={() => setAttempt((n) => n + 1)}
    />
  );
}

function FloodChapter({
  story,
  site,
  frames,
  framesError,
  retry,
}: {
  story: FloodStory;
  site: SiteData;
  frames: DecodedFrames | null;
  framesError: string | null;
  retry: () => void;
}) {
  const stage = useStage();
  const { run, event, manifest } = story;
  const window = run.window === "full" ? event.full_window : event.screen_window;
  const times = useMemo(() => frames?.header.frame_times_s ?? [], [frames]);
  const end = times[times.length - 1] ?? window.end_s - window.start_s;
  const peakS = (Date.parse(event.peak_utc) - Date.parse(event.start_utc)) / 1000 - window.start_s;
  const climaxS = Math.min(Math.max(peakS, 0), end);

  const [t, setT] = useState(0);
  const [playing, setPlaying] = useState(true);
  const tRef = useRef(0);
  useEffect(() => {
    tRef.current = t;
  }, [t]);

  const reached: ReachedBuilding[] = useMemo(
    () => (frames ? firstReached(site.buildings, run.flooded_buildings ?? [], frames.frames, times) : []),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [frames, site, run],
  );
  const marks = useMemo(() => milestones(reached), [reached]);
  const floodedHomes = run.metrics?.properties_flooded ?? null;
  const floodedBuildings = (run.flooded_buildings ?? []).filter((id) => (site.buildings[id]?.units ?? 0) > 0).length;
  const now = reachedBy(reached, t);
  const atClimax = frames !== null && t >= climaxS;
  const date = (s: number) => eventDate(event, window.start_s + s);
  const showOutline = atClimax && site.outline !== null && run.event_id === manifest.default_event;

  // Playback clock.
  useEffect(() => {
    if (!playing || frames === null) return;
    let raf = 0;
    let last = performance.now();
    const step = reducedMotion();
    let acc = 0;
    const tick = (now: number) => {
      const dt = (now - last) / 1000;
      last = now;
      let next: number;
      if (step) {
        // Reduced motion: frame steps on Play, two per second.
        acc += dt;
        if (acc < 0.5) {
          raf = requestAnimationFrame(tick);
          return;
        }
        acc = 0;
        next = times.find((x) => x > tRef.current) ?? end;
      } else {
        next = tRef.current + (dt * end) / PLAY_S;
      }
      if (next >= end) {
        setT(end);
        setPlaying(false);
        return;
      }
      setT(next);
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [playing, frames, end, times]);

  // Water and buildings on the stage, at most 30 times a second.
  const buffers = useMemo(() => {
    const n = manifest.grid.rows * manifest.grid.cols;
    return [new Float32Array(n), new Float32Array(n)] as const;
  }, [manifest]);
  const flip = useRef(0);
  const lastPush = useRef(0);
  useEffect(() => {
    if (stage === null) return;
    const nowMs = performance.now();
    if (playing && nowMs - lastPush.current < 1000 / WATER_HZ) return;
    lastPush.current = nowMs;
    let depth: Float32Array | null = null;
    if (frames !== null) {
      const b = frameBlend(times, t);
      flip.current ^= 1;
      depth = blendDepths(
        frames.frames[b.i0]!,
        frames.frames[b.i1]!,
        reducedMotion() ? 0 : b.a,
        frames.header.depth_step_m ?? DEFAULT_DEPTH_STEP_M,
        buffers[flip.current]!,
      );
    }
    const buildings = new Map<number, BuildingState>();
    for (const r of reached) if (r.firstS !== null && r.firstS <= t) buildings.set(r.id, "flooded");
    stage.setLayer({ depth, buildings, lines: [] });
  }, [stage, t, frames, reached, buffers, playing, times]);

  useEffect(() => {
    stage?.setOutline(showOutline);
  }, [stage, showOutline]);

  // Leave the river in its channel for the next chapter.
  useEffect(
    () => () => {
      stage?.setLayer(RIVER_LAYER);
      stage?.setOutline(false);
    },
    [stage],
  );

  // Lens facts: when water first reached each building, and its peak depth.
  const setFacts = useBuildingFacts((s) => s.setFacts);
  useEffect(() => {
    if (frames === null) return;
    const first = new Map(reached.map((r) => [r.id, r.firstS]));
    const stepM = frames.header.depth_step_m ?? DEFAULT_DEPTH_STEP_M;
    setFacts((id) => {
      const b = site.buildings[id];
      let peak = 0;
      for (const c of b?.cells ?? []) peak = Math.max(peak, (frames.max[c] ?? 0) * stepM);
      const f = first.get(id);
      return {
        peakDepthM: b && b.cells.length > 0 ? peak : null,
        firstReached: f == null ? null : `${fmtTime(date(f))} ${fmtDay(date(f))}`,
      };
    });
    return () => setFacts(null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [frames, reached, site, setFacts]);

  // Where the water arrived first: the named area of the first milestone's buildings.
  const first = marks[0];
  const callout = useMemo(() => {
    if (!first) return null;
    const ids = reached.filter((r) => r.firstS !== null && r.firstS <= first.t).map((r) => r.id);
    const byArea = new Map<string, number>();
    for (const id of ids) {
      const a = site.buildings[id]?.areaId;
      if (a) byArea.set(a, (byArea.get(a) ?? 0) + (site.buildings[id]?.units ?? 0));
    }
    const ranked = [...byArea.entries()].sort((a, b) => b[1] - a[1]);
    const top = ranked[0]?.[0] ?? null;
    const names = ranked
      .slice(0, 2)
      .map(([a]) => manifest.areas.find((x) => x.id === a)?.name)
      .filter(Boolean);
    // Anchor on the largest area's buildings so the leader lands on homes, not the river.
    const anchorIds = top === null ? ids : ids.filter((id) => site.buildings[id]?.areaId === top);
    let x = 0;
    let y = 0;
    let n = 0;
    for (const id of anchorIds) {
      for (const p of site.buildings[id]?.polygons[0]?.[0] ?? []) {
        x += p[0];
        y += p[1];
        n++;
      }
    }
    if (n === 0) return null;
    return { at: [x / n, y / n] as XY, title: names.length > 0 ? names.join(" & ") : "First homes reached", t: first.t };
  }, [first, reached, site, manifest]);

  const startDate = date(0);
  const endDate = date(end);
  const dayMonth = new Intl.DateTimeFormat("en-GB", { timeZone: "UTC", day: "numeric", month: "long" });
  const lastReach = reached.every((r) => r.firstS !== null) && reached.length > 0 ? Math.max(...reached.map((r) => r.firstS ?? 0)) : null;
  const leadHours = lastReach !== null && peakS > lastReach ? Math.round((peakS - lastReach) / 3600) : null;

  return (
    <>
      {/* Chapter title (Morph between rising and climax) */}
      <div key={atClimax ? "climax" : "rising"} className="animate-morph pointer-events-none absolute top-[2vh] left-12 max-w-[640px]">
        <p className="label text-mist">Chapter 1 · The flood{atClimax ? " · peak inflow" : ""}</p>
        <h1 className="mt-4 font-display text-chapter">
          {atClimax && floodedHomes !== null ? `${floodedHomes.toLocaleString("en-GB")} properties flood.` : "The river leaves its banks."}
        </h1>
        <p className="mt-5 text-[1.1875rem] leading-[1.47] text-paper/90 [text-shadow:0_1px_12px_rgb(4_18_26/0.7)]">
          {atClimax
            ? `${leadHours !== null ? `Every one of them was reached ${leadHours} hours before the river peaked. ` : ""}${
                showOutline ? `The dashed white line is the flood extent recorded in ${event.label}.` : ""
              }`
            : `The simulator replays the recorded inflow for ${dayMonth.format(startDate)} to ${dayMonth.format(endDate)} ${endDate.getUTCFullYear()}. Buildings turn coral as water reaches them.`}
        </p>
      </div>

      {/* Count card */}
      <aside className="glass animate-condense pointer-events-auto absolute top-[2vh] right-12 w-[420px] px-7 py-6">
        {atClimax ? (
          <>
            <p className="label text-mist">Properties flooded · do nothing</p>
            <p className="mt-3 font-display text-count text-flooded tabular-nums">{floodedHomes ?? "—"}</p>
            <p className="mt-3 text-[1.0625rem]">
              {floodedBuildings} buildings · of {manifest.property_count.toLocaleString("en-GB")} properties in the model
            </p>
            <hr className="my-5 border-glass-edge" />
            <ValidationLine story={story} />
            <Link to="/turn" className={`${BTN_PRIMARY} mt-6`}>
              Your turn: draw a defence <span aria-hidden>→</span>
            </Link>
          </>
        ) : (
          <>
            <p className="label text-mist">Properties reached by water</p>
            {frames === null ? (
              <div className="shimmer mt-4 h-28 w-40 rounded-xl bg-glass-edge" aria-label="Loading the flood frames" />
            ) : (
              <>
                <p className="mt-3 font-display text-count text-flooded tabular-nums">{now.properties}</p>
                <p className="mt-3 text-[1.0625rem]">
                  in {now.buildings} buildings, by {fmtTime(date(t))} {fmtDay(date(t))}
                </p>
              </>
            )}
            {marks.length > 0 && (
              <dl className="mt-5 grid grid-cols-[auto_1fr] gap-x-6 gap-y-1.5 text-ui">
                {marks.map((m, i) => (
                  <div key={m.t} className="contents">
                    <dt className="text-mist">
                      {fmtTime(date(m.t))} {fmtDay(date(m.t)).split(" ")[0]}
                    </dt>
                    <dd className={t >= m.t ? "text-paper" : "text-fog"}>
                      <b className="font-semibold">{m.properties}</b>
                      {i === marks.length - 1 && m.properties === floodedHomes
                        ? ", every property that floods in this event"
                        : " reached"}
                    </dd>
                  </div>
                ))}
              </dl>
            )}
          </>
        )}
      </aside>

      {callout && !atClimax && t >= callout.t && <Callout at={callout.at} title={callout.title} text={`Reached by ${fmtTime(date(callout.t))} ${fmtDay(date(callout.t)).split(" ")[0]}`} />}

      {framesError && (
        <div role="alert" className="glass-dense pointer-events-auto absolute top-[44%] left-12 max-w-xl px-6 py-5">
          <p className="font-semibold text-flooded">✕ The flood frames didn't load</p>
          <p className="mt-1 text-ui text-mist">The counts above come from the logged run; only the moving water is missing.</p>
          <div className="mt-4 flex items-center gap-4">
            <button type="button" onClick={retry} className="rounded-full bg-lumen px-6 py-2 text-ui text-abyss">
              Retry
            </button>
            <code className="font-mono text-label text-lumen">{framesError}</code>
          </div>
        </div>
      )}

      {/* Legend and timeline */}
      <div className="pointer-events-auto absolute right-12 bottom-1 left-12">
        <ul className="mb-3 flex items-center gap-6 text-ui [text-shadow:0_1px_8px_rgb(4_18_26/0.9)]" aria-label="Key">
          <li className="flex items-center gap-2">
            Depth <span className="text-mist">0.05</span>
            <span className="h-1.5 w-24 rounded-full bg-gradient-to-r from-water-0 via-water-2 to-water-3" />
            <span className="text-mist">3 m+</span>
          </li>
          <li className="flex items-center gap-2">
            <span className="size-3.5 rounded-[3px] bg-flooded shadow-[inset_0_0_0_1.5px_rgb(80_20_10/0.6)]" /> Flooded
          </li>
          {site.outline !== null && (
            <li className="flex items-center gap-2">
              <span className="w-5 border-t-2 border-dashed border-outline" /> Recorded outline
            </li>
          )}
        </ul>
        <FloodTimeline
          event={event}
          windowStart={window.start_s}
          end={end}
          t={t}
          frameTimes={times}
          ready={frames !== null}
          playing={playing}
          marks={marks}
          peakS={peakS}
          reachedNow={now.properties}
          onSeek={(s) => {
            setPlaying(false);
            setT(Math.min(Math.max(s, 0), end));
          }}
          onToggle={() => {
            if (!playing && t >= end) setT(0);
            setPlaying((p) => !p);
          }}
          label={`${fmtDayYear(date(t))}`}
        />
      </div>
    </>
  );
}

function ValidationLine({ story }: { story: FloodStory }) {
  const site = useSiteInfo(story.manifest.site_id);
  if (site.kind !== "ready") return null;
  const { summary } = site.value;
  return (
    <p
      className="text-ui leading-relaxed"
      title={summary.csi !== null ? `CSI ${summary.csi.toFixed(2)}: the share of flooded area the simulation and the recorded outline agree on.` : undefined}
    >
      {summary.validated ? (
        <>
          <span className="font-semibold text-kept">✓ Validated</span>
          <span className="text-mist"> · the simulated extent matches the recorded outline · </span>
        </>
      ) : (
        <>
          <span className="font-semibold text-flooded">✕ Not validated</span>
          <span className="text-mist"> · these results describe the simulation only · </span>
        </>
      )}
      <Link to="/evidence" className="text-lumen">
        How we know ↗
      </Link>
    </p>
  );
}

function Callout({ at, title, text }: { at: XY; title: string; text: string }) {
  const stage = useStage();
  const box = useRef<HTMLDivElement>(null);
  const line = useRef<SVGLineElement>(null);
  const dot = useRef<SVGCircleElement>(null);
  useEffect(() => {
    if (!stage) return;
    const place = () => {
      const p = stage.project(at);
      const bx = p.x + 80;
      const by = p.y - 190;
      if (box.current) box.current.style.transform = `translate(${bx}px, ${by}px)`;
      line.current?.setAttribute("x1", String(p.x));
      line.current?.setAttribute("y1", String(p.y));
      line.current?.setAttribute("x2", String(bx));
      line.current?.setAttribute("y2", String(by + 36));
      dot.current?.setAttribute("cx", String(p.x));
      dot.current?.setAttribute("cy", String(p.y));
    };
    place();
    return stage.subscribe(place);
  }, [stage, at]);
  return (
    <div className="animate-condense pointer-events-none fixed inset-0">
      <svg className="absolute inset-0 size-full">
        <line ref={line} stroke="#ff7a5e" strokeWidth="1.5" />
        <circle ref={dot} r="6" fill="none" stroke="#ff7a5e" strokeWidth="1.5" />
      </svg>
      <div ref={box} className="glass-dense absolute top-0 left-0 rounded-[14px] px-4 py-3">
        <p className="font-semibold">{title}</p>
        <p className="text-ui text-paper/85">{text}</p>
      </div>
    </div>
  );
}
