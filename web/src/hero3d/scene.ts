import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { RoomEnvironment } from "three/examples/jsm/environments/RoomEnvironment.js";
import { LineMaterial } from "three/examples/jsm/lines/LineMaterial.js";
import { LineSegments2 } from "three/examples/jsm/lines/LineSegments2.js";
import { LineSegmentsGeometry } from "three/examples/jsm/lines/LineSegmentsGeometry.js";
import { mergeGeometries } from "three/examples/jsm/utils/BufferGeometryUtils.js";

import {
  CAPTURE_DURATION_S,
  captureKeyframes,
  captureTime,
  type Vec3,
} from "./capture";
import type { HeroBuilding, HeroData, HeroRun } from "./data";
import { defenceSegments } from "./defences";
import { downsampleMean, sampleBilinear, type GridLike, type Raster } from "./grid";
import { elementCrests } from "./runs";
import {
  buildingStatuses,
  STATUS_FLOODED,
  STATUS_PROTECTED,
} from "./status";
import {
  blendDepths,
  DEFAULT_DEPTH_STEP_M,
  DRAW_DEPTH_M,
  frameBlend,
  hiddenWaterZ,
  RAMP_MAX_M,
  RAMP_MIN_M,
  rampAlpha,
  rampColor,
  waterVertexZ,
} from "./water";

export const VERTICAL_EXAGGERATION = 2;
export const MAX_PIXEL_RATIO = 2;
export const TARGET_FPS = 45;
/** Terrain downsample of the 2 m render grid (WEB §7), and the slow-machine fallback. */
export const TERRAIN_FACTOR = 2;
export const TERRAIN_FALLBACK_FACTOR = 4;
const WATER_UPDATE_HZ = 30;
const PLAY_DURATION_S = CAPTURE_DURATION_S;
/** Seconds of rendering before the frame-rate check; the last one is measured. */
const FPS_CHECK_S = 3;
const BUILDING_HEIGHT_M = 6;
const BUILDING_SINK_M = 1;
const OUTLINE_LIFT_M = 0.5;
const COLOR = {
  skyTop: "#5d8fc9",
  skyHorizon: "#d8e6f4",
  fog: "#c9dbec",
  ground: "#bfc2a3",
  building: "#8b949e",
  flooded: "#f85149",
  protected: "#3fb950",
  defence: "#f0883e",
  defenceEdge: "#ffc48a",
  outline: "#ffffff",
} as const;
const DEFENCE_WIDTH_M = { wall: 2, demountable: 2, embankment: 6 } as const;
/** Default orbit distance as a fraction of the scene half-width. */
const VIEW_DISTANCE = 0.55;
const VIEW_DISTANCE_SCHEME = 0.65;
/** OrbitControls: 2.0 is one orbit per 30 s; 0.4 is one per 150 s. */
const AUTO_ORBIT_SPEED = 0.4;
/** Distance fog, in scene half-widths from the camera. */
const FOG_NEAR = 1.6;
const FOG_FAR = 3.6;
const SHADOW_MAP_SIZE = 2048;

export function cappedPixelRatio(devicePixelRatio: number): number {
  return Math.min(devicePixelRatio > 0 ? devicePixelRatio : 1, MAX_PIXEL_RATIO);
}

export type CaptureState = "warmup" | "playing" | "done";

export interface HeroStatus {
  /** Event time, seconds from `Event.start_utc`. */
  time: number;
  start: number;
  end: number;
  playing: boolean;
  fps: number | null;
  contextLost: boolean;
  terrainFactor: number;
  captureState: CaptureState | null;
}

export interface HeroSceneOptions {
  capture: boolean;
  onStatus: (status: HeroStatus) => void;
}

interface Side {
  run: HeroRun;
  water: THREE.Mesh<THREE.BufferGeometry, THREE.Material>;
  depth: Float32Array;
  buildings: THREE.Mesh<THREE.BufferGeometry, THREE.Material>;
  defences: THREE.Group | null;
}

function linearRampLut(): Float32Array {
  const lut = new Float32Array(256 * 4);
  const color = new THREE.Color();
  for (let i = 0; i < 256; i++) {
    const h = RAMP_MIN_M + ((RAMP_MAX_M - RAMP_MIN_M) * i) / 255;
    const [r, g, b] = rampColor(h);
    color.setRGB(r, g, b, THREE.SRGBColorSpace);
    lut[i * 4] = color.r;
    lut[i * 4 + 1] = color.g;
    lut[i * 4 + 2] = color.b;
    lut[i * 4 + 3] = rampAlpha(h);
  }
  return lut;
}

