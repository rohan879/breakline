/**
 * Grid ↔ canvas pixel ↔ world (EPSG:27700) conversions (WEB §4.1).
 *
 * Row 0 is the northernmost row: a cell (row, col) covers
 *   x ∈ [x0 + col·dx, x0 + (col+1)·dx]
 *   y ∈ [y_top − (row+1)·dx, y_top − row·dx]
 * The wall canvas draws at 2 px per sim cell.
 */

export interface GridLike {
  rows: number;
  cols: number;
  dx: number;
  x0: number;
  y_top: number;
}

export interface Point {
  x: number;
  y: number;
}

export const PX_PER_CELL = 2;

export function canvasSize(grid: Pick<GridLike, "rows" | "cols">): {
  width: number;
  height: number;
} {
  return { width: grid.cols * PX_PER_CELL, height: grid.rows * PX_PER_CELL };
}

/** Top-left pixel of a sim cell on the wall canvas. */
export function cellOriginPixel(row: number, col: number): Point {
  return { x: col * PX_PER_CELL, y: row * PX_PER_CELL };
}

/** Top-left world coordinate of a sim cell (its north-west corner). */
export function cellToWorld(
  grid: GridLike,
  row: number,
  col: number,
): Point {
  return {
    x: grid.x0 + col * grid.dx,
    y: grid.y_top - row * grid.dx,
  };
}

/** World → wall canvas pixels. */
export function worldToPixel(grid: GridLike, x: number, y: number): Point {
  return {
    x: ((x - grid.x0) / grid.dx) * PX_PER_CELL,
    y: ((grid.y_top - y) / grid.dx) * PX_PER_CELL,
  };
}

/** Wall canvas pixels → world. */
export function pixelToWorld(grid: GridLike, px: number, py: number): Point {
  return {
    x: grid.x0 + (px / PX_PER_CELL) * grid.dx,
    y: grid.y_top - (py / PX_PER_CELL) * grid.dx,
  };
}

/** World → sim cell, or null when the point is outside the grid. */
export function worldToCell(
  grid: GridLike,
  x: number,
  y: number,
): { row: number; col: number } | null {
  const col = Math.floor((x - grid.x0) / grid.dx);
  const row = Math.floor((grid.y_top - y) / grid.dx);
  if (row < 0 || row >= grid.rows || col < 0 || col >= grid.cols) {
    return null;
  }
  return { row, col };
}

/** World → pixels in the basemap image (render_grid resolution). */
export function worldToBasemapPixel(
  renderGrid: GridLike,
  x: number,
  y: number,
): Point {
  return {
    x: (x - renderGrid.x0) / renderGrid.dx,
    y: (renderGrid.y_top - y) / renderGrid.dx,
  };
}

/**
 * Source rectangle in the basemap image (1 px = renderGrid.dx) that covers
 * the simulation grid bbox exactly.
 */
export function basemapCropRect(
  grid: GridLike,
  renderGrid: GridLike,
): { sx: number; sy: number; sw: number; sh: number } {
  const northWest = worldToBasemapPixel(renderGrid, grid.x0, grid.y_top);
  return {
    sx: northWest.x,
    sy: northWest.y,
    sw: (grid.cols * grid.dx) / renderGrid.dx,
    sh: (grid.rows * grid.dx) / renderGrid.dx,
  };
}
