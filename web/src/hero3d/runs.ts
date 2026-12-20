import type { RunRecord, Scheme } from "../contracts";

export const BASELINE_RUN = "b-nothing";
export const VERIFIED_BASELINE_RUN = "v-b-nothing";

export function isBaselineRun(runId: string): boolean {
  return runId === BASELINE_RUN || runId === VERIFIED_BASELINE_RUN;
}

export function referenceIdFor(window: RunRecord["window"]): string {
  return window === "full" ? VERIFIED_BASELINE_RUN : BASELINE_RUN;
}

export function canCompareIn3D(run: RunRecord, reference?: RunRecord): boolean {
  return (
    !isBaselineRun(run.run_id) &&
    !!run.frames_file &&
    reference?.run_id === referenceIdFor(run.window) &&
    reference.window === run.window &&
    !!reference.frames_file
  );
}

export interface ResolvedRuns {
  primary: RunRecord;
  compare: RunRecord | null;
  /** Do-nothing run that `primary` / `compare` are measured against (same window), if any. */
  primaryReference: RunRecord | null;
  compareReference: RunRecord | null;
  /** The requested `v-b-nothing` is missing and the screen-window `b-nothing` stands in. */
  fellBack: boolean;
}

function referenceFor(
  record: RunRecord,
  records: ReadonlyMap<string, RunRecord>,
): RunRecord | null {
  if (isBaselineRun(record.run_id)) {
    return null;
  }
  const wanted = referenceIdFor(record.window);
  const reference = records.get(wanted);
  // Protection is only meaningful against the do-nothing run of the same window.
  return reference !== undefined && reference.window === record.window
    ? reference
    : null;
}

export function resolveRuns(
  records: ReadonlyMap<string, RunRecord>,
  runId: string,
  compareRunId: string | null,
): ResolvedRuns {
  if (compareRunId !== null) {
    return resolveCompare(records, runId, compareRunId);
  }
  let primary = records.get(runId);
  let fellBack = false;
  if (primary === undefined && runId === VERIFIED_BASELINE_RUN) {
    primary = records.get(BASELINE_RUN);
    fellBack = primary !== undefined;
  }
  if (primary === undefined) {
    throw new Error(`run ${runId} is not in this session`);
  }
  return {
    primary,
    compare: null,
    primaryReference: referenceFor(primary, records),
    compareReference: null,
    fellBack,
  };
}

/**
 * Compare (WEB §7): the left half is always the do-nothing run of the
 * scheme's own window, so both halves play on one clock.
 */
function resolveCompare(
  records: ReadonlyMap<string, RunRecord>,
  runId: string,
  compareRunId: string,
): ResolvedRuns {
  if (!isBaselineRun(runId)) {
    throw new Error(
      `compare shows do-nothing on the left; run=${runId} is a scheme (drop run=, or use compare=${runId})`,
    );
  }
  const compare = records.get(compareRunId);
  if (compare === undefined) {
    throw new Error(`run ${compareRunId} is not in this session`);
  }
  const wanted = referenceIdFor(compare.window);
  const primary = records.get(wanted);
  if (primary === undefined || primary.window !== compare.window) {
    throw new Error(
      `no ${compare.window}-window do-nothing run (${wanted}) to compare ${compareRunId} against`,
    );
  }
  return {
    primary,
    compare,
    primaryReference: null,
    compareReference: primary,
    fellBack: false,
  };
}

/**
 * Crest (m AOD) of each counted element, in the compiler's flattened order
 * (bank, polyline, template; CONTRACTS §4). Template crests vary along the
 * line, so they are null here.
 */
export function elementCrests(scheme: Scheme): (number | null)[] {
  return [
    ...(scheme.bank_elements ?? []).map((e) => e.crest_m_aod),
    ...(scheme.polyline_elements ?? []).map((e) => e.crest_m_aod),
    ...(scheme.template_elements ?? []).map(() => null),
  ];
}