/** Vertical sky gradient for `scene.background` (top → horizon). */
function skyTexture(): THREE.CanvasTexture {
  const canvas = document.createElement("canvas");
  canvas.width = 2;
  canvas.height = 256;
  const ctx = canvas.getContext("2d");
  if (ctx !== null) {
    const gradient = ctx.createLinearGradient(0, 0, 0, canvas.height);
    gradient.addColorStop(0, COLOR.skyTop);
    gradient.addColorStop(1, COLOR.skyHorizon);
    ctx.fillStyle = gradient;
    ctx.fillRect(0, 0, canvas.width, canvas.height);
  }
  const texture = new THREE.CanvasTexture(canvas);
  texture.colorSpace = THREE.SRGBColorSpace;
  return texture;
}

function disposeObject(root: THREE.Object3D): void {
  root.traverse((obj) => {
    const withGeometry = obj as Partial<THREE.Mesh>;
    withGeometry.geometry?.dispose();
    const material = withGeometry.material;
    if (Array.isArray(material)) {
      material.forEach((m) => m.dispose());
    } else {
      material?.dispose();
    }
  });
}

export class HeroScene {
  private readonly renderer: THREE.WebGLRenderer;
  private readonly scene = new THREE.Scene();
  private readonly camera: THREE.PerspectiveCamera;
  private readonly controls: OrbitControls;
  private readonly grid: GridLike;
  private readonly cx: number;
  private readonly cy: number;
  private readonly zRef: number;
  private readonly extent: number;
  private readonly focus: THREE.Vector3;
  private readonly rampLut = linearRampLut();
  private readonly hiddenZ: Float32Array;
  private readonly terrainMaterial: THREE.MeshStandardMaterial;
  private readonly outlineMaterial: LineMaterial;
  private readonly environment: THREE.Texture;
  private readonly sky: THREE.CanvasTexture;
  private readonly sides: Side[];
  private readonly resizeObserver: ResizeObserver;
  private readonly curve: THREE.CatmullRomCurve3 | null;
  private terrain: THREE.Mesh | null = null;
  private terrainRaster: Raster | null = null;
  private outline: LineSegments2 | null = null;
  private terrainFactor = TERRAIN_FACTOR;

  private readonly start: number;
  private readonly end: number;
  private time: number;
  private playing: boolean;
  private split = 0.5;
  private raf = 0;
  private lastNow: number | null = null;
  private lastWaterTick = -1;
  private waterDirty = true;
  private elapsedS = 0;
  private fpsWindowStart: number | null = null;
  private fpsFrames = 0;
  private fps: number | null = null;
  private fpsChecked = false;
  /** Capture playback starts once the frame-rate check (and any fallback) is done. */
  private captureStartS: number | null = null;
  private contextLost = false;
  private captureState: CaptureState | null;
  private lastStatusAt = 0;
  private disposed = false;

  static async create(
    container: HTMLElement,
    data: HeroData,
    options: HeroSceneOptions,
  ): Promise<HeroScene> {
    const texture = await new THREE.TextureLoader().loadAsync(data.basemapUrl);
    texture.colorSpace = THREE.SRGBColorSpace;
    return new HeroScene(container, data, options, texture);
  }

