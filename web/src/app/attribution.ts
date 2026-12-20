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

/** Attribution for every site in the index; sites whose manifest fails are skipped. */
export async function loadAttribution(source: DataSource): Promise<string[]> {
  const index = await source.index();
  const manifests = await Promise.all(
    index.sites.map((site) =>
      source.manifest(site.site_id).catch(() => null),
    ),
  );
  return attributionLines(
    manifests.filter((manifest): manifest is SiteManifest => manifest !== null),
  );
}
