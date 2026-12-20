import type { AreaInfo, Brief } from "../contracts";
import type { XY } from "../stage/types";

/** CONTRACTS §12 `TemplateElement.crest_raise_m`: 0–0.5 m in 0.1 m steps. */
export const CREST_RAISES_M = [0, 0.1, 0.2, 0.3, 0.4, 0.5] as const;
export const DEFAULT_RAISE_M = 0.1;

export interface TemplateLine {
  /** `line_id` in defences_ea.geojson: the template_id the compiler resolves. */
  id: string;
  coords: XY[];
  lengthM: number;
  /** As-built crest range of the line's EA assets (m AOD). */
  crestMinM: number;
  crestMaxM: number;
}

interface EaFeature {
  properties: { asset_id: string | number; kind?: string; crest_m_aod?: number; line_id?: string | null };
  geometry: { type: "LineString" | "MultiLineString"; coordinates: XY[] | XY[][] };
}

const EPS = 1e-6;

function partsOf(feature: EaFeature): XY[][] {
  return feature.geometry.type === "LineString"
    ? [feature.geometry.coordinates as XY[]]
    : (feature.geometry.coordinates as XY[][]);
}

function samePoint(a: XY, b: XY): boolean {
  return Math.abs(a[0] - b[0]) <= EPS && Math.abs(a[1] - b[1]) <= EPS;
}

/** Join line parts end to end where their endpoints meet (the pack's lines are connected chains). */
export function mergeParts(parts: readonly XY[][]): XY[][] {
  const unused = parts.filter((p) => p.length >= 2).map((p) => [...p]);
  const chains: XY[][] = [];
  while (unused.length > 0) {
    const first = unused.shift()!;
    const chain = [...first];
    let extended = true;
    while (extended) {
      extended = false;
      const tail = chain[chain.length - 1]!;
      const head = chain[0]!;
      for (let i = 0; i < unused.length; i++) {
        const p = unused[i]!;
        if (samePoint(p[0]!, tail)) {
          chain.push(...p.slice(1));
        } else if (samePoint(p[p.length - 1]!, tail)) {
          chain.push(...p.slice(0, -1).reverse());
        } else if (samePoint(p[p.length - 1]!, head)) {
          chain.unshift(...p.slice(0, -1));
        } else if (samePoint(p[0]!, head)) {
          chain.unshift(...p.slice(1).reverse());
        } else {
          continue;
        }
        unused.splice(i, 1);
        extended = true;
        break;
      }
    }
    chains.push(chain);
  }
  return chains;
}

function polylineLength(coords: readonly XY[]): number {
  let total = 0;
  for (let i = 1; i < coords.length; i++) {
    total += Math.hypot(coords[i]![0] - coords[i - 1]![0], coords[i]![1] - coords[i - 1]![1]);
  }
  return total;
}

/** The site's EA defence lines grouped by `line_id` (as the compiler's template catalogue does). */
export function parseTemplates(json: { features: EaFeature[] }): TemplateLine[] {
  const groups = new Map<string, EaFeature[]>();
  for (const f of json.features) {
    const id = f.properties.line_id;
    if (typeof id !== "string" || id === "") continue;
    groups.set(id, [...(groups.get(id) ?? []), f]);
  }
  const out: TemplateLine[] = [];
  for (const [id, features] of groups) {
    const parts = features.flatMap(partsOf);
    const chains = mergeParts(parts);
    const coords = chains.flat();
    if (coords.length < 2) continue;
    const crests = features
      .map((f) => f.properties.crest_m_aod)
      .filter((c): c is number => typeof c === "number" && Number.isFinite(c));
    out.push({
      id,
      coords,
      lengthM: parts.reduce((s, p) => s + polylineLength(p), 0),
      crestMinM: crests.length ? Math.min(...crests) : 0,
      crestMaxM: crests.length ? Math.max(...crests) : 0,
    });
  }
  return out.sort((a, b) => a.id.localeCompare(b.id));
}

/** Plain name for a defence line: its area's name when it is one, else the id in title case. */
export function templateName(id: string, areas: readonly AreaInfo[]): string {
  const exact = areas.find((a) => a.id === id);
  if (exact) return exact.name;
  const owner = [...areas].sort((a, b) => b.id.length - a.id.length).find((a) => id.startsWith(`${a.id}_`));
  const rest = owner ? id.slice(owner.id.length + 1) : id;
  const title = rest
    .split("_")
    .filter(Boolean)
    .map((w) => w[0]!.toUpperCase() + w.slice(1))
    .join(" ");
  return owner ? `${owner.name} ${title}` : title;
}

/** Shortest distance from a point to a polyline (m). */
export function distanceToLine(xy: XY, coords: readonly XY[]): number {
  let best = Infinity;
  for (let i = 1; i < coords.length; i++) {
    const [ax, ay] = coords[i - 1]!;
    const [bx, by] = coords[i]!;
    const dx = bx - ax;
    const dy = by - ay;
    const len2 = dx * dx + dy * dy;
    const t = len2 === 0 ? 0 : Math.min(1, Math.max(0, ((xy[0] - ax) * dx + (xy[1] - ay) * dy) / len2));
    best = Math.min(best, Math.hypot(xy[0] - (ax + t * dx), xy[1] - (ay + t * dy)));
  }
  return best;
}

/** The defence line nearest to a point on the terrain within `maxM`, or null. */
export function nearestTemplate(
  xy: XY,
  templates: readonly TemplateLine[],
  maxM = 40,
): { template: TemplateLine; distance: number } | null {
  let best: { template: TemplateLine; distance: number } | null = null;
  for (const template of templates) {
    const distance = distanceToLine(xy, template.coords);
    if (distance <= maxM && (best === null || distance < best.distance)) best = { template, distance };
  }
  return best;
}

/** Order: lines in a priority area of the brief first, then by id. */
export function orderTemplates(templates: readonly TemplateLine[], brief: Brief): TemplateLine[] {
  const priority = new Set(brief.priority_areas ?? []);
  const inArea = (t: TemplateLine) => priority.has(t.id) || [...priority].some((a) => t.id.startsWith(`${a}_`));
  return [...templates].sort((a, b) => Number(inArea(b)) - Number(inArea(a)) || a.id.localeCompare(b.id));
}

export function formatRaise(raiseM: number): string {
  return `${raiseM.toFixed(1)} m`;
}

/** Scheme label, e.g. "Severnside North and Severnside South raised 0.1 m" (≤ 60 chars). */
export function schemeLabel(
  selection: readonly { id: string; raiseM: number }[],
  areas: readonly AreaInfo[],
): string {
  const names = selection.map((s) => templateName(s.id, areas));
  const list = names.length <= 1 ? (names[0] ?? "") : `${names.slice(0, -1).join(", ")} and ${names.at(-1)}`;
  const raises = selection.map((s) => s.raiseM);
  const lo = Math.min(...raises);
  const hi = Math.max(...raises);
  const raise = lo === hi ? `${lo.toFixed(1)} m` : `${lo.toFixed(1)}–${hi.toFixed(1)} m`;
  const label = `${list} raised ${raise}`;
  return label.length <= 60 ? label : `${label.slice(0, 57)}…`;
}