  private constructor(
    private readonly container: HTMLElement,
    private readonly data: HeroData,
    private readonly options: HeroSceneOptions,
    basemap: THREE.Texture,
  ) {
    const { manifest } = data;
    this.grid = manifest.grid;
    const width = this.grid.cols * this.grid.dx;
    const height = this.grid.rows * this.grid.dx;
    this.cx = this.grid.x0 + width / 2;
    this.cy = this.grid.y_top - height / 2;
    this.extent = Math.max(width, height) / 2;
    let zMin = Infinity;
    for (const z of data.demRender) {
      if (z < zMin) zMin = z;
    }
    this.zRef = zMin;
    this.hiddenZ = hiddenWaterZ(
      { data: data.demSim, rows: this.grid.rows, cols: this.grid.cols },
      {
        data: data.demRender,
        rows: manifest.render_grid.rows,
        cols: manifest.render_grid.cols,
      },
    );

    this.renderer = new THREE.WebGLRenderer({ antialias: true });
    this.renderer.setPixelRatio(cappedPixelRatio(window.devicePixelRatio));
    this.renderer.outputColorSpace = THREE.SRGBColorSpace;
    this.renderer.toneMapping = THREE.ACESFilmicToneMapping;
    this.renderer.toneMappingExposure = 0.95;
    this.renderer.shadowMap.enabled = true;
    this.renderer.shadowMap.type = THREE.PCFShadowMap;
    this.renderer.domElement.style.display = "block";
    this.renderer.domElement.style.width = "100%";
    this.renderer.domElement.style.height = "100%";
    container.appendChild(this.renderer.domElement);

    // Image-based lighting from the standard room environment, then freed.
    const pmrem = new THREE.PMREMGenerator(this.renderer);
    const room = new RoomEnvironment();
    this.environment = pmrem.fromScene(room, 0.04).texture;
    room.dispose();
    pmrem.dispose();
    this.scene.environment = this.environment;
    this.scene.environmentIntensity = 0.08;

    this.sky = skyTexture();
    this.scene.background = this.sky;
    this.scene.fog = new THREE.Fog(
      COLOR.fog,
      FOG_NEAR * this.extent,
      FOG_FAR * this.extent,
    );
    this.scene.add(new THREE.HemisphereLight("#e6eefc", "#5b5348", 0.3));
    const sun = new THREE.DirectionalLight("#fff4e0", 1.8);
    sun.position.set(0.9 * this.extent, 1.1 * this.extent, 0.7 * this.extent);
    sun.castShadow = true;
    sun.shadow.mapSize.set(SHADOW_MAP_SIZE, SHADOW_MAP_SIZE);
    const reach = this.extent * 1.3;
    sun.shadow.camera.left = -reach;
    sun.shadow.camera.right = reach;
    sun.shadow.camera.top = reach;
    sun.shadow.camera.bottom = -reach;
    sun.shadow.camera.near = 0.1;
    sun.shadow.camera.far = this.extent * 5;
    sun.shadow.bias = -0.0005;
    this.scene.add(sun);

    this.terrainMaterial = new THREE.MeshStandardMaterial({
      map: basemap,
      roughness: 1,
      metalness: 0,
    });
    // Ground plane below the terrain edge so no sky shows under the land.
    const groundSize = this.extent * 16;
    const ground = new THREE.Mesh(
      new THREE.PlaneGeometry(groundSize, groundSize),
      new THREE.MeshStandardMaterial({
        color: COLOR.ground,
        roughness: 1,
        metalness: 0,
      }),
    );
    ground.rotation.x = -Math.PI / 2;
    ground.position.y = this.toSceneY(this.lowestEdgeZ());
    this.scene.add(ground);
    this.outlineMaterial = new LineMaterial({
      color: COLOR.outline,
      linewidth: 2,
      dashed: true,
      dashSize: 14,
      gapSize: 9,
    });
    this.buildTerrain(TERRAIN_FACTOR);

    const buildingGeometry = this.buildBuildingGeometry(data.buildings);
    const buildingMaterial = new THREE.MeshStandardMaterial({
      vertexColors: true,
      roughness: 0.8,
    });
    const waterMaterial = new THREE.MeshPhysicalMaterial({
      color: 0xffffff,
      vertexColors: true,
      roughness: 0.15,
      metalness: 0,
      transparent: true,
      depthWrite: false,
    });
    const runs: [HeroRun, HeroRun | null][] = [
      [data.primary, data.primaryReference],
    ];
    if (data.compare !== null) {
      runs.push([data.compare, data.compareReference]);
    }
    this.sides = runs.map(([run, reference]) =>
      this.buildSide(
        run,
        reference,
        buildingGeometry,
        buildingMaterial,
        waterMaterial,
      ),
    );

    // Look at the shown scheme's defences when there are any, else the town.
    const schemeDefences = this.sides[this.sides.length - 1]?.defences ?? null;
    this.focus =
      schemeDefences === null
        ? this.townFocus()
        : new THREE.Box3().setFromObject(schemeDefences).getCenter(new THREE.Vector3());
    this.camera = new THREE.PerspectiveCamera(40, 1, 1, this.extent * 20);
    // Default oblique view from the south-east (x east, z south), close enough
    // that the town and the shown scheme fill the frame.
    const distance = (schemeDefences === null ? VIEW_DISTANCE : VIEW_DISTANCE_SCHEME) * this.extent;
    const direction = new THREE.Vector3(0.8, 0.7, 0.9).normalize();
    this.camera.position.copy(this.focus).addScaledVector(direction, distance);
    this.controls = new OrbitControls(this.camera, this.renderer.domElement);
    this.controls.target.copy(this.focus);
    // Damping stores angular momentum. Only manual gestures should coast.
    this.controls.enableDamping = false;
    this.controls.maxPolarAngle = Math.PI * 0.48;
    this.controls.autoRotateSpeed = AUTO_ORBIT_SPEED;
    this.controls.addEventListener("start", this.stopAutoOrbit);
    this.controls.update();

    const window0 = data.primary.window;
    const times = data.primary.frames.header.frame_times_s;
    this.start = window0.start_s;
    this.end = window0.start_s + (times[times.length - 1] ?? 0);
    this.time = this.start;
    this.captureState = options.capture ? "warmup" : null;
    this.playing = !options.capture;
    if (options.capture) {
      this.controls.enabled = false;
      const keys = captureKeyframes(
        [this.focus.x, this.focus.y, this.focus.z],
        this.extent,
      );
      this.curve = new THREE.CatmullRomCurve3(
        keys.map((k: Vec3) => new THREE.Vector3(...k)),
      );
      this.placeCaptureCamera(0);
    } else {
      this.curve = null;
      this.controls.autoRotate = true;
    }

    const canvas = this.renderer.domElement;
    canvas.addEventListener("webglcontextlost", this.onContextLost);
    canvas.addEventListener("webglcontextrestored", this.onContextRestored);
    this.resizeObserver = new ResizeObserver(() => this.resize());
    this.resizeObserver.observe(container);
    this.resize();
    this.raf = requestAnimationFrame(this.frame);  }

