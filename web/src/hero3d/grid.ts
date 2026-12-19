/** Grid helpers for the 3D view (CONTRACTS §1: row 0 = north, col 0 = west). */

export interface GridLike {
  rows: number;
  cols: number;
  dx: number;
  x0: number;
  y_top: number;
}

export interface Raster {
  data: Float32Array;
  rows: number;
  cols: number;
}

/** Mean of each `factor × factor` block; cell centres stay on the same bbox. */
export function downsampleMean(src: Raster, factor: number): Raster {
  if (!Number.isInteger(factor) || factor < 1) {
    throw new Error(`downsample factor must be a positive integer, got ${factor}`);
  }
  if (src.rows % factor !== 0 || src.cols % factor !== 0) {
    throw new Error(
      `grid ${src.rows}×${src.cols} is not divisible by ${factor}`,
    );
  }
  const rows = src.rows / factor;
  const cols = src.cols / factor;
  const data = new Float32Array(rows * cols);
  const norm = 1 / (factor * factor);
  for (let r = 0; r < rows; r++) {
    for (let c = 0; c < cols; c++) {
      let sum = 0;
      for (let i = 0; i < factor; i++) {
        const base = (r * factor + i) * src.cols + c * factor;
        for (let j = 0; j < factor; j++) {
          sum += src.data[base + j]!;
        }
      }
      data[r * cols + c] = sum * norm;
    }
  }
  return { data, rows, cols };
}

export function readFloat32Grid(
  buffer: ArrayBuffer,
  rows: number,
  cols: number,
  name: string,
): Float32Array {
  const expected = rows * cols * 4;
  if (buffer.byteLength !== expected) {
    throw new Error(
      `${name}: expected ${expected} bytes for ${rows}×${cols} float32, got ${buffer.byteLength}`,
    );
  }
  const view = new DataView(buffer);
  const out = new Float32Array(rows * cols);
  for (let k = 0; k < out.length; k++) {
    out[k] = view.getFloat32(k * 4, true);
  }
  return out;
}

/**
 * Bilinear sample between cell centres of a raster laid over `grid`'s bbox
 * (cell size = bbox width / raster cols). Returns null outside the bbox;
 * inside it, positions beyond the outermost centres clamp to the edge.
 */
export function sampleBilinear(
  raster: Raster,
  grid: GridLike,
  x: number,
  y: number,
): number | null {
  const width = grid.cols * grid.dx;
  const height = grid.rows * grid.dx;
  const fx = (x - grid.x0) / width;
  const fy = (grid.y_top - y) / height;
  if (!(fx >= 0 && fx <= 1 && fy >= 0 && fy <= 1)) {
    return null;
  }
  const cMax = raster.cols - 1;
  const rMax = raster.rows - 1;
  const c = Math.min(Math.max(fx * raster.cols - 0.5, 0), cMax);
  const r = Math.min(Math.max(fy * raster.rows - 0.5, 0), rMax);
  const c0 = Math.floor(c);
  const r0 = Math.floor(r);
  const c1 = Math.min(c0 + 1, cMax);
  const r1 = Math.min(r0 + 1, rMax);
  const tc = c - c0;
  const tr = r - r0;
  const d = raster.data;
  const top = d[r0 * raster.cols + c0]! * (1 - tc) + d[r0 * raster.cols + c1]! * tc;
  const bottom =
    d[r1 * raster.cols + c0]! * (1 - tc) + d[r1 * raster.cols + c1]! * tc;
  return top * (1 - tr) + bottom * tr;
}
