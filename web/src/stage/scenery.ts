// Real-world scenery for the 3D stage: instanced trees, roads, the river bridge
// and context hills beyond the model edge. All of it is for orientation only;
// the flood is simulated on the 8 m terrain grid.
//
// Coordinates are local metres: x east of the site grid's west edge, z south
// of its north edge, y = metres AOD. Data comes from
// sitepacks/<site>/web/scenery.json (+ scenery_context.bin), built by
// `breakline site scenery <site>`.
import * as THREE from "three";

import type { DataSource } from "../datasource/types";

export type SceneryXY = [number, number]; // local metres [x, z]
export type SceneryTree = [number, number, number, number]; // x, z, height, radius

export interface SceneryLine {
  class: string;
  width_m: number;
  coords: SceneryXY[];
}

export interface SceneryBridge {
  id: string;
  name: string;
  kind: "road" | "rail" | "foot";
  width_m: number;
  deck_m_aod: number;
  coords: SceneryXY[];
}

export interface SceneryContextGrid {
  file: string;
  x0: number; // local x of the grid's west edge
  y_top: number; // local z of the grid's north edge
  dx: number;
  rows: number;
  cols: number;
  base_m: number;
  scale: number;
  dtype: "int16";
}

export interface SceneryData {
  schema_version: number;
  site_id: string;
  origin: [number, number];
  coords: string;
  attribution: string[];
  heights: Record<string, number>;
  trees: SceneryTree[];
  roads: SceneryLine[];
  railways: SceneryLine[];
  bridges: SceneryBridge[];
  context: SceneryContextGrid;
}

export interface LoadedScenery {
  data: SceneryData;
  context: ArrayBuffer | null;
}

export interface SceneryCtx {
  /** Terrain height (m AOD) at local metres (x, z). */
  demAt: (x: number, z: number) => number;
  /** Extent of the model terrain in local metres. */
  modelWidth: number;
  modelHeight: number;
  /** Raw bytes of scenery_context.bin; hills are skipped when absent. */
  context?: ArrayBuffer | null;
}

export const SCENERY_TREE_COLOUR = "#4a5c3f";
export const SCENERY_TREE_WARM = "#6d7a45";
export const SCENERY_ROAD_COLOUR = "#3f484b";
export const SCENERY_RAIL_COLOUR = "#4a4f52";
export const SCENERY_BRIDGE_COLOUR = "#7d776c";
export const SCENERY_HILL_LOW = "#5f6a58";
export const SCENERY_HILL_HIGH = "#8a8776";

/** Building heights from scenery data, keyed by building id. */
export function sceneryHeights(data: SceneryData): Map<number, number> {
  const map = new Map<number, number>();
  for (const [key, value] of Object.entries(data.heights)) {
    const id = Number(key);
    if (Number.isFinite(id) && Number.isFinite(value)) map.set(id, value);
  }
  return map;
}

/** Height in metres for one building, or the stage's fallback when absent. */
export function sceneryBuildingHeight(
  data: SceneryData | null,
  id: number,
  fallback: number,
): number {
  if (!data) return fallback;
  const value = data.heights[String(id)];
  return typeof value === "number" && Number.isFinite(value) ? value : fallback;
}

/** Decode scenery_context.bin (int16 LE decimetres relative to base_m). */
export function decodeContextHeights(
  grid: SceneryContextGrid,
  bytes: ArrayBuffer,
): Float32Array {
  const expected = grid.rows * grid.cols * 2;
  if (bytes.byteLength < expected) {
    throw new Error(
      `scenery context: expected ${expected} bytes, got ${bytes.byteLength}`,
    );
  }
  const view = new DataView(bytes);
  const out = new Float32Array(grid.rows * grid.cols);
  for (let i = 0; i < out.length; i++) {
    out[i] = grid.base_m + view.getInt16(i * 2, true) * grid.scale;
  }
  return out;
}