  // ---------------------------------------------------------------- public

  play(): void {
    if (this.captureState === null) {
      if (this.time >= this.end) {
        this.time = this.start;
      }
      this.playing = true;
      this.emitStatus(true);
    }
  }

  pause(): void {
    this.stopAutoOrbit();
    this.playing = false;
    this.emitStatus(true);
  }

  seek(time: number): void {
    this.stopAutoOrbit();
    this.time = Math.min(Math.max(time, this.start), this.end);
    this.waterDirty = true;
    this.emitStatus(true);
  }

  setSplit(fraction: number): void {
    this.split = Math.min(Math.max(fraction, 0), 1);
  }

  dispose(): void {
    this.disposed = true;
    cancelAnimationFrame(this.raf);
    this.resizeObserver.disconnect();
    const canvas = this.renderer.domElement;
    canvas.removeEventListener("webglcontextlost", this.onContextLost);
    canvas.removeEventListener("webglcontextrestored", this.onContextRestored);
    this.controls.removeEventListener("start", this.stopAutoOrbit);
    this.controls.dispose();
    disposeObject(this.scene);
    this.terrainMaterial.map?.dispose();
    this.environment.dispose();
    this.sky.dispose();
    this.renderer.dispose();
    // Free the context now; browsers cap live WebGL contexts (about 16).
    this.renderer.forceContextLoss();
    canvas.remove();
  }

  // ------------------------------------------------------------- geometry

  private toSceneY(zMAod: number): number {
    return (zMAod - this.zRef) * VERTICAL_EXAGGERATION;
  }

  /** Lowest elevation (m AOD) on the perimeter of the 2 m render grid. */
  private lowestEdgeZ(): number {
    const { demRender, manifest } = this.data;
    const { rows, cols } = manifest.render_grid;
    let low = Infinity;
    const take = (r: number, c: number): void => {
      const z = demRender[r * cols + c]!;
      if (z < low) low = z;
    };
    for (let c = 0; c < cols; c++) {
      take(0, c);
      take(rows - 1, c);
    }
    for (let r = 0; r < rows; r++) {
      take(r, 0);
      take(r, cols - 1);
    }
    return low;
  }

