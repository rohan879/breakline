import type { LlmCall, RunRecord, Scheme } from "../contracts";
import type { SessionView } from "../lib/reducer";
import { tileState } from "./tileInfo";

export const WALL_ROWS = 4;
export const WALL_COLS = 4;

export type TileState =
  | "pending"
  | "not_simulated"
  | "infeasible"
  | "feasible";

export type WallRun = RunRecord & { t: number; round: number | null };

export interface WallSlot {
  index: number;
  row: number;
  col: number;
  runId?: string;
  run?: WallRun;
  strategist?: string;
  /** The strategist's LLM call for the round (proposals.received.call). */
  call?: LlmCall | null;
  escalated: boolean;
  isBestOfRound: boolean;
  state: TileState;
  pending: boolean;
}

const AI_ARMS = new Set(["ultrafast", "standard", "frontier", "oneshot"]);

/** Fixed strategist order and row index s (AI §3). */
const STRATEGISTS = ["direct", "setback", "targeted", "explorer"] as const;

const AI_SCHEME_ID = /^r\d+-s(\d+)-(\d+)$/;

/** Baseline-search (`x`) and manual (`m`) run IDs (CONTRACTS §1). */
const BASELINE_RUN_ID = /^[xm](\d+)$/;

/**
 * Wall cell of scheme k of strategist s (WEB §4.1): row s, column k. A call
 * may carry up to 8 schemes (AI §5: strategists x schemes_per_call <= 16),
 * which cannot fit a 4-wide row, so then the round packs in proposal order,
 * 4 per row, as for baseline arms.
 */
function aiCell(s: number, k: number, perCall: number): { row: number; col: number } {
  if (perCall <= WALL_COLS) {
    return { row: s, col: k };
  }
  const index = s * perCall + k;
  return { row: Math.floor(index / WALL_COLS), col: index % WALL_COLS };
}

/** JSON with sorted object keys, so equal schemes give equal strings. */
function canonical(value: unknown): string {
  if (Array.isArray(value)) {
    return `[${value.map(canonical).join(",")}]`;
  }
  if (value !== null && typeof value === "object") {
    const entries = Object.entries(value as Record<string, unknown>)
      .filter(([, v]) => v !== undefined)
      .sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0));
    return `{${entries.map(([k, v]) => `${JSON.stringify(k)}:${canonical(v)}`).join(",")}}`;
  }
  return JSON.stringify(value);
}

/**
 * Proposal index of each finished run (`ordered`: submission order). A run
 * carries the Scheme it was proposed with, so it is matched by the whole
 * scheme, not only `scheme_id`: manual submissions can share a scheme ID, and
 * a result must land in its own proposal's cell whichever finishes first.
 *
 * Baseline-arm runs are numbered `x<n>`/`m<n>` across the session in
 * proposal order (CONTRACTS §1), so n minus the schemes proposed in earlier
 * rounds is the run's own proposal: that places even identical submissions,
 * whichever finishes first. The number is used only when that proposal holds
 * the run's scheme. Other runs take the first unused proposal with the same
 * scheme, then (older or hand-made logs) the same `scheme_id`.
 */
function proposalIndexOf(
  proposed: readonly Scheme[],
  ordered: readonly WallRun[],
  earlierProposals: number,
): Map<string, number> {
  const keys = proposed.map(canonical);
  const taken = new Set<number>();
  const indexOf = new Map<string, number>();
  const assign = (run: WallRun, matches: (i: number) => boolean) => {
    if (indexOf.has(run.run_id)) {
      return;
    }
    const index = proposed.findIndex((_, i) => !taken.has(i) && matches(i));
    if (index >= 0) {
      taken.add(index);
      indexOf.set(run.run_id, index);
    }
  };
  for (const run of ordered) {
    const numbered = BASELINE_RUN_ID.exec(run.run_id);
    if (numbered) {
      const own = Number.parseInt(numbered[1]!, 10) - earlierProposals;
      const key = canonical(run.scheme);
      assign(run, (i) => i === own && keys[i] === key);
    }
  }
  for (const run of ordered) {
    const key = canonical(run.scheme);
    assign(run, (i) => keys[i] === key);
  }
  for (const run of ordered) {
    assign(run, (i) => proposed[i]!.scheme_id === run.scheme.scheme_id);
  }
  return indexOf;
}

/** Runs in submission order: by their baseline index, else completion. */
function submissionOrder(runs: readonly WallRun[]): WallRun[] {
  return runs
    .map((run, index) => ({ run, key: baselineOrder(run, index), index }))
    .sort((a, b) => a.key - b.key || a.index - b.index)
    .map((entry) => entry.run);
}

