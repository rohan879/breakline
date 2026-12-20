import { describe, expect, it } from "vitest";

import {
  PX_PER_CELL,
  basemapCropRect,
  canvasSize,
  cellOriginPixel,
  cellToWorld,
  pixelToWorld,
  worldToBasemapPixel,
  worldToCell,
  worldToPixel,
  type GridLike,
} from "./geo";

// Tiny site pack: 40 rows x 60 cols, dx = 8 m, x0 = 0, y_top = 320.
const tiny: GridLike = { rows: 40, cols: 60, dx: 8, x0: 0, y_top: 320 };
const tinyRender: GridLike = { rows: 160, cols: 240, dx: 2, x0: 0, y_top: 320 };

describe("grid and pixel geometry", () => {
  it("draws at 2 px per sim cell (WEB §4.1)", () => {
    expect(PX_PER_CELL).toBe(2);
    expect(canvasSize(tiny)).toEqual({ width: 120, height: 80 });
    // Bewdley grid: 160 rows x 176 cols (sitepacks/bewdley/manifest.json)
    // gives the 352 x 320 canvas of WEB §4.1.
    expect(canvasSize({ rows: 160, cols: 176 })).toEqual({
      width: 352,
      height: 320,
    });
  });

  it("maps world corners to canvas corners", () => {
    // North-west corner of the grid is the top-left of the canvas.
    expect(worldToPixel(tiny, tiny.x0, tiny.y_top)).toEqual({ x: 0, y: 0 });
    // South-east corner is the bottom-right.
    expect(worldToPixel(tiny, 480, 0)).toEqual({ x: 120, y: 80 });
    expect(pixelToWorld(tiny, 120, 80)).toEqual({ x: 480, y: 0 });
    expect(pixelToWorld(tiny, 0, 0)).toEqual({ x: 0, y: 320 });
  });

  it("places a cell at its top-left pixel and covers 2 x 2 px", () => {
    expect(cellOriginPixel(0, 0)).toEqual({ x: 0, y: 0 });
    expect(cellOriginPixel(39, 59)).toEqual({ x: 118, y: 78 });
    // Cell (row 1, col 2): x from 16 to 24, y from 304 to 312.
    expect(cellToWorld(tiny, 1, 2)).toEqual({ x: 16, y: 312 });
    expect(worldToPixel(tiny, 16, 312)).toEqual({ x: 4, y: 2 });
  });

  it("converts world points to cells with half-open bounds", () => {
    expect(worldToCell(tiny, 1, 319)).toEqual({ row: 0, col: 0 });
    // A point on the shared edge belongs to the cell to the east/south.
    expect(worldToCell(tiny, 8, 312)).toEqual({ row: 1, col: 1 });
    expect(worldToCell(tiny, 4, 316)).toEqual({ row: 0, col: 0 });
    expect(worldToCell(tiny, 0, 320)).toEqual({ row: 0, col: 0 });
    // Exactly on the south-east domain edge is outside.
    expect(worldToCell(tiny, 480, 100)).toBeNull();
    expect(worldToCell(tiny, 100, 0)).toBeNull();
    expect(worldToCell(tiny, -0.1, 100)).toBeNull();
    expect(worldToCell(tiny, 100, 320.1)).toBeNull();
  });

  it("computes the basemap crop for the grid bbox", () => {
    // Same bbox: the whole 240 x 160 render image covers the 60 x 40 grid.
    expect(basemapCropRect(tiny, tinyRender)).toEqual({
      sx: 0,
      sy: 0,
      sw: 240,
      sh: 160,
    });
    // A grid whose north-west corner is 16 m east and 16 m south of render's.
    const inset: GridLike = { rows: 40, cols: 60, dx: 8, x0: 16, y_top: 304 };
    expect(basemapCropRect(inset, tinyRender)).toEqual({
      sx: 8,
      sy: 8,
      sw: 240,
      sh: 160,
    });
    expect(worldToBasemapPixel(tinyRender, 16, 304)).toEqual({ x: 8, y: 8 });
    expect(worldToBasemapPixel(tinyRender, 480, 0)).toEqual({ x: 240, y: 160 });
  });
});
