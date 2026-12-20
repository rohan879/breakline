import { useEffect, useMemo, useRef } from "react";
import { Link } from "react-router-dom";

import { useStage } from "../../stage/StageProvider";
import type { XY } from "../../stage/types";
import { loadFloodStory } from "../floodStory";
import { loadIndex, playableSites, riverShort, useAsync, useSiteInfo, useSiteStore } from "../siteData";
import { BTN_GHOST, BTN_PRIMARY } from "../ui";

/** A serif label pinned to a point in the town (J01). */
function StageLabel({ at, text, dot }: { at: XY | null; text: string; dot?: boolean }) {
  const stage = useStage();
  const el = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!stage || !at) return;
    const place = () => {
      const p = stage.project(at);
      if (!el.current) return;
      el.current.style.transform = `translate(${p.x}px, ${p.y}px)`;
      // Labels give way to the text column on the right.
      el.current.style.opacity = p.visible && p.x < window.innerWidth * 0.52 ? "1" : "0";
    };
    place();
    return stage.subscribe(place);
  }, [stage, at]);
  if (!stage || !at) return null;
  return (
    <div ref={el} style={{ opacity: 0 }} className="pointer-events-none fixed top-0 left-0 flex transition-opacity duration-300 -translate-y-1/2 items-center gap-2 font-display text-[1.75rem] italic [text-shadow:0_2px_12px_rgb(4_18_26/0.8)]">
      {dot && <span className="size-1.5 rounded-full bg-paper" />}
      {text}
    </div>
  );
}

/** Homes-weighted centre of the buildings on stage. */
function townCentre(stage: ReturnType<typeof useStage>): XY | null {
  const site = (stage as { site?: { buildings: { units: number; polygons: [number, number][][][] }[] } } | null)?.site;
  if (!site) return null;
  let x = 0;
  let y = 0;
  let w = 0;
  for (const b of site.buildings) {
    const p = b.polygons[0]?.[0]?.[0];
    if (!p || b.units <= 0) continue;
    x += p[0] * b.units;
    y += p[1] * b.units;
    w += b.units;
  }
  return w > 0 ? [x / w, y / w] : null;
}

/** J01 Arrival. */
export function LandingPage() {
  const stage = useStage();
  const town = useMemo(() => townCentre(stage), [stage]);
  const siteId = useSiteStore((s) => s.siteId);
  const site = useSiteInfo(siteId);
  const story = useAsync(siteId && `flood:${siteId}`, () => loadFloodStory(siteId!));
  const others = useAsync("index", loadIndex);

  if (site.kind === "error") {
    return (
      <div className="absolute top-24 right-12 glass-dense max-w-lg px-6 py-5" role="alert">
        <p className="font-semibold text-flooded">✕ The site list didn't load</p>
        <code className="mt-2 block font-mono text-label text-lumen">{site.message}</code>
      </div>
    );
  }
  if (site.kind !== "ready") return null;
  const { summary, event } = site.value;
  const flooded = story.kind === "ready" ? story.value?.run.metrics?.properties_flooded : undefined;
  const otherSites =
    others.kind === "ready" ? playableSites(others.value).filter((s) => s.site_id !== summary.site_id) : [];
  const csiNote =
    summary.csi === null ? undefined : `CSI ${summary.csi.toFixed(2)}: the share of flooded area the simulation and the recorded outline agree on.`;

  return (
    <>
      <div className="pointer-events-none fixed inset-y-0 right-0 w-[62vw] bg-gradient-to-l from-abyss/85 via-abyss/55 to-transparent" />
      <StageLabel at={town} text={summary.name} dot />
      <div className="animate-condense pointer-events-auto absolute top-[7vh] right-[4.2vw] w-[min(760px,42vw)]">
        <p className="label text-mist">A real town · a real flood · a physics check</p>
        <h1 className="mt-5 font-display text-hero leading-[0.95] tracking-[-0.01em]">
          When {riverShort(summary.river)} rises, which homes stay dry?
        </h1>
        <p className="mt-8 text-[1.3125rem] leading-[1.52] text-paper/90">
          In {event.label} the river
          {flooded !== undefined && flooded !== null ? ` flooded ${flooded.toLocaleString("en-GB")} properties` : " flooded homes"} in this
          simulation of {summary.name}. Draw a defence, or watch an AI propose one. A C++ flood simulator replays the real
          event to show who stays dry, who floods instead and what it costs.
        </p>
        <div className="mt-9 flex gap-3">
          <Link to="/flood" className={BTN_PRIMARY}>
            Enter {summary.name} <span aria-hidden>→</span>
          </Link>
          <Link to="/sites" className={BTN_GHOST}>
            Choose a site
          </Link>
        </div>
        <div className="glass mt-10 rounded-[14px] px-5 py-4 text-ui">
          {summary.validated ? (
            <p title={csiNote}>
              <span className="font-semibold text-kept">✓ Validated</span>
              <span className="ml-2.5 text-paper/90">
                The simulated flood extent matches the recorded {event.label} outline.
              </span>
            </p>
          ) : (
            <p title={csiNote}>
              <span className="font-semibold text-flooded">✕ Not validated</span>
              <span className="ml-2.5 text-paper/90">Results describe the simulation only.</span>
            </p>
          )}
          {otherSites.map((s) => (
            <p key={s.site_id} className="mt-2">
              <Link to="/sites" className={`font-semibold ${s.validated ? "text-kept" : "text-flooded"}`}>
                {s.name}
              </Link>
              <span className="ml-2.5 text-mist">also available · {s.validated ? "validated" : "not validated"}</span>
            </p>
          ))}
        </div>
      </div>
    </>
  );
}
