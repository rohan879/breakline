import type { SiteManifest } from "../contracts";
import type { DataSource } from "../datasource";

/** Unique attribution strings across site manifests, in first-seen order. */
export function attributionLines(manifests: SiteManifest[]): string[] {
  const seen = new Set<string>();
  const lines: string[] = [];
  for (const manifest of manifests) {
    for (const raw of manifest.attribution) {
      const line = raw.trim();
      if (line === "" || seen.has(line)) {
        continue;
      }
      seen.add(line);
      lines.push(line);
    }
  }
  return lines;
}

export type AttributionRoute =
  | { kind: "site"; siteId: string }
  | { kind: "sessions"; sessionIds: string[] }
  | { kind: "index" };

/**
 * Which manifests a route's footer draws from: site routes (`/new/:siteId`)
 * name their site, session routes (`/s/:id`, `/hero/:id`, `/race?a=&b=`)
 * resolve their site from the session, and every other route (landing,
 * evidence) uses the index union.
 */
export function attributionRoute(
  pathname: string,
  search: string,
): AttributionRoute {
  const newMatch = /^\/new\/([^/]+)\/?$/.exec(pathname);
  if (newMatch) {
    return { kind: "site", siteId: decodeURIComponent(newMatch[1]!) };
  }
  const sessionMatch = /^\/(?:s|hero)\/([^/]+)\/?$/.exec(pathname);
  if (sessionMatch) {
    return {
      kind: "sessions",
      sessionIds: [decodeURIComponent(sessionMatch[1]!)],
    };
  }
  if (/^\/race\/?$/.test(pathname)) {
    const params = new URLSearchParams(search);
    const sessionIds = [params.get("a"), params.get("b")].filter(
      (value): value is string => value !== null && value !== "",
    );
    if (sessionIds.length > 0) {
      return { kind: "sessions", sessionIds };
    }
  }
  return { kind: "index" };
}

async function loadManifests(
  source: DataSource,
  siteIds: readonly string[],
): Promise<string[]> {
  const manifests = await Promise.all(
    siteIds.map((siteId) => source.manifest(siteId).catch(() => null)),
  );
  return attributionLines(
    manifests.filter((manifest): manifest is SiteManifest => manifest !== null),
  );
}

/**
 * Attribution lines for a route. Site and session routes show only their
 * site's manifest attribution; the landing and evidence pages show the union
 * across every site in the index. A site whose manifest fails is skipped.
 */
export async function loadAttribution(
  source: DataSource,
  route: AttributionRoute = { kind: "index" },
): Promise<string[]> {
  if (route.kind === "site") {
    return loadManifests(source, [route.siteId]);
  }
  if (route.kind === "sessions") {
    const sessions = await Promise.all(
      route.sessionIds.map((sessionId) =>
        source.session(sessionId).catch(() => null),
      ),
    );
    const siteIds = [
      ...new Set(
        sessions
          .map((session) => session?.site_id)
          .filter((siteId): siteId is string => siteId !== undefined),
      ),
    ];
    if (siteIds.length > 0) {
      return loadManifests(source, siteIds);
    }
  }
  const index = await source.index();
  return loadManifests(
    source,
    index.sites.map((site) => site.site_id),
  );
}