function emptySlots(): WallSlot[] {
  const slots: WallSlot[] = [];
  for (let row = 0; row < WALL_ROWS; row++) {
    for (let col = 0; col < WALL_COLS; col++) {
      slots.push({
        index: row * WALL_COLS + col,
        row,
        col,
        escalated: false,
        isBestOfRound: false,
        state: "pending",
        pending: false,
      });
    }
  }
  return slots;
}

function isAiArm(view: SessionView): boolean {
  const armId = view.info?.arm.arm_id;
  return armId === undefined || AI_ARMS.has(armId);
}

function baselineOrder(run: WallRun, fallbackIndex: number): number {
  const runMatch = BASELINE_RUN_ID.exec(run.run_id);
  if (runMatch) {
    return Number.parseInt(runMatch[1]!, 10);
  }
  const schemeMatch = /-(\d+)$/.exec(run.scheme.scheme_id);
  if (schemeMatch) {
    return Number.parseInt(schemeMatch[1]!, 10);
  }
  return fallbackIndex;
}

/**
 * Best feasible simulated run of the round: highest score, earliest t on a
 * tie. Duplicates (`simulated = false`, metrics copied from the original)
 * render as not-simulated tiles, so they never take the highlight.
 */
function bestSimulatedRunOfRound(
  view: SessionView,
  round: number,
  feasibleOnly: boolean,
): string | undefined {
  const roundInfo = view.rounds.find((entry) => entry.round === round);
  if (!roundInfo) {
    return undefined;
  }
  let best: WallRun | undefined;
  for (const runId of roundInfo.runIds) {
    const run = view.runs[runId];
    if (!run || !run.simulated || run.metrics === null) {
      continue;
    }
    if (feasibleOnly && !run.metrics.feasible) {
      continue;
    }
    if (
      best === undefined ||
      run.metrics.score > best.metrics!.score ||
      (run.metrics.score === best.metrics!.score && run.t < best.t)
    ) {
      best = run;
    }
  }
  return best?.run_id;
}

/**
 * Best feasible simulated run of the round: highest score, earliest t on a
 * tie. Duplicates (`simulated = false`, metrics copied from the original)
 * render as not-simulated tiles, so they never take the highlight.
 */
export function bestRunOfRound(
  view: SessionView,
  round: number,
): string | undefined {
  return bestSimulatedRunOfRound(view, round, true);
}

/**
 * Best-scoring simulated run of the round (feasible or not): highest score,
 * earliest t on a tie. Ignores not-simulated duplicates.
 */
export function bestScoringRunOfRound(
  view: SessionView,
  round: number,
): string | undefined {
  return bestSimulatedRunOfRound(view, round, false);
}

function makeSlot(
  slots: WallSlot[],
  row: number,
  col: number,
  init: Partial<WallSlot>,
): void {
  if (row < 0 || row >= WALL_ROWS || col < 0 || col >= WALL_COLS) {
    return;
  }
  const index = row * WALL_COLS + col;
  slots[index] = {
    ...slots[index]!,
    ...init,
    index,
    row,
    col,
  };
}

/**
 * Arrange a round's runs into the 4 x 4 wall (WEB §4.1):
 * AI rounds use strategist rows and scheme columns; baseline arms place runs
 * by proposal order, 4 per row. Unfinished rounds fill free slots with
 * pending tiles.
 */