  /** Terrain mesh from dem_2m.bin downsampled by `factor`, draped with the basemap. */
  private buildTerrain(factor: number): void {
    const { manifest, demRender } = this.data;
    const render = manifest.render_grid;
    const raster = downsampleMean(
      { data: demRender, rows: render.rows, cols: render.cols },
      factor,
    );
    const cell = render.dx * factor;
    const geometry = new THREE.PlaneGeometry(
      (raster.cols - 1) * cell,
      (raster.rows - 1) * cell,
      raster.cols - 1,
      raster.rows - 1,
    );
    geometry.rotateX(-Math.PI / 2);
    // Plane vertices run row-major from the north-west corner, like the DEM.
    const position = geometry.getAttribute("position") as THREE.BufferAttribute;
    const uv = geometry.getAttribute("uv") as THREE.BufferAttribute;
    const width = this.grid.cols * this.grid.dx;
    const height = this.grid.rows * this.grid.dx;
    for (let r = 0; r < raster.rows; r++) {
      for (let c = 0; c < raster.cols; c++) {
        const k = r * raster.cols + c;
        position.setY(k, this.toSceneY(raster.data[k]!));
        uv.setXY(k, ((c + 0.5) * cell) / width, 1 - ((r + 0.5) * cell) / height);
      }
    }
    geometry.computeVertexNormals();

    if (this.terrain !== null) {
      this.scene.remove(this.terrain);
      this.terrain.geometry.dispose();
    }
    this.terrain = new THREE.Mesh(geometry, this.terrainMaterial);
    this.terrain.receiveShadow = true;
    this.terrainRaster = raster;
    this.terrainFactor = factor;
    this.scene.add(this.terrain);
    this.buildOutline();
    // Defences sample the displayed terrain: rebuild them after a fallback.
    // (Unset during the first build, from the constructor.)
    (this.sides as Side[] | undefined)?.forEach((side) => {
      if (side.defences !== null) {
        this.scene.remove(side.defences);
        disposeObject(side.defences);
      }
      side.defences = this.buildDefences(side.run);
      if (side.defences !== null) this.scene.add(side.defences);
    });
  }

  private sampleTerrain(x: number, y: number): number | null {
    return this.terrainRaster === null
      ? null
      : sampleBilinear(this.terrainRaster, this.grid, x, y);
  }

  /** Recorded outline, draped 0.5 m above the displayed terrain. */
  private buildOutline(): void {
    if (this.outline !== null) {
      this.scene.remove(this.outline);
      this.outline.geometry.dispose();
      this.outline = null;
    }
    const polygons = this.data.outline;
    if (polygons === null || this.terrainRaster === null) {
      return;
    }
    const step = (this.grid.cols * this.grid.dx) / this.terrainRaster.cols;
    const points: number[] = [];
    const push = (x: number, y: number): boolean => {
      const z = this.sampleTerrain(x, y);
      if (z === null) return false;
      points.push(x - this.cx, this.toSceneY(z + OUTLINE_LIFT_M), -(y - this.cy));
      return true;
    };
    const segments: number[] = [];
    for (const polygon of polygons) {
      for (const ring of polygon) {
        for (let i = 0; i + 1 < ring.length; i++) {
          const [ax, ay] = ring[i]!;
          const [bx, by] = ring[i + 1]!;
          const n = Math.max(1, Math.ceil(Math.hypot(bx - ax, by - ay) / step));
          for (let s = 0; s < n; s++) {
            const t0 = s / n;
            const t1 = (s + 1) / n;
            points.length = 0;
            if (
              push(ax + (bx - ax) * t0, ay + (by - ay) * t0) &&
              push(ax + (bx - ax) * t1, ay + (by - ay) * t1)
            ) {
              segments.push(...points);
            }
          }
        }
      }
    }
    const geometry = new LineSegmentsGeometry();
    geometry.setPositions(segments);
    this.outline = new LineSegments2(geometry, this.outlineMaterial);
    this.outline.computeLineDistances();
    this.scene.add(this.outline);
  }

  /** Units-weighted centre of the buildings, on the terrain. */
  private townFocus(): THREE.Vector3 {
    let sx = 0;
    let sy = 0;
    let w = 0;
    for (const b of this.data.buildings) {
      const first = b.polygons[0]?.[0]?.[0];
      if (first === undefined || b.units <= 0) continue;
      sx += first[0] * b.units;
      sy += first[1] * b.units;
      w += b.units;
    }
    const x = w > 0 ? sx / w : this.cx;
    const y = w > 0 ? sy / w : this.cy;
    const z = this.sampleTerrain(x, y) ?? this.zRef;
    return new THREE.Vector3(x - this.cx, this.toSceneY(z), -(y - this.cy));
  }

