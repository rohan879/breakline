import type { AreaInfo, Brief } from "../contracts";
import { formatGbpCompact } from "../lib/format";
import type { DraftLine, DrawKind } from "./draft";
import { FREEBOARD_MAX_M, FREEBOARD_MIN_M, freeboardText, isBelowPeak, type LineProfile } from "./profile";
import { DEFAULT_MAX_NEW_FLOODED } from "./result";
import { CREST_RAISES_M, formatRaise, templateName, type TemplateLine } from "./templates";

export type SandboxMode = "strengthen" | "draw";

export function ModeSwitch({
  mode,
  onChange,
  disabled,
}: {
  mode: SandboxMode;
  onChange: (mode: SandboxMode) => void;
  disabled: boolean;
}) {
  const options: { value: SandboxMode; label: string }[] = [
    { value: "strengthen", label: "Strengthen existing defences" },
    { value: "draw", label: "Draw a new line" },
  ];
  return (
    <div role="tablist" aria-label="How to make your scheme" className="glass-dense flex w-[23rem] gap-1 p-1">
      {options.map((o) => (
        <button key={o.value} type="button" role="tab" aria-selected={mode === o.value} disabled={disabled}
          onClick={() => onChange(o.value)}
          className={`flex-1 whitespace-nowrap rounded-full px-3 py-1.5 text-label font-semibold tracking-normal normal-case transition-colors ${mode === o.value ? "bg-paper text-abyss" : "text-paper hover:bg-white/5"}`}>
          {o.label}
        </button>
      ))}
    </div>
  );
}

/**
 * The default mode: the site's existing EA defences drawn on the stage. Click
 * a line (or its row) to include it; each included line has a raise slider in
 * the contract's 0–0.5 m, 0.1 m steps.
 */
export function StrengthenPanel({
  templates,
  areas,
  selection,
  onToggle,
  onRaise,
  disabled,
}: {
  templates: readonly TemplateLine[];
  areas: readonly AreaInfo[];
  selection: Readonly<Record<string, number>>;
  onToggle: (id: string) => void;
  onRaise: (id: string, raiseM: number) => void;
  disabled: boolean;
}) {
  const chosen = templates.filter((t) => selection[t.id] !== undefined);
  return (
    <section aria-label="Existing defences" className="glass-dense w-[23rem] p-4">
      <h2 className="label text-mist">Existing defences · click a line to include it</h2>
      <ul className="mt-1 divide-y divide-glass-edge">
        {templates.map((t) => {
          const raise = selection[t.id];
          const on = raise !== undefined;
          const name = templateName(t.id, areas);
          const crest =
            t.crestMinM === t.crestMaxM
              ? `${t.crestMaxM.toFixed(1)} m AOD`
              : `${t.crestMinM.toFixed(1)}–${t.crestMaxM.toFixed(1)} m AOD`;
          return (
            <li key={t.id} className="py-1.5">
              <button type="button" aria-pressed={on} disabled={disabled} onClick={() => onToggle(t.id)}
                className="flex w-full items-start gap-2.5 text-left text-ui">
                <span aria-hidden
                  className={`mt-0.5 grid h-4 w-4 shrink-0 place-items-center rounded-sm border ${on ? "border-defence bg-defence text-abyss" : "border-mist/50"}`}>
                  {on ? "✓" : ""}
                </span>
                <span className="flex-1">
                  <span className={`block font-semibold ${on ? "text-paper" : "text-mist"}`}>{name}</span>
                  <span className="block text-label text-mist">
                    as built {crest} · {Math.round(t.lengthM)} m
                  </span>
                </span>
              </button>
              {on && (
                <div className="ml-7 mt-2">
                  <label className="flex justify-between text-label text-mist" htmlFor={`raise-${t.id}`}>
                    <span>Raise</span>
                    <span className="font-semibold text-defence">{formatRaise(raise)}</span>
                  </label>
                  <input id={`raise-${t.id}`} type="range" min={CREST_RAISES_M[0]} max={CREST_RAISES_M.at(-1)}
                    step={0.1} value={raise} disabled={disabled}
                    aria-valuetext={`${formatRaise(raise)} above as built`}
                    onChange={(e) => onRaise(t.id, Number(e.target.value))}
                    className="w-full accent-defence" />
                </div>
              )}
            </li>
          );
        })}
      </ul>
      <p className="mt-2 border-t border-glass-edge pt-1.5 text-label text-mist">
        {chosen.length === 0
          ? "Nothing selected yet. Raising a defence only helps if the brief's other rules still hold."
          : `${chosen.length} ${chosen.length === 1 ? "defence" : "defences"} raised ${formatRaise(Math.min(...chosen.map((t) => selection[t.id]!)))}${Math.min(...chosen.map((t) => selection[t.id]!)) === Math.max(...chosen.map((t) => selection[t.id]!)) ? "" : `–${formatRaise(Math.max(...chosen.map((t) => selection[t.id]!)))}`} above as built.`}
      </p>
    </section>
  );
}

export function ChapterHeading({ eyebrow, title, lead }: { eyebrow: string; title: string; lead?: string }) {
  return (
    <div className="max-w-[56rem] animate-condense">
      <p className="label text-mist">{eyebrow}</p>
      <h1 className="mt-2 font-display text-chapter text-paper">{title}</h1>
      {lead && <p className="mt-2 max-w-[38rem] text-lead text-paper/90">{lead}</p>}
    </div>
  );
}

/** The brief's rules, visible before drawing (from the recorded brief, never hard-coded). */
export function BriefCard({ brief, areas }: { brief: Brief; areas: readonly AreaInfo[] }) {
  const maxNew = brief.max_new_flooded_properties ?? DEFAULT_MAX_NEW_FLOODED;
  const priority = areas.filter((a) => brief.priority_areas?.includes(a.id));
  return (
    <section aria-label="The brief" className="glass-dense w-[23rem] p-4">
      <h2 className="label text-mist">The brief · your scheme must meet it</h2>
      <ul className="mt-1 divide-y divide-glass-edge text-ui">
        <li className="flex gap-3 py-1.5">
          <span aria-hidden className="w-4 text-lumen">£</span>
          <span>
            <span className="font-semibold text-paper">Budget {formatGbpCompact(brief.budget_gbp)}</span>
            <span className="block text-label text-mist">screening cost estimate, ±50%</span>
          </span>
        </li>
        <li className="flex gap-3 py-1.5">
          <span aria-hidden className="w-4 text-lumen">{maxNew}</span>
          <span>
            <span className="font-semibold text-paper">
              {maxNew === 0 ? "No property newly flooded" : `At most ${maxNew} properties newly flooded`}
            </span>
            <span className="block text-label text-mist">protecting one street must not flood another</span>
          </span>
        </li>
        {priority.length > 0 && (
          <li className="flex gap-3 py-1.5">
            <span aria-hidden className="w-4 text-lumen">★</span>
            <span>
              <span className="font-semibold text-paper">Priority areas</span>
              <span className="block text-label text-mist">{priority.map((a) => a.name).join(" · ")}</span>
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
