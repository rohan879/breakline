import type { AreaInfo, Brief } from "../contracts";
import { formatGbpCompact } from "../lib/format";
import type { DraftLine, DrawKind } from "./draft";
import { FREEBOARD_MAX_M, FREEBOARD_MIN_M, freeboardText, isBelowPeak, type LineProfile } from "./profile";
import { DEFAULT_MAX_NEW_FLOODED } from "./result";

export function ChapterHeading({ eyebrow, title, lead }: { eyebrow: string; title: string; lead?: string }) {
  return (
    <div className="max-w-[56rem] animate-condense">
      <p className="label text-mist">{eyebrow}</p>
      <h1 className="mt-3 font-display text-chapter text-paper">{title}</h1>
      {lead && <p className="mt-4 max-w-[38rem] text-lead text-paper/90">{lead}</p>}
    </div>
  );
}

/** The brief's rules, visible before drawing (from the recorded brief, never hard-coded). */
export function BriefCard({ brief, areas }: { brief: Brief; areas: readonly AreaInfo[] }) {
  const maxNew = brief.max_new_flooded_properties ?? DEFAULT_MAX_NEW_FLOODED;
  const priority = areas.filter((a) => brief.priority_areas?.includes(a.id));
  return (
    <section aria-label="The brief" className="glass-dense w-[23rem] p-5">
      <h2 className="label text-mist">The brief · your line must meet it</h2>
      <ul className="mt-2 divide-y divide-glass-edge text-ui">
        <li className="flex gap-3 py-2">
          <span aria-hidden className="w-4 text-lumen">£</span>
          <span>
            <span className="font-semibold text-paper">Budget {formatGbpCompact(brief.budget_gbp)}</span>
            <span className="block text-mist">screening cost estimate, ±50%</span>
          </span>
        </li>
        <li className="flex gap-3 py-2.5">
          <span aria-hidden className="w-4 text-lumen">{maxNew}</span>
          <span>
            <span className="font-semibold text-paper">
              {maxNew === 0 ? "No property newly flooded" : `At most ${maxNew} properties newly flooded`}
            </span>
            <span className="block text-mist">protecting one street must not flood another</span>
          </span>
        </li>
        {priority.length > 0 && (
          <li className="flex gap-3 py-2.5">
            <span aria-hidden className="w-4 text-lumen">★</span>
            <span>
              <span className="font-semibold text-paper">Priority areas</span>
              <span className="block text-mist">{priority.map((a) => a.name).join(" · ")}</span>
            </span>
          </li>
        )}
      </ul>
    </section>
  );
}

function ProfileChart({ profile, crest }: { profile: LineProfile; crest: number }) {
  const W = 300;
  const H = 56;
  const xs = profile.samples.map((s) => s.along);
  const maxX = Math.max(profile.lengthM, 1);
  const lo = Math.min(profile.groundMin, crest) - 0.3;
  const hi = Math.max(crest, profile.peakMax) + 0.3;
  const x = (v: number) => (v / maxX) * W;
  const y = (v: number) => H - ((v - lo) / (hi - lo)) * H;
  const ground = profile.samples.map((s, i) => `${x(xs[i]!)},${y(s.ground)}`).join(" ");
  const wet = profile.samples.filter((s) => s.peak > s.ground);
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="mt-2 h-[56px] w-full" role="img"
      aria-label={`Profile along the line: crest ${crest.toFixed(1)} m AOD, ground from ${profile.groundMin.toFixed(1)} m`}>
      <polygon points={`0,${H} ${ground} ${W},${H}`} fill="rgb(185 204 209 / 0.18)" />
      {wet.map((s, i) => (
        <line key={i} x1={x(s.along)} x2={x(s.along) + Math.max(2, (8 / maxX) * W)} y1={y(s.peak)} y2={y(s.peak)}
          stroke="#6baed6" strokeWidth={2} />
      ))}
      <line x1={0} x2={W} y1={y(crest)} y2={y(crest)} stroke="var(--color-defence)" strokeWidth={2} />
    </svg>
  );
}

export function DrawPanel({
  line,
  profile,
  crest,
  onKind,
  onFreeboard,
  disabled,
}: {
  line: DraftLine | null;
  profile: LineProfile | null;
  crest: number | null;
  onKind: (k: DrawKind) => void;
  onFreeboard: (v: number) => void;
  disabled: boolean;
}) {
  const kind = line?.kind ?? "wall";
  const fb = line?.freeboardM ?? 0.5;
  const text = freeboardText(fb);
  const below = isBelowPeak(fb);
  return (
    <section aria-label="Draw" className="glass-dense w-[23rem] p-5">
      <div role="radiogroup" aria-label="Defence type" className="flex rounded-full bg-abyss/50 p-1">
        {(["wall", "embankment"] as const).map((k) => (
          <button key={k} type="button" role="radio" aria-checked={kind === k} disabled={disabled || !line}
            onClick={() => onKind(k)}
            className={`flex-1 rounded-full py-2 text-ui capitalize transition-colors ${kind === k ? "bg-defence text-abyss" : "text-paper hover:bg-white/5"}`}>
            {k}
          </button>
        ))}
      </div>
      <p className="label mt-5 text-mist">Crest · freeboard</p>
      {line && profile && crest !== null ? (
        <>
          <p className="mt-1 flex items-baseline gap-2">
            <span className={`font-display text-[3.25rem] leading-none ${below ? "text-flooded" : "text-paper"}`}>
              {below ? "−" : ""}{text.value} m
            </span>
            <span className={`text-ui ${below ? "text-flooded" : "text-paper"}`}>
              {profile.dry ? (below ? "below the highest ground here" : "above the highest ground here") : text.relation}
            </span>
          </p>
          <p className="mt-1 text-label text-mist">
            {profile.dry
              ? "Water didn't reach this line in November 2000; measured from its highest ground."
              : "Highest November 2000 water along the line, no defence."}{" "}
            <span className="text-flooded">Coral when below the peak.</span>
          </p>
          <label className="sr-only" htmlFor="freeboard">Freeboard above the peak, metres</label>
          <input id="freeboard" type="range" min={FREEBOARD_MIN_M} max={FREEBOARD_MAX_M} step={0.1} value={fb}
            disabled={disabled}
            onChange={(e) => onFreeboard(Number(e.target.value))}
            className={`mt-3 w-full ${below ? "accent-flooded" : "accent-defence"}`} />
          <ProfileChart profile={profile} crest={crest} />
          <p className="flex justify-between text-label text-mist">
            <span>0 m</span>
            <span>{Math.round(profile.lengthM)} m along the line</span>
          </p>
          <p className="mt-1 flex flex-wrap gap-x-3 text-label text-mist">
            <span><span className="text-defence">—</span> crest {crest.toFixed(1)} m AOD</span>
            {profile.wetPeakMin !== null && (
              <span><span className="text-water-1">—</span> peak {profile.wetPeakMin.toFixed(1) === profile.peakMax.toFixed(1) ? profile.peakMax.toFixed(1) : `${profile.wetPeakMin.toFixed(1)}–${profile.peakMax.toFixed(1)}`} m AOD</span>
            )}
            <span>▒ ground</span>
          </p>
        </>
      ) : (
        <p className="mt-2 text-ui text-mist">Click the terrain to place your first point.</p>
      )}
      <p className="mt-3 border-t border-glass-edge pt-2 text-label text-mist">
        Click to add a point · double-click to finish · drag to move · ⌫ removes
      </p>
    </section>
  );
}
