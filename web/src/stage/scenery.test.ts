import * as THREE from "three";
import { describe, expect, it } from "vitest";

import {
  buildScenery,
  decodeContextHeights,
  sceneryBuildingHeight,
  sceneryHeights,
  type SceneryData,
} from "./scenery";

function sampleData(overrides: Partial<SceneryData> = {}): SceneryData {
  return {
    schema_version: 1,
    site_id: "test",
    origin: [0, 0],
    coords: "local",
    attribution: ["© OpenStreetMap contributors"],
    heights: { "1": 7.4, "2": 2.5 },
    trees: [
      [10, 20, 8, 2.4],
      [30, 40, 4, 1.2],
    ],
    roads: [
      {
        class: "secondary",
        width_m: 6.5,
        coords: [
          [0, 0],
          [50, 0],
        ],
      },
    ],
    railways: [
      {
        class: "rail",
        width_m: 3.5,
        coords: [
          [0, 60],
          [60, 60],
        ],
      },
    ],
    bridges: [
      {
        id: "b1",
        name: "Test Bridge",
        kind: "road",
        width_m: 8,
        deck_m_aod: 26,
        coords: [
          [20, 10],
          [20, 50],
        ],
      },
    ],
    context: {
      file: "scenery_context.bin",
      x0: 0,
      y_top: 0,
      dx: 10,
      rows: 4,
      cols: 4,
      base_m: 20,
      scale: 0.1,
      dtype: "int16",
    },
    ...overrides,
  };
}

function contextBytes(rows: number, cols: number): ArrayBuffer {
  const buffer = new ArrayBuffer(rows * cols * 2);
  const view = new DataView(buffer);
  for (let i = 0; i < rows * cols; i++) view.setInt16(i * 2, i, true);
  return buffer;
}

describe("scenery building heights", () => {
  it("maps ids and falls back when absent", () => {
    const data = sampleData();
    const heights = sceneryHeights(data);
    expect(heights.get(1)).toBe(7.4);
    expect(heights.get(2)).toBe(2.5);
    expect(heights.has(99)).toBe(false);
    expect(sceneryBuildingHeight(data, 1, 6)).toBe(7.4);
    expect(sceneryBuildingHeight(data, 99, 6)).toBe(6);
    expect(sceneryBuildingHeight(null, 1, 6)).toBe(6);
  });
});

describe("scenery context heights", () => {
  it("decodes int16 decimetres relative to base", () => {
    const grid = sampleData().context;
    const heights = decodeContextHeights(grid, contextBytes(4, 4));
    expect(heights.length).toBe(16);
    expect(heights[0]).toBeCloseTo(20, 5);
    expect(heights[15]).toBeCloseTo(21.5, 5);
  });

  it("rejects short buffers", () => {
    const grid = sampleData().context;
    expect(() => decodeContextHeights(grid, new ArrayBuffer(4))).toThrow();
  });
});

describe("buildScenery", () => {
  const ctx = {
    demAt: (x: number, z: number) => 20 + x * 0.01 + z * 0.02,
    modelWidth: 20,
    modelHeight: 20,
    context: contextBytes(4, 4),
  };

  it("builds trees, roads, rail, bridge and context hills", () => {
    const data = sampleData();
    const group = buildScenery(data, ctx);

    const trees = group.getObjectByName("scenery:trees") as THREE.InstancedMesh;
    expect(trees).toBeInstanceOf(THREE.InstancedMesh);
    expect(trees.count).toBe(2);
    const matrix = new THREE.Matrix4();
    trees.getMatrixAt(0, matrix);
    const position = new THREE.Vector3();
    const quaternion = new THREE.Quaternion();
    const scale = new THREE.Vector3();
    matrix.decompose(position, quaternion, scale);
    expect(position.x).toBe(10);
    expect(position.z).toBe(20);
    // broadleaf crown centre sits at 55% of the tree height above the terrain
    expect(position.y).toBeCloseTo(20.5 + 8 * 0.55, 4);
    expect(scale.x).toBeCloseTo(2.4, 5);
    expect(scale.y).toBeCloseTo(8 * 0.45, 5);

    const roads = group.getObjectByName("scenery:roads") as THREE.Mesh;
    expect(roads).toBeInstanceOf(THREE.Mesh);
    expect(roads.geometry.getAttribute("position").count).toBeGreaterThan(0);

    const rail = group.getObjectByName("scenery:rail") as THREE.Mesh;
    expect(rail).toBeInstanceOf(THREE.Mesh);

    const bridge = group.getObjectByName("scenery:bridge:b1");
    expect(bridge).toBeInstanceOf(THREE.Group);
    expect((bridge as THREE.Group).children.length).toBeGreaterThan(3);

    const hills = group.getObjectByName("scenery:context") as THREE.Mesh;
    expect(hills).toBeInstanceOf(THREE.Mesh);
    // 3x3 quads, minus the one entirely inside the 20x20 model square
    expect(hills.geometry.getAttribute("position").count).toBe(8 * 6);

    expect((group.userData as { heights: Map<number, number> }).heights.get(1)).toBe(7.4);
  });

  it("runs without context bytes or trees", () => {
    const data = sampleData({ trees: [] });
    const group = buildScenery(data, { ...ctx, context: null });
    expect(group.getObjectByName("scenery:trees")).toBeUndefined();
    expect(group.getObjectByName("scenery:context")).toBeUndefined();
    expect(group.getObjectByName("scenery:roads")).toBeInstanceOf(THREE.Mesh);
  });
});