/** Fetch scenery.json and its context binary; null when the site has none. */
export async function loadScenery(
  source: DataSource,
  siteId: string,
  signal?: AbortSignal,
): Promise<LoadedScenery | null> {
  const jsonUrl = source.assetUrl(siteId, "scenery.json");
  const response = await fetch(jsonUrl, { signal });
  if (!response.ok) return null;
  const data = (await response.json()) as SceneryData;
  let context: ArrayBuffer | null = null;
  if (data.context?.file) {
    const binResponse = await fetch(source.assetUrl(siteId, data.context.file), {
      signal,
    });
    if (binResponse.ok) context = await binResponse.arrayBuffer();
  }
  return { data, context };
}

function hash01(i: number): number {
  const s = Math.sin(i * 91.7) * 1e4;
  return s - Math.floor(s);
}

function densify(coords: SceneryXY[], step: number): SceneryXY[] {
  const out: SceneryXY[] = [];
  for (let i = 0; i < coords.length - 1; i++) {
    const [x1, z1] = coords[i]!;
    const [x2, z2] = coords[i + 1]!;
    const n = Math.max(1, Math.ceil(Math.hypot(x2 - x1, z2 - z1) / step));
    for (let s = 0; s < n; s++) {
      out.push([x1 + ((x2 - x1) * s) / n, z1 + ((z2 - z1) * s) / n]);
    }
  }
  if (coords.length) out.push(coords[coords.length - 1]!);
  return out;
}

function ribbonGeometry(
  coords: SceneryXY[],
  width: number,
  yAt: (x: number, z: number) => number,
  step = 4,
): THREE.BufferGeometry | null {
  const pts = densify(coords, step);
  if (pts.length < 2) return null;
  const positions: number[] = [];
  const indices: number[] = [];
  for (let i = 0; i < pts.length; i++) {
    const prev = pts[Math.max(0, i - 1)]!;
    const next = pts[Math.min(pts.length - 1, i + 1)]!;
    let tx = next[0] - prev[0];
    let tz = next[1] - prev[1];
    const len = Math.hypot(tx, tz) || 1;
    tx /= len;
    tz /= len;
    const nx = (-tz * width) / 2;
    const nz = (tx * width) / 2;
    const [x, z] = pts[i]!;
    const y = yAt(x, z);
    positions.push(x + nx, y, z + nz, x - nx, y, z - nz);
    if (i > 0) {
      const a = (i - 1) * 2;
      indices.push(a, a + 2, a + 1, a + 1, a + 2, a + 3);
    }
  }
  const geo = new THREE.BufferGeometry();
  geo.setAttribute("position", new THREE.Float32BufferAttribute(positions, 3));
  geo.setIndex(indices);
  geo.computeVertexNormals();
  return geo;
}

function mergeInto(
  target: THREE.BufferGeometry,
  geo: THREE.BufferGeometry,
): void {
  // Collect non-indexed geometry pieces to merge without BufferGeometryUtils.
  const nonIndexed = geo.index ? geo.toNonIndexed() : geo;
  const pos = nonIndexed.getAttribute("position");
  const existing = target.getAttribute("position");
  const merged = new Float32Array(
    (existing ? existing.count * 3 : 0) + pos.count * 3,
  );
  if (existing) merged.set(existing.array as Float32Array, 0);
  merged.set(pos.array as Float32Array, existing ? existing.count * 3 : 0);
  target.setAttribute("position", new THREE.BufferAttribute(merged, 3));
}