  /** All footprints extruded 6 m above `ground_m_aod`, merged; returns per-building vertex ranges in userData. */
  private buildBuildingGeometry(buildings: HeroBuilding[]): THREE.BufferGeometry {
    const parts: THREE.BufferGeometry[] = [];
    const ranges: [number, number][] = [];
    let offset = 0;
    for (const b of buildings) {
      let count = 0;
      for (const polygon of b.polygons) {
        const [outer, ...holes] = polygon;
        if (outer === undefined || outer.length < 4) continue;
        const toVec = ([x, y]: [number, number]) =>
          new THREE.Vector2(x - this.cx, y - this.cy);
        const shape = new THREE.Shape(outer.map(toVec));
        shape.holes = holes.map((ring) => new THREE.Path(ring.map(toVec)));
        const geometry = new THREE.ExtrudeGeometry(shape, {
          depth: (BUILDING_HEIGHT_M + BUILDING_SINK_M) * VERTICAL_EXAGGERATION,
          bevelEnabled: false,
        });
        geometry.rotateX(-Math.PI / 2);
        geometry.translate(0, this.toSceneY(b.ground_m_aod - BUILDING_SINK_M), 0);
        geometry.clearGroups();
        geometry.deleteAttribute("uv");
        count += geometry.getAttribute("position").count;
        parts.push(geometry);
      }
      ranges.push([offset, count]);
      offset += count;
    }
    const merged =
      parts.length > 0
        ? (mergeGeometries(parts, false) ?? new THREE.BufferGeometry())
        : new THREE.BufferGeometry();
    parts.forEach((p) => p.dispose());
    merged.userData.ranges = ranges;
    return merged;
  }

  private buildSide(
    run: HeroRun,
    reference: HeroRun | null,
    buildingGeometry: THREE.BufferGeometry,
    buildingMaterial: THREE.Material,
    waterMaterial: THREE.Material,
  ): Side {
    const { grid } = this;
    // Water: one vertex per simulation cell centre.
    const water = new THREE.PlaneGeometry(
      (grid.cols - 1) * grid.dx,
      (grid.rows - 1) * grid.dx,
      grid.cols - 1,
      grid.rows - 1,
    );
    water.rotateX(-Math.PI / 2);
    water.deleteAttribute("uv");
    const n = grid.rows * grid.cols;
    const normals = water.getAttribute("normal") as THREE.BufferAttribute;
    for (let k = 0; k < n; k++) normals.setXYZ(k, 0, 1, 0);
    const position = water.getAttribute("position") as THREE.BufferAttribute;
    position.setUsage(THREE.DynamicDrawUsage);
    // RGBA: depth ramp colour plus depth-dependent opacity (vertex alphas).
    const color = new THREE.BufferAttribute(new Float32Array(n * 4), 4);
    color.setUsage(THREE.DynamicDrawUsage);
    water.setAttribute("color", color);
    const waterMesh = new THREE.Mesh(water, waterMaterial);
    waterMesh.frustumCulled = false;
    waterMesh.renderOrder = 1;
    this.scene.add(waterMesh);

    // Buildings: shared positions, colours by this run's status.
    const geometry = new THREE.BufferGeometry();
    for (const name of ["position", "normal"]) {
      const attribute = buildingGeometry.getAttribute(name);
      if (attribute !== undefined) geometry.setAttribute(name, attribute);
    }
    const ranges = buildingGeometry.userData.ranges as [number, number][];
    const vertexCount = buildingGeometry.getAttribute("position")?.count ?? 0;
    const colors = new Float32Array(vertexCount * 3);
    // Older logs carry no per-building status: leave every building grey.
    const flooded = run.record.flooded_buildings;
    const statuses =
      flooded === undefined || flooded === null
        ? new Uint8Array(this.data.buildings.length)
        : buildingStatuses(
            this.data.buildings.map((b) => b.units),
            flooded,
            reference?.record.flooded_buildings ?? null,
          );
    const palette = {
      none: new THREE.Color(COLOR.building),
      flooded: new THREE.Color(COLOR.flooded),
      protected: new THREE.Color(COLOR.protected),
    };
    ranges.forEach(([start, count], i) => {
      const status = statuses[i];
      const c =
        status === STATUS_FLOODED
          ? palette.flooded
          : status === STATUS_PROTECTED
            ? palette.protected
            : palette.none;
      for (let v = start; v < start + count; v++) {
        colors[v * 3] = c.r;
        colors[v * 3 + 1] = c.g;
        colors[v * 3 + 2] = c.b;
      }
    });
    geometry.setAttribute("color", new THREE.BufferAttribute(colors, 3));
    const buildings = new THREE.Mesh(geometry, buildingMaterial);
    buildings.castShadow = true;
    buildings.receiveShadow = true;
    this.scene.add(buildings);

    const defences = this.buildDefences(run);
    if (defences !== null) this.scene.add(defences);

    return {
      run,
      water: waterMesh,
      depth: new Float32Array(n),
      buildings,
      defences,
    };
  }

