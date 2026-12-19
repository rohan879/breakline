import type { ElementStats } from "../contracts";

export interface DefenceSegment {
  ax: number;
  ay: number;
  bx: number;
  by: number;
  /** m AOD */
  bottom: number;
  /** m AOD */
  top: number;
  kind: ElementStats["kind"];
}

/**
 * One box per segment of each `element_stats[i].line`, from the lower ground
 * end to the crest (WEB §7 "Defences"). The crest is the element's own
 * `crest_m_aod` when it has one; template crests vary per constituent, so
 * those boxes stand `mean_height_m` above the segment's higher end. Segments with an
 * end outside the grid (`sampleGround` → null) are skipped.
 */
export function defenceSegments(
  stats: readonly ElementStats[],
  crests: readonly (number | null)[],
  sampleGround: (x: number, y: number) => number | null,
): DefenceSegment[] {
  const out: DefenceSegment[] = [];
  for (const element of stats) {
    const line = element.line ?? [];
    const crest = crests[element.index] ?? null;
    for (let i = 0; i + 1 < line.length; i++) {
      const [ax, ay] = line[i] as [number, number];
      const [bx, by] = line[i + 1] as [number, number];
      if (ax === bx && ay === by) {
        continue;
      }
      const ga = sampleGround(ax, ay);
      const gb = sampleGround(bx, by);
      if (ga === null || gb === null) {
        continue;
      }
      const bottom = Math.min(ga, gb);
      const top =
        crest ?? (Math.max(ga, gb) + element.mean_height_m);
      if (top <= bottom) {
        continue;
      }
      out.push({ ax, ay, bx, by, bottom, top, kind: element.kind });
    }
  }
  return out;
}
