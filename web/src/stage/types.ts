// The persistent 3D stage's interface, shared by every chapter.
export type XY = [number, number]; // site CRS metres (EPSG:27700)
export type BuildingState = "neutral" | "flooded" | "kept" | "newly" | "dim";
export type LineStyle = "defence" | "draft" | "failed" | "feasible" | "unsimulated" | "best";
export interface StageLine {
  id: string;
  coords: XY[];
  style: LineStyle;
  crestAboveGroundM?: number;
  fade?: number; // 0 = full, 1 = gone (older search rounds recede)
}
export interface StageLayer {
  depth: Float32Array | null; // metres on the site's sim grid, row-major; null = river in channel
  ghost?: boolean; // pale "where water reached" film
  buildings: ReadonlyMap<number, BuildingState>; // absent id = neutral
  lines: readonly StageLine[];
}
export type ShotName = "arrival" | "flood" | "sandbox" | "search" | "race" | "plan";
// setCompare swipe `splitX`: a fraction of the stage width when ≤ 1, else CSS pixels from its left edge.
export interface Stage {
  setLayer(layer: StageLayer): void;
  setCompare(
    c:
      | { mode: "swipe"; left: StageLayer; right: StageLayer; splitX: number }
      | { mode: "twin"; left: StageLayer; right: StageLayer }
      | null,
  ): void;
  setOutline(visible: boolean): void;
  setDim(amount: number): void; // 0..1, stage recedes behind dense glass
  flyTo(
    shot: ShotName | { position: [number, number, number]; target: [number, number, number] },
    ms?: number,
  ): Promise<void>;
  pickGround(clientX: number, clientY: number): XY | null;
  pickBuilding(clientX: number, clientY: number): number | null;
  project(xy: XY, zM?: number): { x: number; y: number; visible: boolean };
  subscribe(onFrame: () => void): () => void; // after each rendered frame, for anchored overlays
}
