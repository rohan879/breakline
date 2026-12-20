import type { Brief, PolylineElement, RunRequest } from "../contracts";
import type { DraftLine } from "./draft";

export interface SandboxLine {
  line: DraftLine;
  crestMAod: number;
}

/**
 * The ad-hoc run for the user's lines (WEB §4.7): one `PolylineElement` per
 * line with `source = "user"`, screen window, checked against `brief`.
 */
export function buildRunRequest(
  brief: Brief,
  lines: readonly SandboxLine[],
  runNumber: number,
): RunRequest {
  if (lines.length === 0) throw new Error("draw a line first");
  const polyline_elements: PolylineElement[] = lines.map(({ line, crestMAod }) => {
    if (line.coords.length < 2) throw new Error(`line ${line.id} needs at least two points`);
    return {
      kind: line.kind,
      coords: line.coords.map(([x, y]) => [x, y]) as PolylineElement["coords"],
      crest_m_aod: crestMAod,
      source: "user",
    };
  });
  return {
    site_id: brief.site_id,
    event_id: brief.event_id,
    window: "screen",
    climate_uplift_pct: brief.climate_uplift_pct ?? 0,
    brief,
    scheme: {
      scheme_id: `user-run-${runNumber}`,
      label: lines.length === 1 ? `Your ${lines[0]!.line.kind}` : `Your ${lines.length} lines`,
      polyline_elements,
      rationale: "",
      origin: { kind: "user" },
    },
  };
}
