import { useRef, type KeyboardEvent, type PointerEvent } from "react";

import type { Event } from "../../contracts";
import { eventDate, fmtDay, fmtTime } from "../floodStory";

const W = 1180;
const H = 100;
const TOP = 18;
const BOTTOM = 82;

interface Props {
  event: Event;
  /** Window start, event seconds. */
  windowStart: number;
  /** Window length shown (s). */
  end: number;
  t: number;
  frameTimes: readonly number[];
  ready: boolean;
  playing: boolean;
  marks: { t: number; properties: number }[];
  /** Peak inflow time, window seconds. */
  peakS: number;
  reachedNow: number;
  label: string;
  onSeek: (s: number) => void;
  onToggle: () => void;
}

/** Inflow curve over the replay window, with reach milestones, the peak and a scrubbable playhead. */
export function FloodTimeline(p: Props) {
  const svg = useRef<SVGSVGElement>(null);
  const x = (s: number) => (Math.min(Math.max(s, 0), p.end) / p.end) * W;
  const date = (s: number) => eventDate(p.event, p.windowStart + s);

  const { t_s, inflow_m3s } = p.event.series;
  const pts: [number, number][] = [];
  for (let i = 0; i < t_s.length; i++) {
    const s = t_s[i]! - p.windowStart;
    if (s >= 0 && s <= p.end) pts.push([s, inflow_m3s[i]!]);
  }
  const qMax = Math.max(1, ...pts.map(([, q]) => q)) * 1.08;
  const y = (q: number) => BOTTOM - (q / qMax) * (BOTTOM - TOP);
  const line = pts.map(([s, q], i) => `${i === 0 ? "M" : "L"}${x(s).toFixed(1)},${y(q).toFixed(1)}`).join("");
  const area = pts.length > 1 ? `${line}L${x(pts[pts.length - 1]![0])},${BOTTOM}L${x(pts[0]![0])},${BOTTOM}Z` : "";
  const played = pts.filter(([s]) => s <= p.t);
  const playedLine = played.map(([s, q], i) => `${i === 0 ? "M" : "L"}${x(s).toFixed(1)},${y(q).toFixed(1)}`).join("");

  // Midnights inside the window, for day ticks.
  const ticks: number[] = [];
  const start = date(0).getTime();
  const firstMidnight = Math.ceil(start / 86_400_000) * 86_400_000;
  for (let ms = firstMidnight; ms <= start + p.end * 1000; ms += 86_400_000) ticks.push((ms - start) / 1000);
  const peakInWindow = p.peakS >= 0 && p.peakS <= p.end;

  const seekFrom = (e: PointerEvent<SVGSVGElement>) => {
    const r = svg.current?.getBoundingClientRect();
    if (!r) return;
    p.onSeek(((e.clientX - r.left) / r.width) * p.end);
  };
  const onKey = (e: KeyboardEvent<SVGSVGElement>) => {
    const i = p.frameTimes.findIndex((f) => f >= p.t - 1e-6);
    if (e.key === "ArrowRight") p.onSeek(p.frameTimes.find((f) => f > p.t + 1e-6) ?? p.end);
    else if (e.key === "ArrowLeft") p.onSeek([...p.frameTimes].reverse().find((f) => f < p.t - 1e-6) ?? 0);
    else if (e.key === "Home") p.onSeek(0);
    else if (e.key === "End") p.onSeek(p.end);
    else return;
    void i;
    e.preventDefault();
  };

  const now = date(p.t);
  return (
    <div className="glass flex items-center gap-8 rounded-[20px] px-7 py-5">
      <button
        type="button"
        onClick={p.onToggle}
        disabled={!p.ready}
        aria-label={p.playing ? "Pause" : "Play"}
        className="grid size-14 shrink-0 place-items-center rounded-full bg-lumen text-abyss shadow-[0_0_24px_rgb(143_243_255/0.35)] disabled:opacity-40"
      >
        {p.playing ? (
          <svg width="18" height="20" viewBox="0 0 18 20" aria-hidden>
            <rect x="2" y="1" width="5" height="18" rx="1" fill="currentColor" />
            <rect x="11" y="1" width="5" height="18" rx="1" fill="currentColor" />
          </svg>
        ) : (
          <svg width="18" height="20" viewBox="0 0 18 20" aria-hidden>
            <path d="M3 1.5v17l14-8.5z" fill="currentColor" />
          </svg>
        )}
      </button>
      <div className="w-[230px] shrink-0">
        <p className="font-display text-[2.5rem] leading-none tabular-nums">{fmtTime(now)}</p>
        <p className="mt-1.5 text-ui text-paper/85">
          {p.label}
          {p.ready ? ` · ${p.reachedNow} properties reached` : " · loading the flood…"}
        </p>
      </div>
      <div className="min-w-0 flex-1">
        <svg
          ref={svg}
          viewBox={`0 0 ${W} ${H + 22}`}
          className="w-full cursor-pointer touch-none overflow-visible outline-none"
          role="slider"
          tabIndex={0}
          aria-label="Flood time"
          aria-valuemin={0}
          aria-valuemax={Math.round(p.end)}
          aria-valuenow={Math.round(p.t)}
          aria-valuetext={`${fmtTime(now)} ${fmtDay(now)}, ${p.reachedNow} properties reached`}
          onPointerDown={(e) => {
            e.currentTarget.setPointerCapture(e.pointerId);
            seekFrom(e);
          }}
          onPointerMove={(e) => e.buttons === 1 && seekFrom(e)}
          onKeyDown={onKey}
        >
          <defs>
            <linearGradient id="inflowFill" x1="0" x2="0" y1="0" y2="1">
              <stop offset="0" stopColor="#6baed6" stopOpacity="0.35" />
              <stop offset="1" stopColor="#6baed6" stopOpacity="0.04" />
            </linearGradient>
          </defs>
          <path d={area} fill="url(#inflowFill)" />
          <path d={line} fill="none" stroke="rgb(185 204 209 / 0.45)" strokeWidth="1.5" />
          <path d={playedLine} fill="none" stroke="#8ff3ff" strokeWidth="2.5" />
          {p.marks.map((m) => (
            <g key={m.t}>
              <line x1={x(m.t)} x2={x(m.t)} y1={TOP - 6} y2={BOTTOM} stroke="#ff7a5e" strokeOpacity="0.8" strokeWidth="1.5" />
              <text x={x(m.t) + 5} y={TOP + 6} fill="#ff7a5e" fontSize="13" fontWeight="600">
                {m.properties}
              </text>
            </g>
          ))}
          {peakInWindow && (
            <g>
              <line x1={x(p.peakS)} x2={x(p.peakS)} y1={TOP - 6} y2={BOTTOM} stroke="#ffcf54" strokeWidth="2" />
              <text x={x(p.peakS) + 7} y={TOP + 4} fill="#ffcf54" fontSize="13" fontWeight="600">
                Peak inflow {Math.round(p.event.peak_inflow_m3s)} m³/s
              </text>
              <text x={x(p.peakS) + 7} y={TOP + 20} fill="#b9ccd1" fontSize="13">
                {fmtTime(date(p.peakS))} {fmtDay(date(p.peakS))}
              </text>
            </g>
          )}
          {ticks.map((s) => (
            <g key={s}>
              <line x1={x(s)} x2={x(s)} y1={BOTTOM} y2={BOTTOM + 5} stroke="#8aa2a9" />
              {x(s) > 260 && x(s) < W - 220 && (
                <text x={x(s)} y={BOTTOM + 20} fill="#b9ccd1" fontSize="13" textAnchor="middle">
                  00:00 {fmtDay(date(s))}
                </text>
              )}
            </g>
          ))}
          <text x={0} y={BOTTOM + 20} fill="#b9ccd1" fontSize="13">
            {fmtTime(date(0))} {fmtDay(date(0))}
            {p.windowStart === 0 ? " · event start" : ""}
          </text>
          <text x={W} y={BOTTOM + 20} fill="#b9ccd1" fontSize="13" textAnchor="end">
            Inflow, m³/s · <tspan fill="#ff7a5e">properties reached</tspan>
          </text>
          <line x1={x(p.t)} x2={x(p.t)} y1={TOP - 8} y2={BOTTOM} stroke="#f3f8f8" strokeWidth="2" />
          <circle cx={x(p.t)} cy={TOP - 8} r="8" fill="#f3f8f8" stroke="#8ff3ff" strokeWidth="2" />
        </svg>
      </div>
    </div>
  );
}