function buildTrees(data: SceneryData, demAt: SceneryCtx["demAt"]): THREE.Object3D | null {
  if (!data.trees.length) return null;
  // Broadleaf crown: a rounded low-poly blob (icosahedron) with unit radius,
  // scaled per tree and turned about its axis so neighbours don't match.
  const crown = new THREE.IcosahedronGeometry(1, 1);
  const material = new THREE.MeshStandardMaterial({
    color: "#ffffff",
    roughness: 1,
    metalness: 0,
    flatShading: true,
  });
  const mesh = new THREE.InstancedMesh(crown, material, data.trees.length);
  mesh.name = "scenery:trees";
  mesh.castShadow = true;
  const base = new THREE.Color(SCENERY_TREE_COLOUR);
  const warm = new THREE.Color(SCENERY_TREE_WARM);
  const tint = new THREE.Color();
  const matrix = new THREE.Matrix4();
  const position = new THREE.Vector3();
  const scale = new THREE.Vector3();
  const quaternion = new THREE.Quaternion();
  const up = new THREE.Vector3(0, 1, 0);
  data.trees.forEach(([x, z, height, radius], i) => {
    const ground = demAt(x, z);
    // The crown is an ellipsoid from ~10% to 100% of the tree height; the
    // trunk below it is implied.
    const semiHeight = height * 0.45;
    position.set(x, ground + height * 0.55, z);
    scale.set(radius, semiHeight, radius);
    quaternion.setFromAxisAngle(up, hash01(i + 17) * Math.PI * 2);
    matrix.compose(position, quaternion, scale);
    mesh.setMatrixAt(i, matrix);
    tint
      .copy(base)
      .lerp(warm, hash01(i + 5) * 0.6)
      .multiplyScalar(0.8 + hash01(i) * 0.4);
    mesh.setColorAt(i, tint);
  });
  mesh.instanceMatrix.needsUpdate = true;
  if (mesh.instanceColor) mesh.instanceColor.needsUpdate = true;
  mesh.computeBoundingSphere();
  return mesh;
}

function buildLines(
  name: string,
  lines: SceneryLine[],
  colour: string,
  demAt: SceneryCtx["demAt"],
  lift: number,
): THREE.Mesh | null {
  if (!lines.length) return null;
  const merged = new THREE.BufferGeometry();
  for (const line of lines) {
    const geo = ribbonGeometry(line.coords, line.width_m, (x, z) => demAt(x, z) + lift);
    if (geo) mergeInto(merged, geo);
  }
  if (!merged.getAttribute("position")?.count) return null;
  merged.computeVertexNormals();
  const mesh = new THREE.Mesh(
    merged,
    new THREE.MeshStandardMaterial({
      color: colour,
      roughness: 0.95,
      metalness: 0,
      polygonOffset: true,
      polygonOffsetFactor: -1,
      polygonOffsetUnits: -1,
    }),
  );
  mesh.name = name;
  mesh.receiveShadow = true;
  return mesh;
}

