import type { XY } from "../stage/types";

/** A site grid (CONTRACTS §1: row 0 = north, col 0 = west, cells `dx` metres). */
export interface Grid {
  rows: number;
  cols: number;
  dx: number;
  x0: number;
  y_top: number;
}

/** Centre of the sim cell containing `xy`, or null outside the grid (WEB §4.7: snapped to cell centres). */
export function snapToCell(grid: Grid, [x, y]: XY): XY | null {
  const col = Math.floor((x - grid.x0) / grid.dx);
  const row = Math.floor((grid.y_top - y) / grid.dx);
  if (row < 0 || col < 0 || row >= grid.rows || col >= grid.cols) return null;
  return [grid.x0 + (col + 0.5) * grid.dx, grid.y_top - (row + 0.5) * grid.dx];
}

export function sameXY(a: XY, b: XY): boolean {
  return a[0] === b[0] && a[1] === b[1];
}

export function distance(a: XY, b: XY): number {
  return Math.hypot(b[0] - a[0], b[1] - a[1]);
}

export function lineLength(coords: readonly XY[]): number {
  let total = 0;
  for (let i = 1; i < coords.length; i++) total += distance(coords[i - 1]!, coords[i]!);
  return total;
}

export interface CellHit {
  /** Flat index row * cols + col. */
  cell: number;
  /** Distance along the line (m) where the line first enters the cell. */
  along: number;
}

/**
 * Every grid cell the polyline passes through, in order along the line, each
 * once (a supercover walk, like the compiler's all-touched rasterisation).
 */
export function cellsAlong(grid: Grid, coords: readonly XY[]): CellHit[] {
  const out: CellHit[] = [];
  const seen = new Set<number>();
  const push = (row: number, col: number, along: number) => {
    if (row < 0 || col < 0 || row >= grid.rows || col >= grid.cols) return;
    const cell = row * grid.cols + col;
    if (seen.has(cell)) return;
    seen.add(cell);
    out.push({ cell, along });
  };
  let base = 0;
  for (let i = 1; i < coords.length; i++) {
    const a = coords[i - 1]!;
    const b = coords[i]!;
    const len = distance(a, b);
    // Grid units: u east, v south.
    const u0 = (a[0] - grid.x0) / grid.dx;
    const v0 = (grid.y_top - a[1]) / grid.dx;
    const u1 = (b[0] - grid.x0) / grid.dx;
    const v1 = (grid.y_top - b[1]) / grid.dx;
    let col = Math.floor(u0);
    let row = Math.floor(v0);
    const endCol = Math.floor(u1);
    const endRow = Math.floor(v1);
    const du = u1 - u0;
    const dv = v1 - v0;
    const stepC = du > 0 ? 1 : -1;
    const stepR = dv > 0 ? 1 : -1;
    const tDeltaC = du !== 0 ? Math.abs(1 / du) : Infinity;
    const tDeltaR = dv !== 0 ? Math.abs(1 / dv) : Infinity;
    let tMaxC = du !== 0 ? (du > 0 ? col + 1 - u0 : u0 - col) * tDeltaC : Infinity;
    let tMaxR = dv !== 0 ? (dv > 0 ? row + 1 - v0 : v0 - row) * tDeltaR : Infinity;
    push(row, col, base);
    let guard = grid.rows + grid.cols + 4;
    while ((col !== endCol || row !== endRow) && guard-- > 0) {
      if (Math.abs(tMaxC - tMaxR) < 1e-12) {
        // Through a corner: all-touched includes both side cells.
        const t = tMaxC;
        push(row, col + stepC, base + t * len);
        push(row + stepR, col, base + t * len);
        col += stepC;
        row += stepR;
        tMaxC += tDeltaC;
        tMaxR += tDeltaR;
        push(row, col, base + t * len);
      } else if (tMaxC < tMaxR) {
        col += stepC;
        push(row, col, base + tMaxC * len);
        tMaxC += tDeltaC;
      } else {
        row += stepR;
        push(row, col, base + tMaxR * len);
        tMaxR += tDeltaR;
      }
    }
    base += len;
  }
  return out;
}

/** Index of the vertex nearest to `xy` within `radiusM`, or -1. */
export function nearestVertex(coords: readonly XY[], xy: XY, radiusM: number): number {
  let best = -1;
  let bestD = radiusM;
  coords.forEach((c, i) => {
    const d = distance(c, xy);
    if (d <= bestD) {
      best = i;
      bestD = d;
    }
  });
  return best;
}