  /** Orange boxes from ground to crest per element line segment. */
  private buildDefences(run: HeroRun): THREE.Group | null {
    const stats = run.geometry.element_stats ?? [];
    if (stats.length === 0) return null;
    const segments = defenceSegments(
      stats,
      elementCrests(run.geometry.scheme),
      (x, y) => this.sampleTerrain(x, y),
    );
    if (segments.length === 0) return null;
    const boxes: THREE.BufferGeometry[] = [];
    const edges: THREE.BufferGeometry[] = [];
    for (const s of segments) {
      const length = Math.hypot(s.bx - s.ax, s.by - s.ay);
      const height = this.toSceneY(s.top) - this.toSceneY(s.bottom);
      const box = new THREE.BoxGeometry(length, height, DEFENCE_WIDTH_M[s.kind]);
      box.rotateY(Math.atan2(s.by - s.ay, s.bx - s.ax));
      box.translate(
        (s.ax + s.bx) / 2 - this.cx,
        this.toSceneY(s.bottom) + height / 2,
        -((s.ay + s.by) / 2 - this.cy),
      );
      edges.push(new THREE.EdgesGeometry(box));
      box.deleteAttribute("uv");
      boxes.push(box);
    }
    const group = new THREE.Group();
    const boxGeometry = mergeGeometries(boxes, false);
    const edgeGeometry = mergeGeometries(edges, false);
    boxes.forEach((g) => g.dispose());
    edges.forEach((g) => g.dispose());
    if (boxGeometry !== null) {
      const mesh = new THREE.Mesh(
        boxGeometry,
        new THREE.MeshStandardMaterial({
          color: COLOR.defence,
          emissive: COLOR.defence,
          emissiveIntensity: 0.35,
          roughness: 0.6,
        }),
      );
      mesh.castShadow = true;
      mesh.receiveShadow = true;
      group.add(mesh);
    }
    if (edgeGeometry !== null) {
      group.add(
        new THREE.LineSegments(
          edgeGeometry,
          new THREE.LineBasicMaterial({ color: COLOR.defenceEdge }),
        ),
      );
    }
    return group;
  }

  // ------------------------------------------------------------- animation

  private updateWater(): void {
    const { demSim } = this.data;
    const lut = this.rampLut;
    const scale = 255 / (RAMP_MAX_M - RAMP_MIN_M);
    for (const side of this.sides) {
      const { frames, window } = side.run;
      const blend = frameBlend(frames.header.frame_times_s, this.time - window.start_s);
      blendDepths(
        frames.frames[blend.i0]!,
        frames.frames[blend.i1]!,
        blend.a,
        frames.header.depth_step_m ?? DEFAULT_DEPTH_STEP_M,
        side.depth,
      );
      const geometry = side.water.geometry;
      const position = geometry.getAttribute("position") as THREE.BufferAttribute;
      const color = geometry.getAttribute("color") as THREE.BufferAttribute;
      const pos = position.array as Float32Array;
      const col = color.array as Float32Array;
      const depth = side.depth;
      for (let k = 0; k < depth.length; k++) {
        const h = depth[k]!;
        pos[k * 3 + 1] = this.toSceneY(waterVertexZ(demSim[k]!, h, this.hiddenZ[k]!));
        if (h >= DRAW_DEPTH_M) {
          const i = Math.min(255, Math.max(0, Math.round((h - RAMP_MIN_M) * scale))) * 4;
          col[k * 4] = lut[i]!;
          col[k * 4 + 1] = lut[i + 1]!;
          col[k * 4 + 2] = lut[i + 2]!;
          col[k * 4 + 3] = lut[i + 3]!;
        }
      }
      position.needsUpdate = true;
      color.needsUpdate = true;
    }
  }

  private placeCaptureCamera(f: number): void {
    if (this.curve === null) return;
    this.camera.position.copy(this.curve.getPointAt(f));
    this.camera.lookAt(this.focus);
  }

  private resize(): void {
    const width = Math.max(1, this.container.clientWidth);
    const height = Math.max(1, this.container.clientHeight);
    this.renderer.setSize(width, height, false);
    this.camera.aspect = width / height;
    this.camera.updateProjectionMatrix();
    this.outlineMaterial.resolution.set(width, height);
  }