function buildBridge(bridge: SceneryBridge, demAt: SceneryCtx["demAt"]): THREE.Group {
  const group = new THREE.Group();
  group.name = `scenery:bridge:${bridge.id}`;
  const material = new THREE.MeshStandardMaterial({
    color: SCENERY_BRIDGE_COLOUR,
    roughness: 0.9,
    metalness: 0,
    side: THREE.DoubleSide,
  });
  const pts = densify(bridge.coords, 3);
  if (pts.length < 2) return group;
  const deckY = bridge.deck_m_aod;
  const thickness = 0.9;

  // Deck: top ribbon, underside ribbon and two side walls.
  const deck = ribbonGeometry(bridge.coords, bridge.width_m, () => deckY, 3);
  if (deck) {
    const top = new THREE.Mesh(deck, material);
    top.castShadow = true;
    top.receiveShadow = true;
    group.add(top);
  }
  const underside = ribbonGeometry(
    bridge.coords,
    bridge.width_m,
    () => deckY - thickness,
    3,
  );
  if (underside) group.add(new THREE.Mesh(underside, material));

  // Side walls of the deck.
  for (const side of [-1, 1]) {
    const positions: number[] = [];
    for (let i = 0; i < pts.length; i++) {
      const prev = pts[Math.max(0, i - 1)]!;
      const next = pts[Math.min(pts.length - 1, i + 1)]!;
      let tx = next[0] - prev[0];
      let tz = next[1] - prev[1];
      const len = Math.hypot(tx, tz) || 1;
      tx /= len;
      tz /= len;
      const nx = (-tz * side * bridge.width_m) / 2;
      const nz = (tx * side * bridge.width_m) / 2;
      const [x, z] = pts[i]!;
      positions.push(x + nx, deckY, z + nz, x + nx, deckY - thickness, z + nz);
    }
    const geo = new THREE.BufferGeometry();
    geo.setAttribute("position", new THREE.Float32BufferAttribute(positions, 3));
    const indices: number[] = [];
    for (let i = 0; i < pts.length - 1; i++) {
      const a = i * 2;
      indices.push(a, a + 1, a + 2, a + 1, a + 3, a + 2);
    }
    geo.setIndex(indices);
    geo.computeVertexNormals();
    group.add(new THREE.Mesh(geo, material));
  }

  // Arches: spans along the bridge with piers and curved masonry side walls.
  let length = 0;
  for (let i = 1; i < pts.length; i++) {
    const a = pts[i - 1]!;
    const b = pts[i]!;
    length += Math.hypot(b[0] - a[0], b[1] - a[1]);
  }
  const spans = Math.max(1, Math.round(length / 18));
  const span = length / spans;
  const spanPoints = (s: number): { x: number; z: number; tx: number; tz: number } => {
    let travelled = Math.max(0, Math.min(length, s * length));
    for (let i = 1; i < pts.length; i++) {
      const a = pts[i - 1]!;
      const b = pts[i]!;
      const seg = Math.hypot(b[0] - a[0], b[1] - a[1]);
      if (travelled <= seg || i === pts.length - 1) {
        const t = seg > 0 ? Math.min(1, travelled / seg) : 0;
        return {
          x: a[0] + (b[0] - a[0]) * t,
          z: a[1] + (b[1] - a[1]) * t,
          tx: (b[0] - a[0]) / (seg || 1),
          tz: (b[1] - a[1]) / (seg || 1),
        };
      }
      travelled -= seg;
    }
    const p = pts[pts.length - 1]!;
    return { x: p[0], z: p[1], tx: 1, tz: 0 };
  };

  for (let k = 0; k <= spans; k++) {
    const at = spanPoints((k * span) / length);
    const ground = demAt(at.x, at.z);
    const pierH = Math.max(0.5, deckY - thickness - ground);
    if (k > 0 && k < spans) {
      const pier = new THREE.Mesh(
        new THREE.BoxGeometry(1.4, pierH, bridge.width_m * 0.85),
        material,
      );
      pier.position.set(at.x, ground + pierH / 2, at.z);
      pier.rotation.y = Math.atan2(-at.tz, at.tx);
      group.add(pier);
    }
  }
  const archSegments = 8;
  for (let k = 0; k < spans; k++) {
    for (const side of [-1, 1]) {
      const positions: number[] = [];
      const indices: number[] = [];
      for (let s = 0; s <= archSegments; s++) {
        const u = s / archSegments;
        const along = (k + u) * span;
        const at = spanPoints(along / length);
        const nx = (-at.tz * side * bridge.width_m) / 2;
        const nz = (at.tx * side * bridge.width_m) / 2;
        const ground = demAt(at.x, at.z);
        const springY = ground + 0.4;
        const topY = deckY - thickness;
        // Arch soffit rises from the piers to the deck at mid-span.
        const y = springY + (topY - springY) * Math.sin(Math.PI * u);
        positions.push(at.x + nx, topY, at.z + nz, at.x + nx, y, at.z + nz);
        if (s > 0) {
          const a = (s - 1) * 2;
          indices.push(a, a + 1, a + 2, a + 1, a + 3, a + 2);
        }
      }
      const geo = new THREE.BufferGeometry();
      geo.setAttribute("position", new THREE.Float32BufferAttribute(positions, 3));
      geo.setIndex(indices);
      geo.computeVertexNormals();
      group.add(new THREE.Mesh(geo, material));
    }
  }
  return group;
}

