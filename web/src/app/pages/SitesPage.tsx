import { useNavigate } from "react-router-dom";

import type { SessionInfo, SiteSummary } from "../../contracts";
import { dataSource } from "../../datasource";
import { displayTitle } from "../../race/model";
import { ValidationBadge } from "../Header";
import { methodLabel } from "../landing";
import {
  loadEvent,
  loadIndex,
  loadManifest,
  loadSessionView,
  playableSites,
  screenCounts,
  useAsync,
  useSiteStore,
  type SiteInfo,
} from "../siteData";
import { BTN_GHOST, BTN_PRIMARY } from "../ui";

const AI_ARMS = ["ultrafast", "standard", "frontier", "oneshot"];
const ARM_ORDER = [...AI_ARMS, "nsga", "random", "hybrid", "ea"];
const MAX_ROWS = 4;

/**
 * The site's completed searches worth listing: the newest per method and
 * event, AI first, then baselines (manual and do-nothing runs are not searches).
 */
function recordings(sessions: SessionInfo[], siteId: string): SessionInfo[] {
  const seen = new Set<string>();
  return sessions
    .filter((s) => s.site_id === siteId && s.status === "completed" && ARM_ORDER.includes(s.arm.arm_id))
    .sort(
      (a, b) =>
        ARM_ORDER.indexOf(a.arm.arm_id) - ARM_ORDER.indexOf(b.arm.arm_id) ||
        b.created_utc.localeCompare(a.created_utc) ||
        a.session_id.localeCompare(b.session_id),
    )
    .filter((s) => {
      const key = `${s.arm.arm_id}:${s.brief.event_id}`;
      if (seen.has(key)) return false;
      seen.add(key);
      return true;
    })
    .slice(0, MAX_ROWS);
}

function SessionRow({ session, eventLabel }: { session: SessionInfo; eventLabel: string }) {
  const counts = useAsync(`counts:${session.session_id}`, async () => screenCounts(await loadSessionView(session.session_id)));
  const ai = AI_ARMS.includes(session.arm.arm_id);
  const title = displayTitle(session);
  const name = ai ? `${methodLabel(session.arm.arm_id)} AI` : title || methodLabel(session.arm.arm_id);
  return (
    <li className="flex justify-between border-t border-glass-edge py-2 text-ui">
      <span>
        {name} · {eventLabel}
      </span>
      <span className="text-mist tabular-nums">
        {counts.kind === "ready"
          ? `${counts.value.feasible} feasible / ${counts.value.simulated} simulated`
          : counts.kind === "error"
            ? "—"
            : "…"}
      </span>
    </li>
  );
}

function SiteCard({ summary, sessions, selected }: { summary: SiteSummary; sessions: SessionInfo[]; selected: boolean }) {
  const navigate = useNavigate();
  const setSiteId = useSiteStore((s) => s.setSiteId);
  const info = useAsync(`siteinfo:${summary.site_id}`, async () => {
    const manifest = await loadManifest(summary.site_id);
    const events = await Promise.all(manifest.events.map((e) => loadEvent(summary.site_id, e)));
    const event = events[manifest.events.indexOf(manifest.default_event)] ?? events[0]!;
    return { site: { summary, manifest, event } satisfies SiteInfo, events };
  });
  if (info.kind !== "ready") {
    return <article className="glass-dense h-[600px] w-[640px] animate-pulse" aria-busy="true" />;
  }
  const { site, events } = info.value;
  const labels = new Map(events.map((e) => [e.event_id, e.label]));
  const rows = recordings(sessions, summary.site_id);
  const enter = () => {
    setSiteId(summary.site_id);
    navigate("/flood");
  };
  return (
    <article
      className={`glass-dense animate-condense flex w-[640px] flex-col overflow-hidden ${selected ? "shadow-[inset_0_0_0_1.5px_rgb(143_243_255/0.7),var(--shadow-float)]" : ""}`}
    >
      <img
        src={dataSource.assetUrl(summary.site_id, "basemap.png")}
        alt={`Map of the ${summary.name} model area`}
        className="h-[220px] w-full object-cover opacity-85 saturate-[0.8]"
      />
      <div className="flex flex-1 flex-col px-7 pt-6 pb-7">
        <h2 className="flex items-baseline gap-4">
          <span className="font-display text-[3rem] leading-none">{summary.name}</span>
          <span className="text-[1.0625rem] text-mist">{summary.river}</span>
        </h2>
        <div className="mt-4">
          <ValidationBadge site={site} long />
        </div>
        <p className="mt-4 text-ui text-mist">
          <b className="font-semibold text-paper">{site.manifest.property_count.toLocaleString("en-GB")}</b> properties
          <span className="mx-3" />
          <b className="font-semibold text-paper">{site.manifest.building_count.toLocaleString("en-GB")}</b> buildings
          <span className="mx-3" />
          {events.map((e) => e.label).join(" · ")}
        </p>
        <p className="label mt-5 text-mist">Recorded sessions</p>
        <ul className="mt-2">
          {rows.map((s) => (
            <SessionRow key={s.session_id} session={s} eventLabel={labels.get(s.brief.event_id) ?? s.brief.event_id} />
          ))}
          {rows.length === 0 && <li className="border-t border-glass-edge py-2 text-ui text-mist">No recordings yet.</li>}
        </ul>
        <div className="mt-auto pt-6">
          <button type="button" onClick={enter} className={summary.validated ? BTN_PRIMARY : BTN_GHOST}>
            {summary.validated ? `Enter ${summary.name}` : `Explore ${summary.name}, unvalidated`} <span aria-hidden>→</span>
          </button>
        </div>
      </div>
    </article>
  );
}

/** J02 Choose a place. */
export function SitesPage() {
  const index = useAsync("index", loadIndex);
  const siteId = useSiteStore((s) => s.siteId);
  if (index.kind === "error") {
    return (
      <p role="alert" className="glass-dense pointer-events-auto absolute top-10 left-1/2 -translate-x-1/2 px-6 py-4 text-flooded">
        ✕ The site list didn't load: <code className="font-mono text-label">{index.message}</code>
      </p>
    );
  }
  if (index.kind !== "ready") return null;
  const sites = playableSites(index.value);
  return (
    <div className="pointer-events-auto absolute inset-0 overflow-auto pb-6">
      {/* The stage recedes behind the cards (Recede). */}
      <div className="animate-condense fixed inset-0 -z-10 bg-abyss/25 backdrop-blur-[10px]" />
      <div className="animate-condense text-center">
        <h1 className="mt-2 font-display text-[4.25rem] leading-none">Choose a place</h1>
        <p className="mt-5 text-[1.1875rem] text-paper/85">
          Each site is a real stretch of river with its own recorded floods. Only validated sites can say how well the
          simulation matches reality.
        </p>
      </div>
      <div className="mt-12 flex items-start justify-center gap-10">
        {sites.map((s) => (
          <SiteCard key={s.site_id} summary={s} sessions={index.value.sessions} selected={s.site_id === siteId} />
        ))}
      </div>
    </div>
  );
}
