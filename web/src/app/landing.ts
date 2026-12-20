import type { DataIndex, SessionInfo, SiteSummary } from "../contracts";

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
  const title = session.title?.trim() ?? "";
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