function buildContextHills(
  grid: SceneryContextGrid,
  bytes: ArrayBuffer,
  modelWidth: number,
  modelHeight: number,
): THREE.Mesh | null {
  const heights = decodeContextHeights(grid, bytes);
  const { rows, cols, dx, x0, y_top } = grid;
  if (rows < 2 || cols < 2) return null;
  const positions: number[] = [];
  const colours: number[] = [];
  const low = new THREE.Color(SCENERY_HILL_LOW);
  const high = new THREE.Color(SCENERY_HILL_HIGH);
  const colour = new THREE.Color();
  const vertexY = (r: number, c: number) => heights[r * cols + c] ?? grid.base_m;
  const insideModel = (r: number, c: number) => {
    const x = x0 + (c + 0.5) * dx;
    const z = y_top + (r + 0.5) * dx;
    return x > 0 && x < modelWidth && z > 0 && z < modelHeight;
  };
  const pushVertex = (r: number, c: number) => {
    const x = x0 + (c + 0.5) * dx;
    const z = y_top + (r + 0.5) * dx;
    const y = vertexY(r, c);
    positions.push(x, y, z);
    const t = THREE.MathUtils.smoothstep(y, 45, 120);
    colour.copy(low).lerp(high, t);
    colours.push(colour.r, colour.g, colour.b);
  };
  for (let r = 0; r < rows - 1; r++) {
    for (let c = 0; c < cols - 1; c++) {
      if (
        insideModel(r, c) &&
        insideModel(r + 1, c) &&
        insideModel(r, c + 1) &&
        insideModel(r + 1, c + 1)
      ) {
        continue;
      }
      pushVertex(r, c);
      pushVertex(r + 1, c);
      pushVertex(r, c + 1);
      pushVertex(r, c + 1);
      pushVertex(r + 1, c);
      pushVertex(r + 1, c + 1);
    }
  }
  if (!positions.length) return null;
  const geo = new THREE.BufferGeometry();
  geo.setAttribute("position", new THREE.Float32BufferAttribute(positions, 3));
  geo.setAttribute("color", new THREE.Float32BufferAttribute(colours, 3));
  geo.computeVertexNormals();
  const mesh = new THREE.Mesh(
    geo,
    new THREE.MeshStandardMaterial({
      vertexColors: true,
      roughness: 1,
      metalness: 0,
    }),
  );
  mesh.name = "scenery:context";
  return mesh;
}

/**
 * Build the scenery group in the stage's local frame (x east, z south, y AOD).
 * Missing pieces (no trees, no context bytes) are simply skipped.
 */
export function buildScenery(data: SceneryData, ctx: SceneryCtx): THREE.Group {
  const group = new THREE.Group();
  group.name = "scenery";
  group.userData = {
    siteId: data.site_id,
    heights: sceneryHeights(data),
    attribution: data.attribution,
  };

  const trees = buildTrees(data, ctx.demAt);
  if (trees) group.add(trees);

  const roads = buildLines("scenery:roads", data.roads, SCENERY_ROAD_COLOUR, ctx.demAt, 0.18);
  if (roads) group.add(roads);

  const rail = buildLines(
    "scenery:rail",
    data.railways,
    SCENERY_RAIL_COLOUR,
    ctx.demAt,
    0.22,
  );
  if (rail) group.add(rail);

  for (const bridge of data.bridges) {
    group.add(buildBridge(bridge, ctx.demAt));
  }

  if (ctx.context && data.context) {
    const hills = buildContextHills(
      data.context,
      ctx.context,
      ctx.modelWidth,
      ctx.modelHeight,
    );
    if (hills) group.add(hills);
  }
  return group;
}
