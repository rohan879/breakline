import type { DataIndex, SessionInfo, SiteSummary } from "../contracts";
import { displayTitle, racePair } from "../race/model";

export function methodLabel(arm: string): string {
  switch (arm) {
    case "ultrafast": return "Ultra-fast";
    case "standard": return "Standard";
    case "frontier": return "Frontier";
    case "oneshot": return "One-shot";
    case "random": return "Random search";
    case "nsga": return "NSGA-II";
    case "ea": return "EA as built";
    case "nothing": return "Do nothing";
    default: return armLabel(arm);
  }
}

const SEARCH_METHODS = ["ultrafast", "standard", "frontier", "oneshot"];

export function resolveStory(index: DataIndex) {
  const pair = racePair(index, "story");
  if (pair) {
    const search = index.sessions.find((s) => s.session_id === pair.a);
    return { replay: search, search, pair };
  }

  const validated = new Set(index.sites.filter((s) => s.validated).map((s) => s.site_id));
  const rank = (s: SessionInfo) => {
    const method = SEARCH_METHODS.indexOf(s.arm.arm_id);
    return method < 0 ? SEARCH_METHODS.length : method;
  };
  const recordings = index.sessions
    .filter((s) => s.status === "completed" && s.arm.arm_id !== "manual")
    .sort((a, b) =>
      Number(validated.has(b.site_id)) - Number(validated.has(a.site_id)) ||
      rank(a) - rank(b) ||
      a.session_id.localeCompare(b.session_id),
    );
  const search = recordings.find((s) => SEARCH_METHODS.includes(s.arm.arm_id));
  return { replay: search ?? recordings[0], search, pair };
}

export function armLabel(armId: string): string {
  if (armId === "") {
    return "ARM";
  }
  return armId === "ultrafast" ? "ULTRA-FAST" : armId.toUpperCase();
}

export function validationLabel(site: SiteSummary): string {
  return site.validated ? "✓ Validated" : "✕ Not validated";
}

export function csiLabel(csi: number | null): string {
  return csi === null ? "CSI —" : `CSI ${csi.toFixed(2)}`;
}

export function formatUtcDate(utc: string): string {
  const date = new Date(utc);
  if (Number.isNaN(date.getTime())) {
    return utc;
  }
  return date.toISOString().slice(0, 10);
}

export function siteName(sites: SiteSummary[], siteId: string): string {
  return sites.find((site) => site.site_id === siteId)?.name ?? siteId;
}

export function sessionTitle(
  session: SessionInfo,
  sites: SiteSummary[],
): string {
  const title = displayTitle(session);
  if (title !== "") {
    return title;
  }
  return `${siteName(sites, session.site_id)} — ${session.brief.event_id}`;
}

/** Completed sessions, newest first (WEB §4 landing). */
export function showcaseSessions(index: DataIndex): SessionInfo[] {
  return index.sessions
    .filter((session) => session.status === "completed")
    .sort((a, b) => {
      if (a.created_utc !== b.created_utc) {
        return a.created_utc < b.created_utc ? 1 : -1;
      }
      return a.session_id < b.session_id ? 1 : -1;
    });
}
