import type { XY } from "../stage/types";
import { DEFAULT_FREEBOARD_M, FREEBOARD_MAX_M, FREEBOARD_MIN_M } from "./profile";
import { sameXY } from "./geometry";

export type DrawKind = "wall" | "embankment";

/** CONTRACTS: a scheme holds at most 6 elements (compiler MAX_ELEMENTS). */
export const MAX_LINES = 6;

export interface DraftLine {
  id: string;
  kind: DrawKind;
  coords: XY[];
  freeboardM: number;
}

export interface DraftState {
  lines: DraftLine[];
  /** The line still being drawn (open), if any. */
  activeId: string | null;
  /** The line the panel edits (kind, crest). */
  selectedId: string | null;
  /** Selected vertex of the selected line, for Backspace. */
  vertex: number | null;
  past: DraftLine[][];
  nextId: number;
}

export type DraftAction =
  | { type: "add"; xy: XY; kind: DrawKind }
  | { type: "finish" }
  | { type: "cancel" }
  | { type: "move"; lineId: string; index: number; xy: XY; commit: boolean }
  | { type: "select"; lineId: string | null; vertex?: number | null }
  | { type: "removeVertex" }
  | { type: "deleteLine"; lineId: string }
  | { type: "kind"; kind: DrawKind }
  | { type: "freeboard"; value: number }
  | { type: "undo" }
  | { type: "clear" }
  | { type: "load"; lines: DraftLine[] };

export const emptyDraft: DraftState = {
  lines: [],
  activeId: null,
  selectedId: null,
  vertex: null,
  past: [],
  nextId: 1,
};

function withHistory(state: DraftState, lines: DraftLine[]): DraftState {
  return { ...state, lines, past: [...state.past.slice(-49), state.lines] };
}

function mapLine(lines: DraftLine[], id: string | null, f: (l: DraftLine) => DraftLine): DraftLine[] {
  return lines.map((l) => (l.id === id ? f(l) : l));
}

/** Lines with at least two vertices: the ones a run can carry. */
export function completeLines(state: Pick<DraftState, "lines">): DraftLine[] {
  return state.lines.filter((l) => l.coords.length >= 2);
}

export function canAddLine(state: DraftState): boolean {
  return state.activeId !== null || state.lines.length < MAX_LINES;
}

export function draftReducer(state: DraftState, action: DraftAction): DraftState {
  switch (action.type) {
    case "add": {
      const active = state.lines.find((l) => l.id === state.activeId);
      if (active) {
        const last = active.coords[active.coords.length - 1];
        // A double-click lands two clicks on the same snapped cell.
        if (last && sameXY(last, action.xy)) return state;
        const lines = mapLine(state.lines, active.id, (l) => ({ ...l, coords: [...l.coords, action.xy] }));
        return { ...withHistory(state, lines), vertex: active.coords.length };
      }
      if (state.lines.length >= MAX_LINES) return state;
      const id = `L${state.nextId}`;
      const line: DraftLine = { id, kind: action.kind, coords: [action.xy], freeboardM: DEFAULT_FREEBOARD_M };
      return {
        ...withHistory(state, [...state.lines, line]),
        activeId: id,
        selectedId: id,
        vertex: 0,
        nextId: state.nextId + 1,
      };
    }
    case "finish": {
      const active = state.lines.find((l) => l.id === state.activeId);
      if (!active) return state;
      if (active.coords.length < 2) {
        return { ...state, lines: state.lines.filter((l) => l.id !== active.id), activeId: null, selectedId: null, vertex: null };
      }
      return { ...state, activeId: null };
    }
    case "cancel": {
      if (state.activeId === null) return { ...state, vertex: null };
      const lines = state.lines.filter((l) => l.id !== state.activeId);
      return { ...withHistory(state, lines), activeId: null, selectedId: lines.at(-1)?.id ?? null, vertex: null };
    }
    case "move": {
      const lines = mapLine(state.lines, action.lineId, (l) => ({
        ...l,
        coords: l.coords.map((c, i) => (i === action.index ? action.xy : c)),
      }));
      // Only the drag's final position enters the undo history.
      return action.commit
        ? { ...withHistory(state, lines), selectedId: action.lineId, vertex: action.index }
        : { ...state, lines, selectedId: action.lineId, vertex: action.index };
    }
    case "select":
      return { ...state, selectedId: action.lineId, vertex: action.vertex ?? null };
    case "removeVertex": {
      const line = state.lines.find((l) => l.id === state.selectedId);
      if (!line) return state;
      const index = state.vertex ?? line.coords.length - 1;
      const coords = line.coords.filter((_, i) => i !== index);
      if (coords.length === 0 || (coords.length < 2 && line.id !== state.activeId)) {
        const lines = state.lines.filter((l) => l.id !== line.id);
        return {
          ...withHistory(state, lines),
          activeId: state.activeId === line.id ? null : state.activeId,
          selectedId: lines.at(-1)?.id ?? null,
          vertex: null,
        };
      }
      return { ...withHistory(state, mapLine(state.lines, line.id, (l) => ({ ...l, coords }))), vertex: null };
    }
    case "deleteLine": {
      const lines = state.lines.filter((l) => l.id !== action.lineId);
      return {
        ...withHistory(state, lines),
        activeId: state.activeId === action.lineId ? null : state.activeId,
        selectedId: state.selectedId === action.lineId ? (lines.at(-1)?.id ?? null) : state.selectedId,
        vertex: null,
      };
    }
    case "kind":
      return withHistory(state, mapLine(state.lines, state.selectedId, (l) => ({ ...l, kind: action.kind })));
    case "freeboard": {
      const value = Math.min(FREEBOARD_MAX_M, Math.max(FREEBOARD_MIN_M, Math.round(action.value * 10) / 10));
      return { ...state, lines: mapLine(state.lines, state.selectedId, (l) => ({ ...l, freeboardM: value })) };
    }
    case "undo": {
      const previous = state.past.at(-1);
      if (!previous) return state;
      const ids = new Set(previous.map((l) => l.id));
      return {
        ...state,
        lines: previous,
        past: state.past.slice(0, -1),
        activeId: state.activeId && ids.has(state.activeId) ? state.activeId : null,
        selectedId: state.selectedId && ids.has(state.selectedId) ? state.selectedId : (previous.at(-1)?.id ?? null),
        vertex: null,
      };
    }
    case "clear":
      return state.lines.length === 0 ? state : { ...withHistory(state, []), activeId: null, selectedId: null, vertex: null };
    case "load":
      return {
        ...withHistory(state, action.lines),
        activeId: null,
        selectedId: action.lines.at(-1)?.id ?? null,
        vertex: null,
        nextId: Math.max(state.nextId, ...action.lines.map((l) => Number(l.id.slice(1)) + 1)),
      };
  }
}