  private showSide(index: number): void {
    this.sides.forEach((side, i) => {
      const visible = i === index;
      side.water.visible = visible;
      side.buildings.visible = visible;
      if (side.defences !== null) side.defences.visible = visible;
    });
  }

  private render(): void {
    const renderer = this.renderer;
    const size = renderer.getSize(new THREE.Vector2());
    if (this.sides.length < 2) {
      renderer.setScissorTest(false);
      this.showSide(0);
      renderer.render(this.scene, this.camera);
      return;
    }
    // Compare: left half do-nothing, right half the scheme, one camera.
    const splitX = Math.round(size.x * this.split);
    renderer.setScissorTest(true);
    renderer.setViewport(0, 0, size.x, size.y);
    renderer.setScissor(0, 0, splitX, size.y);
    this.showSide(0);
    renderer.render(this.scene, this.camera);
    renderer.setScissor(splitX, 0, size.x - splitX, size.y);
    this.showSide(1);
    renderer.render(this.scene, this.camera);
  }

  private measureFps(now: number): void {
    if (this.fpsWindowStart === null) {
      this.fpsWindowStart = now;
      this.fpsFrames = 0;
      return;
    }
    this.fpsFrames++;
    const span = now - this.fpsWindowStart;
    if (span < 1000) return;
    this.fps = (this.fpsFrames * 1000) / span;
    this.fpsWindowStart = now;
    this.fpsFrames = 0;
    if (this.elapsedS >= FPS_CHECK_S && !this.fpsChecked) {
      this.fpsChecked = true;
      if (
        document.visibilityState === "visible" &&
        this.fps < TARGET_FPS &&
        this.terrainFactor === TERRAIN_FACTOR
      ) {
        this.buildTerrain(TERRAIN_FALLBACK_FACTOR);
      }
      this.captureStartS = this.elapsedS;
    }
  }

  private readonly frame = (now: number): void => {
    if (this.disposed || this.contextLost) return;
    this.raf = requestAnimationFrame(this.frame);
    // Clamp long gaps (hidden tab, context restore) so time does not jump.
    const dt = this.lastNow === null ? 0 : Math.min((now - this.lastNow) / 1000, 0.1);
    this.lastNow = now;
    this.elapsedS += dt;
    this.measureFps(now);

    const span = this.end - this.start;
    if (this.captureState !== null) {
      if (this.captureStartS !== null) {
        const playS = this.elapsedS - this.captureStartS;
        this.captureState = playS >= CAPTURE_DURATION_S ? "done" : "playing";
        this.time = captureTime(playS, this.start, this.end);
        this.placeCaptureCamera(Math.min(playS / CAPTURE_DURATION_S, 1));
        this.waterDirty = true;
      }
    } else if (this.playing) {
      this.time += (dt * span) / PLAY_DURATION_S;
      if (this.time >= this.end) {
        this.time = this.end;
        this.playing = false;
      }
      this.waterDirty = true;
    }

    const tick = Math.floor((now / 1000) * WATER_UPDATE_HZ);
    if (this.waterDirty && tick !== this.lastWaterTick) {
      this.lastWaterTick = tick;
      this.waterDirty = false;
      this.updateWater();
    }
    if (this.captureState === null) this.controls.update(dt);
    this.render();
    this.emitStatus(false);
  };

  private emitStatus(force: boolean): void {
    const now = performance.now();
    if (!force && now - this.lastStatusAt < 100) return;
    this.lastStatusAt = now;
    this.options.onStatus({
      time: this.time,
      start: this.start,
      end: this.end,
      playing: this.playing,
      fps: this.fps,
      contextLost: this.contextLost,
      terrainFactor: this.terrainFactor,
      captureState: this.captureState,
    });
  }

  readonly stopAutoOrbit = (): void => {
    this.controls.autoRotate = false;
    this.controls.enableDamping = true;
  };

  private readonly onContextLost = (event: Event): void => {
    // preventDefault lets the browser restore the context; three.js re-uploads on restore.
    event.preventDefault();
    this.contextLost = true;
    cancelAnimationFrame(this.raf);
    this.emitStatus(true);
  };

  private readonly onContextRestored = (): void => {
    this.contextLost = false;
    this.lastNow = null;
    this.waterDirty = true;
    this.lastWaterTick = -1;
    this.emitStatus(true);
    this.raf = requestAnimationFrame(this.frame);
  };
}