export function buildWallSlots(view: SessionView, round: number): WallSlot[] {
  const slots = emptySlots();
  const roundInfo = view.rounds.find((entry) => entry.round === round);
  if (!roundInfo) {
    return slots;
  }
  const earlierProposals = view.rounds
    .filter((entry) => entry.round < round)
    .reduce((sum, entry) => sum + Object.values(entry.proposed).flat().length, 0);
  const runs: WallRun[] = [];
  for (const runId of roundInfo.runIds) {
    const run = view.runs[runId];
    if (run) {
      runs.push(run);
    }
  }
  const bestRunId = bestRunOfRound(view, round);
  // Only a running session can still fill an open round: one that failed or
  // was cancelled never will, so it shows no "simulating" tiles.
  const active = roundInfo.endedT === undefined && view.status === "running";
  const perCall = view.info?.arm.schemes_per_call ?? WALL_COLS;

  // AI §5: `escalated` is emitted after round r completes, and the strategist
  // proposes with Opus in round r + 1, so that round carries the star.
  const escalatedFor = (strategist: string | undefined): boolean =>
    strategist !== undefined &&
    view.escalations.some(
      (event) => event.round + 1 === round && event.strategist === strategist,
    );

  const placeRun = (
    row: number,
    col: number,
    run: WallRun,
    strategist: string | undefined,
  ) => {
    const name = strategist ?? run.scheme.origin.strategist ?? undefined;
    makeSlot(slots, row, col, {
      runId: run.run_id,
      run,
      strategist,
      call: name !== undefined ? (roundInfo.calls[name] ?? null) : null,
      state: tileState(run),
      pending: false,
      escalated: escalatedFor(strategist ?? run.scheme.origin.strategist ?? undefined),
      isBestOfRound: run.run_id === bestRunId,
    });
  };

  if (isAiArm(view)) {
    const callOrder = Object.keys(roundInfo.calls);
    // Strategist name -> fixed row. Known names use their AI §3 index s;
    // other names (hand-written fixtures) fill the remaining rows in order.
    const rowByName = new Map<string, number>();
    const nameByRow = new Map<number, string>();
    const claimRow = (name: string) => {
      if (rowByName.has(name)) {
        return;
      }
      const known = (STRATEGISTS as readonly string[]).indexOf(name);
      let row = known >= 0 && !nameByRow.has(known) ? known : -1;
      if (row < 0) {
        for (let candidate = 0; candidate < WALL_ROWS; candidate++) {
          if (!nameByRow.has(candidate)) {
            row = candidate;
            break;
          }
        }
      }
      if (row >= 0) {
        rowByName.set(name, row);
        nameByRow.set(row, name);
      }
    };
    for (const name of callOrder) {
      claimRow(name);
    }
    for (const run of runs) {
      const strategist = run.scheme.origin.strategist ?? undefined;
      if (strategist !== undefined && strategist !== "") {
        claimRow(strategist);
      }
    }

    const placed = new Set<string>();
    const rowUsed = new Map<number, Set<number>>();
    const usedInRow = (row: number): Set<number> => {
      const set = rowUsed.get(row) ?? new Set<number>();
      rowUsed.set(row, set);
      return set;
    };
    const placeIfFree = (
      row: number,
      col: number,
      run: WallRun,
      strategist: string | undefined,
    ): boolean => {
      if (
        row < 0 ||
        row >= WALL_ROWS ||
        col < 0 ||
        col >= WALL_COLS ||
        slots[row * WALL_COLS + col]?.run !== undefined ||
        usedInRow(row).has(col)
      ) {
        return false;
      }
      usedInRow(row).add(col);
      placeRun(row, col, run, strategist);
      placed.add(run.run_id);
      return true;
    };

    // Runs whose scheme_id is r{round}-s{s}-{k} (AI §3, §4) sit at row s,
    // column k (see aiCell), independent of the order calls arrived in.
    for (const run of runs) {
      const match = AI_SCHEME_ID.exec(run.scheme.scheme_id);
      if (!match) {
        continue;
      }
      const s = Number.parseInt(match[1]!, 10);
      const { row, col } = aiCell(s, Number.parseInt(match[2]!, 10), perCall);
      const strategist = run.scheme.origin.strategist ?? STRATEGISTS[s];
      placeIfFree(row, col, run, strategist);
    }

    // Remaining runs (hand-written fixtures without the AI scheme_id):
    // group by strategist row, columns in completion order.
    const remaining = runs.filter((run) => !placed.has(run.run_id));
    const groups = new Map<number, WallRun[]>();
    for (const run of remaining) {
      const name = run.scheme.origin.strategist ?? "";
      const row = name !== "" ? (rowByName.get(name) ?? -1) : -1;
      const list = groups.get(row) ?? [];
      list.push(run);
      groups.set(row, list);
    }
    for (const [row, list] of [...groups.entries()].sort(
      (a, b) => a[0] - b[0],
    )) {
      const sorted = [...list].sort((a, b) => a.t - b.t);
      for (const run of sorted) {
        const strategist = run.scheme.origin.strategist ?? undefined;
        if (row >= 0) {
          let col = 0;
          while (col < WALL_COLS && usedInRow(row).has(col)) {
            col++;
          }
          if (placeIfFree(row, col, run, strategist)) {
            continue;
          }
        }
        const free = slots.find(
          (slot) => slot.run === undefined && !slot.pending,
        );
        if (free) {
          placeRun(free.row, free.col, run, strategist);
          placed.add(run.run_id);
        }
      }
    }

    if (active) {
      const free = (row: number, col: number): boolean => {
        const slot = slots[row * WALL_COLS + col];
        return slot !== undefined && slot.run === undefined && !slot.pending;
      };
      // Pending at the scheme's cell, or the first free cell when that one
      // is taken or off the wall, so every outstanding run has a tile.
      const markPending = (row: number, col: number, strategist?: string) => {
        const inWall = row >= 0 && row < WALL_ROWS && col >= 0 && col < WALL_COLS;
        const cell = inWall && free(row, col)
          ? { row, col }
          : slots.find((slot) => free(slot.row, slot.col));
        if (cell) {
          makeSlot(slots, cell.row, cell.col, { pending: true, state: "pending", strategist });
        }
      };
      // A strategist that answered gets one pending tile per parsed scheme
      // still simulating: none for a failed call or a call with 0 schemes.
      const proposed = Object.entries(roundInfo.proposed).flatMap(
        ([name, schemes]) => schemes.map((scheme) => ({ name, scheme })),
      );
      const ranAt = new Set(
        proposalIndexOf(
          proposed.map((p) => p.scheme),
          submissionOrder(runs),
          earlierProposals,
        ).values(),
      );
      const outstanding = proposed.filter((_, i) => !ranAt.has(i));
      for (const { name, scheme } of outstanding) {
        const match = AI_SCHEME_ID.exec(scheme.scheme_id);
        if (match) {
          const { row, col } = aiCell(
            Number.parseInt(match[1]!, 10),
            Number.parseInt(match[2]!, 10),
            perCall,
          );
          markPending(row, col, name);
          continue;
        }
        const row = rowByName.get(name) ?? -1;
        let col = 0;
        while (col < WALL_COLS && !free(row, col)) {
          col++;
        }
        markPending(row, col, name);
      }
      // A strategist still waiting for its call expects schemes_per_call.
      const strategistCount = Math.min(
        WALL_ROWS,
        view.info?.arm.strategists ?? WALL_ROWS,
      );
      for (let s = 0; s < strategistCount; s++) {
        const strategist =
          perCall <= WALL_COLS
            ? (nameByRow.get(s) ?? STRATEGISTS[s]!)
            : STRATEGISTS[s]!;
        if (strategist in roundInfo.proposed) {
          continue;
        }
        for (let k = 0; k < perCall; k++) {
          const { row, col } = aiCell(s, k, perCall);
          markPending(row, col, strategist);
        }
      }
    }
  } else {
    const ordered = submissionOrder(runs);
    const fallbackStrategist =
      Object.keys(roundInfo.calls)[0] ?? view.info?.arm.arm_id;
    const cells = WALL_ROWS * WALL_COLS;
    // Cell i = the i-th proposed scheme (WEB §4.1: proposal order, row =
    // i // 4), reserved from the proposal on, so a tile never moves as
    // results arrive.
    const proposed = Object.values(roundInfo.proposed).flat();
    const cellOf = proposalIndexOf(proposed, ordered, earlierProposals);
    const taken = new Set(cellOf.values());
    // Runs missing from the proposals (older or hand-made logs) follow the
    // proposed cells, in run order.
    let next = proposed.length;
    for (const run of ordered) {
      if (cellOf.has(run.run_id)) {
        continue;
      }
      while (taken.has(next)) {
        next++;
      }
      taken.add(next);
      cellOf.set(run.run_id, next);
    }
    for (const run of ordered) {
      const cell = cellOf.get(run.run_id)!;
      if (cell < cells) {
        placeRun(
          Math.floor(cell / WALL_COLS),
          cell % WALL_COLS,
          run,
          run.scheme.origin.strategist ?? fallbackStrategist,
        );
      }
    }
    if (active) {
      // Pending: each proposed scheme still simulating, in its own cell;
      // before the proposal, the expected strategists x schemes_per_call.
      const pendingCells: number[] = [];
      if (Object.keys(roundInfo.proposed).length > 0) {
        proposed.forEach((_, i) => {
          if (!taken.has(i)) pendingCells.push(i);
        });
      } else {
        const expected =
          (view.info?.arm.strategists ?? 1) *
          (view.info?.arm.schemes_per_call ?? cells);
        for (let i = 0; pendingCells.length < expected && i < cells; i++) {
          if (!taken.has(i)) pendingCells.push(i);
        }
      }
      for (const cell of pendingCells.filter((i) => i < cells)) {
        makeSlot(slots, Math.floor(cell / WALL_COLS), cell % WALL_COLS, {
          pending: true,
          state: "pending",
          strategist: fallbackStrategist,
        });
      }
    }
  }

  return slots;
}
