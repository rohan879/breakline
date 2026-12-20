import type { AreaInfo, Brief, PolylineElement, RunRequest, TemplateElement, TemplateElements } from "../contracts";
import type { DraftLine } from "./draft";
import { CREST_RAISES_M, schemeLabel } from "./templates";

export interface SandboxLine {
  line: DraftLine;
  crestMAod: number;
}

export interface SandboxRaise {
  /** Template id (EA `line_id`). */
  id: string;
  raiseM: number;
}

function base(brief: Brief): Pick<RunRequest, "site_id" | "event_id" | "window" | "climate_uplift_pct" | "brief"> {
  return {
    site_id: brief.site_id,
    event_id: brief.event_id,
    window: "screen",
    climate_uplift_pct: brief.climate_uplift_pct ?? 0,
    brief,
  };
}

/**
 * The ad-hoc run for the user's drawn lines (WEB §4.7): one
 * `PolylineElement` per line with `source = "user"`, screen window.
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
    ...base(brief),
    scheme: {
      scheme_id: `user-run-${runNumber}`,
      label: lines.length === 1 ? `Your ${lines[0]!.line.kind}` : `Your ${lines.length} lines`,
      polyline_elements,
      rationale: "",
      origin: { kind: "user" },
    },
  };
}

/**
 * The ad-hoc run for raising existing EA defences (WEB §4.7): one
 * `TemplateElement` per selected line, `crest_raise_m` in 0.1 m steps.
 */
export function buildStrengthenRequest(
  brief: Brief,
  selection: readonly SandboxRaise[],
  areas: readonly AreaInfo[],
  runNumber: number,
): RunRequest {
  if (selection.length === 0) throw new Error("pick at least one existing defence to raise");
  if (selection.length > 6) throw new Error("a scheme holds at most 6 elements");
  const template_elements = selection.map(({ id, raiseM }): TemplateElement => {
    const raise = Math.round(raiseM * 10) / 10;
    if (Math.abs(raise - raiseM) > 1e-9 || !(CREST_RAISES_M as readonly number[]).includes(raise)) {
      throw new Error(`raise ${raiseM} m is not in 0.1 m steps from 0 to 0.5 m`);
    }
    return { template_id: id, crest_raise_m: raise };
  });
  return {
    ...base(brief),
    scheme: {
      scheme_id: `user-run-${runNumber}`,
      label: schemeLabel(selection, areas),
      template_elements: template_elements as TemplateElements,
      rationale: "",
      origin: { kind: "user" },
    },
  };
}
