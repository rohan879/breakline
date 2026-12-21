/**
 * The persistent Tideglass stage: one three.js scene of the site behind every
 * chapter. Look ported from the art-direction reference (sky dome and haze,
 * procedural terrain with wet band and cut-away skirt, pitched roofs, depth-ramp
 * water with flow ripples, bloom and grade). Local coordinates: x east of grid
 * x0, y = m AOD (true scale), z south of grid y_top.
 */
import * as THREE from "three";
import { MapControls } from "three/examples/jsm/controls/MapControls.js";
import { EffectComposer } from "three/examples/jsm/postprocessing/EffectComposer.js";
import { OutputPass } from "three/examples/jsm/postprocessing/OutputPass.js";
import { Pass } from "three/examples/jsm/postprocessing/Pass.js";
import { ShaderPass } from "three/examples/jsm/postprocessing/ShaderPass.js";
import { UnrealBloomPass } from "three/examples/jsm/postprocessing/UnrealBloomPass.js";
import { Line2 } from "three/examples/jsm/lines/Line2.js";
import { LineGeometry } from "three/examples/jsm/lines/LineGeometry.js";
import { LineMaterial } from "three/examples/jsm/lines/LineMaterial.js";
import { mergeGeometries } from "three/examples/jsm/utils/BufferGeometryUtils.js";

import { downsampleMean } from "../hero3d/grid";
import { buildScenery, type LoadedScenery } from "./scenery";
import { cubicBezier, MOTION, shotPose, shotTiming, type Pose } from "./shots";
import type { SiteData } from "./site";
import type {
  BuildingState,
  LineStyle,
  ShotName,
  Stage,
  StageLayer,
  StageLine,
  XY,
} from "./types";

const TERRAIN_FACTOR = 2;
const DRAW_DEPTH_M = 0.05;
const KINDLE_S = MOTION.kindle / 1000;
const MAX_PIXEL_RATIO = 1.5;
const TARGET_FPS = 45;
// User camera limits; a shot outside them widens them while it is home.
const MAX_POLAR = THREE.MathUtils.degToRad(80);
const MIN_DISTANCE_M = 150;
const MAX_DISTANCE_SPANS = 2;

const SKY = { haze: "#9fb4ba", zenith: "#2d4651", glow: "#f3c99a" };
const SUN = { az: 150, el: 14, color: "#ffdcb4", intensity: 2.6 };
const FOG_DENSITY = 0.00028;

/** Decision 3: neutral buildings are desaturated stone with slate roofs. */
const WALL_TONES = ["#b1ada4", "#a19e97", "#bab6ad"];
const ROOF_TONES = ["#4d5961", "#59636a", "#434c53"];

const STATE_LOOK: Record<BuildingState, { color: string; weight: number; glow: number; hatch: number }> = {
  neutral: { color: "#000000", weight: 0, glow: 0, hatch: 0 },
  flooded: { color: "#ff7a5e", weight: 1, glow: 0.35, hatch: 0 },
  kept: { color: "#3fe0b0", weight: 1, glow: 0.9, hatch: 0 },
  newly: { color: "#f4a0ec", weight: 1, glow: 0.55, hatch: 1 },
  dim: { color: "#1b2429", weight: 0.5, glow: 0, hatch: 0 },
};

const LINE_LOOK: Record<
  LineStyle,
  { color: string; width: number; lift: number; dashed: boolean; opacity: number; under: boolean }
> = {
  defence: { color: "#ffcf54", width: 5, lift: 2.5, dashed: false, opacity: 1, under: true },
  draft: { color: "#ffcf54", width: 5, lift: 1.6, dashed: true, opacity: 1, under: true },
  failed: { color: "#ff846d", width: 3.2, lift: 2, dashed: false, opacity: 0.95, under: true },
  feasible: { color: "#52e4b8", width: 3.2, lift: 2, dashed: false, opacity: 0.95, under: true },
  unsimulated: { color: "#c9d6da", width: 2, lift: 2, dashed: true, opacity: 0.55, under: false },
  best: { color: "#ffcf54", width: 6, lift: 2.5, dashed: false, opacity: 1, under: true },
};

export type CompareSpec = Parameters<Stage["setCompare"]>[0];
export type SideName = "main" | "left" | "right";

// ------------------------------------------------------------------ helpers

function hash(x: number, y: number): number {
  const s = Math.sin(x * 127.1 + y * 311.7) * 43758.5453;
  return s - Math.floor(s);
}
function noise(x: number, y: number): number {
  const xi = Math.floor(x);
  const yi = Math.floor(y);
  const xf = x - xi;
  const yf = y - yi;
  const u = xf * xf * (3 - 2 * xf);
  const v = yf * yf * (3 - 2 * yf);
  const a = hash(xi, yi) + (hash(xi + 1, yi) - hash(xi, yi)) * u;
  const b = hash(xi, yi + 1) + (hash(xi + 1, yi + 1) - hash(xi, yi + 1)) * u;
  return a + (b - a) * v;
}
function fbm(x: number, y: number): number {
  let a = 0;
  let f = 1;
  let s = 0.5;
  for (let i = 0; i < 5; i++) {
    a += noise(x * f, y * f) * s;
    f *= 2.03;
    s *= 0.5;
  }
  return a;
}
function hsh(i: number): number {
  const s = Math.sin(i * 91.7) * 1e4;
  return s - Math.floor(s);
}
const smooth = THREE.MathUtils.smoothstep;

function prefersReducedMotion(): boolean {
  return typeof window !== "undefined" && window.matchMedia?.("(prefers-reduced-motion: reduce)").matches === true;
}

function disposeTree(root: THREE.Object3D): void {
  root.traverse((obj) => {
    const mesh = obj as Partial<THREE.Mesh>;
    mesh.geometry?.dispose();
    const m = mesh.material;
    if (Array.isArray(m)) m.forEach((x) => x.dispose());
    else m?.dispose();
  });
}

const FOG_VERT = (s: string) => s.replace(/#include <(\w+)>/g, "\n#include <$1>\n");

const WATER_VERT = FOG_VERT(`attribute float depth; varying float vDepth; varying vec3 vW; #include <fog_pars_vertex>
void main(){ vDepth=depth; vec4 w=modelMatrix*vec4(position,1.0); vW=w.xyz; vec4 mvPosition=viewMatrix*w; gl_Position=projectionMatrix*mvPosition; #include <fog_vertex> }`);

// Decision 4: the semantic depth ramp, desaturated, with more sky reflection.
const WATER_FRAG = FOG_VERT(`uniform vec3 sunDir,sunCol,skyCol; uniform float t,ghost; uniform vec2 flow; varying float vDepth; varying vec3 vW; #include <fog_pars_fragment>
float h(vec2 p){return fract(sin(dot(p,vec2(127.1,311.7)))*43758.5453);}
float n(vec2 p){vec2 i=floor(p),f=fract(p);vec2 u=f*f*(3.-2.*f);return mix(mix(h(i),h(i+vec2(1,0)),u.x),mix(h(i+vec2(0,1)),h(i+vec2(1,1)),u.x),u.y);}
float fb(vec2 p){float a=0.,s=.5;for(int i=0;i<4;i++){a+=n(p)*s;p*=2.07;s*=.5;}return a;}
void main(){
  if(vDepth<0.0) discard;
  float d=clamp(log(1.0+vDepth*4.0)/log(13.0),0.0,1.0);
  vec3 c0=vec3(0.776,0.859,0.937), c1=vec3(0.420,0.682,0.839), c2=vec3(0.129,0.443,0.710), c3=vec3(0.031,0.188,0.420);
  vec3 base = d<0.33? mix(c0,c1,d/0.33) : d<0.66? mix(c1,c2,(d-0.33)/0.33) : mix(c2,c3,(d-0.66)/0.34);
  base = mix(base, vec3(dot(base, vec3(0.299,0.587,0.114))), 0.28);
  vec2 p=vW.xz*0.035; vec2 fo=flow*t*0.6;
  float e=0.6; float a=fb(p-fo), bx=fb(p-fo+vec2(e,0.)), bz=fb(p-fo+vec2(0.,e));
  float a2=fb(p*2.7+fo*1.7), b2=fb(p*2.7+fo*1.7+vec2(e,0.));
  vec3 N=normalize(vec3((a-bx)*0.3+(a2-b2)*0.22,1.0,(a-bz)*0.3+(a2-b2)*0.1));
  vec3 V=normalize(cameraPosition-vW);
  float fres=0.04+0.96*pow(1.0-max(dot(N,V),0.0),5.0);
  vec3 R=reflect(-V,N); float spec=pow(max(dot(R,sunDir),0.0),260.0)*1.8;
  vec3 col=mix(base,skyCol*0.92,0.08+fres*0.18)+sunCol*spec*0.7;
  float edge=1.0-smoothstep(0.02,0.09,vDepth);
  col=mix(col,vec3(0.90,0.95,0.97),edge*0.4);
  float alpha=mix(0.62,0.95,smoothstep(0.05,1.2,vDepth));
  if(ghost>0.5){ col=mix(vec3(0.24,0.50,0.70),base,0.3); alpha=0.42; float rim=1.0-smoothstep(0.02,0.25,vDepth); col=mix(col,vec3(0.62,0.92,1.0),rim*0.8); alpha=mix(alpha,0.85,rim); }
  gl_FragColor=vec4(col,alpha);
  #include <fog_fragment>
}`);

const GRADE = {
  uniforms: {
    tDiffuse: { value: null as THREE.Texture | null },
    vig: { value: 0.32 },
    grain: { value: 0.03 },
    res: { value: new THREE.Vector2(1920, 1080) },
    dim: { value: 0 },
  },
  vertexShader: "varying vec2 vUv; void main(){vUv=uv; gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.0);}",
  fragmentShader: `uniform sampler2D tDiffuse; uniform float vig,grain,dim; uniform vec2 res; varying vec2 vUv;
    float h(vec2 p){return fract(sin(dot(p,vec2(12.9898,78.233)))*43758.5453);}
    void main(){ vec4 c=texture2D(tDiffuse,vUv); vec2 q=vUv-0.5; q.x*=res.x/res.y; float v=1.0-vig*smoothstep(0.35,1.05,length(q));
      vec3 col=c.rgb*v; float l=dot(col,vec3(0.299,0.587,0.114)); col+=vec3(-0.012,0.006,0.016)*(1.0-l)+vec3(0.012,0.004,-0.01)*l;
      col+=(h(vUv*res+7.0)-0.5)*grain*0.5; col=mix(col,col*0.38+vec3(0.01,0.03,0.04),dim); gl_FragColor=vec4(col,c.a);}`,
};

// ------------------------------------------------------------------ sides

interface Side {
  water: THREE.Mesh<THREE.BufferGeometry, THREE.ShaderMaterial>;
  wetTex: THREE.DataTexture;
  buildings: THREE.Mesh<THREE.BufferGeometry, THREE.MeshStandardMaterial>;
  stateTex: THREE.DataTexture;
  states: BuildingState[];
  lines: THREE.Group;
  linesKey: string;
  layer: StageLayer | null;
  depthRef: Float32Array | null | undefined;
}

interface Tween {
  from: Pose;
  to: Pose;
  start: number;
  ms: number;
  ease: [number, number, number, number];
  resolve: () => void;
}

/** Renders one or two sides into the composer's buffer: whole, swipe (scissor) or twin (viewports). */
class StagePass extends Pass {
  constructor(private readonly owner: StageScene) {
    super();
    this.needsSwap = false;
  }
  render(renderer: THREE.WebGLRenderer, _write: THREE.WebGLRenderTarget, read: THREE.WebGLRenderTarget): void {
    this.owner.renderSides(renderer, read);
  }
}

export class StageScene implements Stage {
  readonly site: SiteData;
  readonly width: number;
  readonly height: number;
  private readonly renderer: THREE.WebGLRenderer;
  private readonly composer: EffectComposer;
  private readonly bloom: UnrealBloomPass;
  private readonly grade: ShaderPass;
  private readonly scene = new THREE.Scene();
  private readonly camera: THREE.PerspectiveCamera;
  private readonly target = new THREE.Vector3();
  private readonly controls: MapControls;
  private readonly demRaster: { data: Float32Array; rows: number; cols: number; dx: number };
  private waterGrid!: ReturnType<StageScene["computeWaterGrid"]>;
  private readonly channelDepth: Float32Array;
  private readonly terrainUniforms: { uWet: { value: THREE.Texture }; uSize: { value: THREE.Vector2 } };
  private readonly buildingGeometry: THREE.BufferGeometry;
  private readonly buildingIndexOfVertex: Float32Array;
  private readonly sides: [Side, Side];
  private readonly outline: THREE.Group;
  private readonly mist: THREE.Mesh<THREE.BufferGeometry, THREE.ShaderMaterial> | null;
  private readonly lineMaterials = new Set<LineMaterial>();
  private readonly listeners = new Set<() => void>();
  private readonly resizeObserver: ResizeObserver;
  private readonly ground: number;
  private readonly reduced = prefersReducedMotion();

  private mainLayer: StageLayer | null = null;
  private compare: CompareSpec = null;
  private shot: ShotName | null = null;
  /** The last named shot flown to: where Reset view returns. */
  private homeShot: ShotName = "arrival";
  private moved = false;
  /** Pose when the current user input began; cleared once it moves the camera or a flight starts. */
  private inputFrom: { position: THREE.Vector3; target: THREE.Vector3 } | null = null;
  private tween: Tween | null = null;
  private dim = { from: 0, to: 0, start: 0 };
  private mistOpacity = { from: 0, to: 0, start: 0 };
  private raf = 0;
  private lastNow = 0;
  private clockS = 0;
  private disposed = false;
  private fpsFrames = 0;
  private fpsStart = 0;
  private fpsValue: number | null = null;
  private fpsChecked = false;
  private paused = false;

  constructor(
    private readonly container: HTMLElement,
    site: SiteData,
    private readonly scenery: LoadedScenery | null = null,
  ) {
    this.site = site;
    const { grid, render_grid: rg } = site.manifest;
    this.width = grid.cols * grid.dx;
    this.height = grid.rows * grid.dx;
    this.demRaster = { data: site.demRender, rows: rg.rows, cols: rg.cols, dx: rg.dx };
    this.channelDepth = this.computeChannelDepth();
    const sorted = Float32Array.from(site.demSim).sort();
    this.ground = sorted[Math.floor(sorted.length / 10)] ?? 0;

    this.renderer = new THREE.WebGLRenderer({ antialias: true, powerPreference: "high-performance" });
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, MAX_PIXEL_RATIO));
    this.renderer.toneMapping = THREE.ACESFilmicToneMapping;
    this.renderer.toneMappingExposure = 0.92;
    this.renderer.shadowMap.enabled = true;
    this.renderer.shadowMap.type = THREE.PCFShadowMap;
    const canvas = this.renderer.domElement;
    canvas.style.display = "block";
    canvas.style.width = "100%";
    canvas.style.height = "100%";
    container.appendChild(canvas);

    // Atmosphere
    const haze = new THREE.Color(SKY.haze);
    this.scene.fog = new THREE.FogExp2(haze, FOG_DENSITY);
    this.scene.background = haze.clone();
    const az = THREE.MathUtils.degToRad(SUN.az);
    const el = THREE.MathUtils.degToRad(SUN.el);
    const sunDir = new THREE.Vector3(Math.sin(az) * Math.cos(el), Math.sin(el), -Math.cos(az) * Math.cos(el)).normalize();
    const centre = new THREE.Vector3(this.width / 2, this.ground, this.height / 2);
    const sky = new THREE.Mesh(
      new THREE.SphereGeometry(9000, 32, 16),
      new THREE.ShaderMaterial({
        side: THREE.BackSide,
        depthWrite: false,
        fog: false,
        uniforms: {
          hz: { value: haze },
          zen: { value: new THREE.Color(SKY.zenith) },
          sun: { value: sunDir },
          glow: { value: new THREE.Color(SKY.glow) },
        },
        vertexShader: "varying vec3 vD; void main(){ vD=normalize(position); gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.0);}",
        fragmentShader:
          "uniform vec3 hz,zen,glow,sun; varying vec3 vD; void main(){ float h=clamp(vD.y,0.,1.); vec3 c=mix(hz,zen,pow(h,0.55)); float s=max(dot(normalize(vD),sun),0.); c+=glow*(pow(s,8.)*0.55+pow(s,180.)*1.2); gl_FragColor=vec4(c,1.);}",
      }),
    );
    sky.position.copy(centre);
    this.scene.add(sky);
    this.scene.add(new THREE.HemisphereLight("#b7ccd4", "#3b3a2c", 1.05));
    const sun = new THREE.DirectionalLight(SUN.color, SUN.intensity);
    sun.position.copy(sunDir).multiplyScalar(2500).add(centre);
    sun.target.position.copy(centre);
    this.scene.add(sun.target);
    sun.castShadow = true;
    sun.shadow.mapSize.set(2048, 2048);
    const reach = Math.max(this.width, this.height) * 0.8;
    Object.assign(sun.shadow.camera, { left: -reach, right: reach, top: reach, bottom: -reach, near: 100, far: 5200 });
    sun.shadow.bias = -0.0004;
    sun.shadow.normalBias = 0.6;
    this.scene.add(sun);

    // Terrain
    this.terrainUniforms = {
      uWet: { value: new THREE.Texture() },
      uSize: { value: new THREE.Vector2(this.width, this.height) },
    };
    this.buildTerrain();

    // Buildings
    const built = this.buildBuildingGeometry();
    this.buildingGeometry = built.geometry;
    this.buildingIndexOfVertex = built.ids;

    // Scenery (trees, roads, bridge, context hills) when the site pack has it.
    if (this.scenery) {
      this.scene.add(
        buildScenery(this.scenery.data, {
          demAt: (x, z) => this.heightAt(x, z),
          modelWidth: this.width,
          modelHeight: this.height,
          context: this.scenery.context,
        }),
      );
    }

    // Sides
    this.sides = [this.makeSide(sunDir), this.makeSide(sunDir)];
    this.sides[1].water.visible = false;
    this.sides[1].buildings.visible = false;
    this.sides[1].lines.visible = false;

    // Outline
    this.outline = this.buildOutline();
    this.outline.visible = false;
    this.scene.add(this.outline);

    // Valley mist, arrival only
    this.mist = this.buildMist();

    // Camera
    const start = shotPose("arrival", this.siteFrame());
    this.camera = new THREE.PerspectiveCamera(start.fov, 1, 5, 20000);
    this.controls = this.makeControls(canvas);
    this.applyPose(start);
    this.fitLimits(start);
    this.shot = "arrival";
    this.mistOpacity = { from: 1, to: 1, start: 0 };

    // Post
    this.composer = new EffectComposer(this.renderer);
    this.composer.addPass(new StagePass(this));
    this.bloom = new UnrealBloomPass(new THREE.Vector2(960, 540), 0.32, 0.55, 0.82);
    this.composer.addPass(this.bloom);
    this.grade = new ShaderPass(GRADE);
    this.composer.addPass(this.grade);
    this.composer.addPass(new OutputPass());

    this.setLayer({ depth: null, buildings: new Map(), lines: [] });

    this.resizeObserver = new ResizeObserver(() => this.resize());
    this.resizeObserver.observe(container);
    this.resize();
    this.raf = requestAnimationFrame(this.frame);
  }

  // ------------------------------------------------------------ Stage API

  setLayer(layer: StageLayer): void {
    this.mainLayer = layer;
    if (this.compare === null) this.applyLayer(this.sides[0], layer);
  }

  setCompare(c: CompareSpec): void {
    this.compare = c;
    // Twin halves each show the whole view, so the cursor's ray isn't the full-canvas one.
    this.controls.zoomToCursor = c?.mode !== "twin";
    const [a, b] = this.sides;
    if (c === null) {
      if (this.mainLayer) this.applyLayer(a, this.mainLayer);
    } else {
      this.applyLayer(a, c.left);
      this.applyLayer(b, c.right);
    }
  }

  setOutline(visible: boolean): void {
    this.outline.visible = visible;
  }

  setDim(amount: number): void {
    const now = performance.now();
    this.dim = { from: this.currentDim(now), to: Math.min(Math.max(amount, 0), 1), start: now };
  }

  flyTo(
    shot: ShotName | { position: [number, number, number]; target: [number, number, number] },
    ms?: number,
  ): Promise<void> {
    const to: Pose =
      typeof shot === "string"
        ? shotPose(shot, this.siteFrame())
        : { position: shot.position, target: shot.target, fov: this.camera.fov };
    const name = typeof shot === "string" ? shot : null;
    const timing = shotTiming(this.shot, name);
    const now = performance.now();
    this.mistOpacity = { from: this.currentMist(now), to: name === "arrival" ? 1 : 0, start: now };
    this.shot = name;
    if (name !== null) this.homeShot = name;
    // A named shot is home; a pose (e.g. "Show" on a map pin) leaves the chapter's shot to return to.
    this.moved = name === null;
    this.inputFrom = null;
    this.fitLimits(to);
    this.tween?.resolve();
    const duration = this.reduced ? 0 : (ms ?? timing.ms);
    if (duration <= 0) {
      this.tween = null;
      this.applyPose(to);
      return Promise.resolve();
    }
    return new Promise((resolve) => {
      this.tween = { from: this.currentPose(), to, start: now, ms: duration, ease: timing.ease, resolve };
    });
  }

  pickGround(clientX: number, clientY: number): XY | null {
    const ray = this.rayAt(clientX, clientY);
    if (ray === null) return null;
    const p = new THREE.Vector3();
    let prevT = 0;
    for (let t = 5; t < 12000; t += 3) {
      ray.at(t, p);
      if (p.x < 0 || p.z < 0 || p.x > this.width || p.z > this.height) {
        if (t > 4000) break;
        prevT = t;
        continue;
      }
      if (p.y <= this.heightAt(p.x, p.z)) {
        let lo = prevT;
        let hi = t;
        for (let i = 0; i < 16; i++) {
          const mid = (lo + hi) / 2;
          ray.at(mid, p);
          if (p.y <= this.heightAt(p.x, p.z)) hi = mid;
          else lo = mid;
        }
        ray.at(hi, p);
        return this.toSite(p.x, p.z);
      }
      prevT = t;
    }
    return null;
  }

  pickBuilding(clientX: number, clientY: number): number | null {
    const ray = this.rayAt(clientX, clientY);
    if (ray === null) return null;
    const raycaster = new THREE.Raycaster(ray.origin, ray.direction, 0, 20000);
    const hit = raycaster.intersectObject(this.sides[0].buildings, false)[0];
    if (hit?.face == null) return null;
    const id = this.buildingIndexOfVertex[hit.face.a];
    return id === undefined ? null : id;
  }

  project(xy: XY, zM?: number): { x: number; y: number; visible: boolean } {
    const [lx, lz] = this.toLocal(xy);
    const restore = this.useViewCamera();
    const v = new THREE.Vector3(lx, zM ?? this.heightAt(lx, lz), lz).project(this.camera);
    restore();
    const rect = this.renderer.domElement.getBoundingClientRect();
    const twin = this.compare?.mode === "twin";
    const w = twin ? rect.width / 2 : rect.width;
    const x = rect.left + ((v.x + 1) / 2) * w;
    const y = rect.top + ((1 - v.y) / 2) * rect.height;
    const visible = v.z < 1 && v.x >= -1 && v.x <= 1 && v.y >= -1 && v.y <= 1;
    return { x, y, visible };
  }

  subscribe(onFrame: () => void): () => void {
    this.listeners.add(onFrame);
    return () => this.listeners.delete(onFrame);
  }

  // ------------------------------------------------------- extra (stage/)

  /** State of a building on one side: "main" outside compare, else "left" / "right". */
  buildingState(id: number, side: SideName): BuildingState {
    const s = side === "right" ? this.sides[1] : this.sides[0];
    return s.states[id] ?? "neutral";
  }

  compareMode(): "swipe" | "twin" | null {
    return this.compare?.mode ?? null;
  }

  /** Which compare side the pointer is over. */
  sideAt(clientX: number): SideName {
    const c = this.compare;
    if (c === null) return "main";
    const rect = this.renderer.domElement.getBoundingClientRect();
    const x = clientX - rect.left;
    const split = c.mode === "twin" ? rect.width / 2 : this.splitCss(c.splitX, rect.width);
    return x < split ? "left" : "right";
  }

  /** Depth (m) at a building's cells in a side's current layer, max over cells. */
  depthAtBuilding(id: number, side: SideName): number | null {
    const s = side === "right" ? this.sides[1] : this.sides[0];
    const depth = s.layer?.depth;
    const b = this.site.buildings[id];
    if (!depth || !b) return null;
    let max = 0;
    for (const c of b.cells) max = Math.max(max, depth[c] ?? 0);
    return max;
  }

  get canvas(): HTMLCanvasElement {
    return this.renderer.domElement;
  }

  get fps(): number | null {
    return this.fpsValue;
  }

  /** Whether the camera is away from the current chapter's shot (user input or a "Show" flight). */
  get userMoved(): boolean {
    return this.moved;
  }

  /** Fly back to the current chapter's shot. */
  resetView(): Promise<void> {
    return this.flyTo(this.homeShot, MOTION.fly);
  }

  /** Left-drag pans; off while a chapter uses left clicks on the ground (drawing a line). */
  setLeftPan(on: boolean): void {
    this.controls.mouseButtons.LEFT = on ? THREE.MOUSE.PAN : null;
    this.controls.touches.ONE = on ? THREE.TOUCH.PAN : null;
  }

  /** Stop rendering while a full-screen view with its own canvas is open. */
  setPaused(paused: boolean): void {
    if (this.paused === paused) return;
    this.paused = paused;
    this.controls.enabled = !paused;
    if (!paused && !this.disposed) {
      this.lastNow = 0;
      this.raf = requestAnimationFrame(this.frame);
    }
  }

  dispose(): void {
    this.disposed = true;
    cancelAnimationFrame(this.raf);
    this.resizeObserver.disconnect();
    this.controls.dispose();
    this.tween?.resolve();
    disposeTree(this.scene);
    this.sides.forEach((s) => {
      s.wetTex.dispose();
      s.stateTex.dispose();
    });
    this.composer.dispose();
    this.renderer.dispose();
    this.renderer.forceContextLoss();
    this.renderer.domElement.remove();
  }

  // ---------------------------------------------------------- coordinates

  toLocal([x, y]: XY): [number, number] {
    const g = this.site.manifest.grid;
    return [x - g.x0, g.y_top - y];
  }

  toSite(lx: number, lz: number): XY {
    const g = this.site.manifest.grid;
    return [g.x0 + lx, g.y_top - lz];
  }

  /** Bilinear 2 m DEM height (m AOD) at local x, z, clamped to the grid. */
  heightAt(lx: number, lz: number): number {
    const { data, rows, cols, dx } = this.demRaster;
    const c = Math.min(Math.max(lx / dx - 0.5, 0), cols - 1);
    const r = Math.min(Math.max(lz / dx - 0.5, 0), rows - 1);
    const c0 = Math.floor(c);
    const r0 = Math.floor(r);
    const c1 = Math.min(c0 + 1, cols - 1);
    const r1 = Math.min(r0 + 1, rows - 1);
    const tc = c - c0;
    const tr = r - r0;
    const top = data[r0 * cols + c0]! * (1 - tc) + data[r0 * cols + c1]! * tc;
    const bottom = data[r1 * cols + c0]! * (1 - tc) + data[r1 * cols + c1]! * tc;
    return top * (1 - tr) + bottom * tr;
  }

  private siteFrame() {
    return { width: this.width, height: this.height, ground: this.ground };
  }

  // -------------------------------------------------------------- terrain

  /**
   * The river in its channel when no event depth is shown: the sim DEM is the
   * LiDAR surface with the bed burned in, so channel cells sit well below the
   * 2 m surface model; their depth is that difference.
   */
  private computeChannelDepth(): Float32Array {
    const { grid, render_grid: rg, bed_depth_m: bed } = this.site.manifest;
    const ratio = rg.cols / grid.cols;
    const out = new Float32Array(grid.rows * grid.cols);
    for (let r = 0; r < grid.rows; r++) {
      for (let c = 0; c < grid.cols; c++) {
        let low = Infinity;
        for (let i = 0; i < ratio; i++) {
          const base = (r * ratio + i) * rg.cols + c * ratio;
          for (let j = 0; j < ratio; j++) low = Math.min(low, this.site.demRender[base + j]!);
        }
        const d = low - this.site.demSim[r * grid.cols + c]!;
        out[r * grid.cols + c] = d > bed * 0.6 ? d + 0.05 : 0;
      }
    }
    return out;
  }

  private buildTerrain(): void {
    const { render_grid: rg } = this.site.manifest;
    const raster = downsampleMean({ data: this.site.demRender, rows: rg.rows, cols: rg.cols }, TERRAIN_FACTOR);
    const cell = rg.dx * TERRAIN_FACTOR;
    const { rows, cols, data } = raster;
    const geometry = new THREE.PlaneGeometry(1, 1, cols - 1, rows - 1);
    geometry.rotateX(-Math.PI / 2);
    const pos = geometry.getAttribute("position") as THREE.BufferAttribute;
    const colors = new Float32Array(pos.count * 3);

    // Built-up density, for the townscape ground tone.
    const dens = new Float32Array(rows * cols);
    const R = 7;
    for (const b of this.site.buildings) {
      const ring = b.polygons[0]?.[0];
      if (!ring || ring.length === 0) continue;
      let sx = 0;
      let sy = 0;
      for (const p of ring) {
        sx += p[0];
        sy += p[1];
      }
      const [lx, lz] = this.toLocal([sx / ring.length, sy / ring.length]);
      const c0 = Math.round(lx / cell);
      const r0 = Math.round(lz / cell);
      for (let dr = -R; dr <= R; dr++) {
        for (let dc = -R; dc <= R; dc++) {
          const r = r0 + dr;
          const c = c0 + dc;
          if (r < 0 || c < 0 || r >= rows || c >= cols) continue;
          const d = Math.hypot(dr, dc) / R;
          if (d < 1) dens[r * cols + c]! += (1 - d) * 0.35;
        }
      }
    }
    const cMeadow = new THREE.Color("#66704f");
    const cMeadow2 = new THREE.Color("#7c7b5d");
    const cWood = new THREE.Color("#3b4233");
    const cHigh = new THREE.Color("#878468");
    const cTown = new THREE.Color("#8a857a");
    const tmp = new THREE.Color();
    const zLow = this.ground;
    for (let r = 0; r < rows; r++) {
      for (let c = 0; c < cols; c++) {
        const k = r * cols + c;
        const z = data[k]!;
        pos.setXYZ(k, (c + 0.5) * cell, z, (r + 0.5) * cell);
        const zx = (data[r * cols + Math.min(cols - 1, c + 1)]! - data[r * cols + Math.max(0, c - 1)]!) / (2 * cell);
        const zz = (data[Math.min(rows - 1, r + 1) * cols + c]! - data[Math.max(0, r - 1) * cols + c]!) / (2 * cell);
        const slope = Math.hypot(zx, zz);
        const n = fbm(c * 0.07, r * 0.07);
        const n2 = fbm(c * 0.36 + 40, r * 0.36);
        tmp.copy(cMeadow).lerp(cMeadow2, n * 0.9);
        tmp.lerp(cHigh, smooth(z - zLow, 24, 60) * 0.55);
        const wood = smooth(slope, 0.16, 0.32) * smooth(n2, 0.35, 0.6);
        tmp.lerp(cWood, Math.min(1, wood * 1.2 + smooth(slope, 0.35, 0.6) * 0.5));
        tmp.lerp(cTown, Math.min(0.75, dens[k]!));
        tmp.multiplyScalar(0.92 + n2 * 0.16);
        colors[k * 3] = tmp.r;
        colors[k * 3 + 1] = tmp.g;
        colors[k * 3 + 2] = tmp.b;
      }
    }
    geometry.setAttribute("color", new THREE.BufferAttribute(colors, 3));
    geometry.deleteAttribute("uv");
    geometry.computeVertexNormals();
    geometry.computeBoundingSphere();
    const material = new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.94, metalness: 0 });
    const u = this.terrainUniforms;
    material.onBeforeCompile = (sh) => {
      Object.assign(sh.uniforms, u);
      sh.vertexShader = sh.vertexShader
        .replace("#include <common>", "#include <common>\nvarying vec2 vXZ;")
        .replace("#include <begin_vertex>", "#include <begin_vertex>\nvXZ=(modelMatrix*vec4(position,1.0)).xz;");
      sh.fragmentShader = sh.fragmentShader
        .replace(
          "#include <common>",
          `#include <common>
varying vec2 vXZ; uniform sampler2D uWet; uniform vec2 uSize; float vWet;
float wetAt(vec2 o){ return texture2D(uWet,(vXZ+o)/uSize).r; }`,
        )
        .replace(
          "#include <color_fragment>",
          `#include <color_fragment>
float w0=max(max(wetAt(vec2(0.)),wetAt(vec2(9.,0.))),max(wetAt(vec2(-9.,0.)),max(wetAt(vec2(0.,9.)),wetAt(vec2(0.,-9.)))));
vWet=smoothstep(0.0,0.35,w0);
diffuseColor.rgb=mix(diffuseColor.rgb,vec3(0.36,0.33,0.26),vWet*0.55)*(1.0-vWet*0.25);`,
        )
        .replace("#include <roughnessmap_fragment>", "#include <roughnessmap_fragment>\nroughnessFactor=mix(roughnessFactor,0.38,vWet*0.8);");
    };
    this.waterGrid = this.computeWaterGrid(raster, cell);
    const terrain = new THREE.Mesh(geometry, material);
    terrain.receiveShadow = true;
    terrain.castShadow = true;
    this.scene.add(terrain);

    // Cut-away skirt: the model boundary as a clean section through the ground.
    const base = this.ground - 8;
    const edgeN: number[][] = [];
    const edgeS: number[][] = [];
    const edgeW: number[][] = [];
    const edgeE: number[][] = [];
    for (let c = 0; c < cols; c++) {
      edgeN.push([(c + 0.5) * cell, data[c]!, 0.5 * cell]);
      edgeS.push([(c + 0.5) * cell, data[(rows - 1) * cols + c]!, (rows - 0.5) * cell]);
    }
    for (let r = 0; r < rows; r++) {
      edgeW.push([0.5 * cell, data[r * cols]!, (r + 0.5) * cell]);
      edgeE.push([(cols - 0.5) * cell, data[r * cols + cols - 1]!, (r + 0.5) * cell]);
    }
    const skirt: number[] = [];
    for (const pts of [edgeN, edgeS, edgeW, edgeE]) {
      for (let k = 0; k + 1 < pts.length; k++) {
        const [x1, y1, z1] = pts[k]! as [number, number, number];
        const [x2, y2, z2] = pts[k + 1]! as [number, number, number];
        skirt.push(x1, y1, z1, x2, y2, z2, x2, base, z2, x1, y1, z1, x2, base, z2, x1, base, z1);
      }
    }
    const sg = new THREE.BufferGeometry();
    sg.setAttribute("position", new THREE.Float32BufferAttribute(skirt, 3));
    sg.computeVertexNormals();
    this.scene.add(new THREE.Mesh(sg, new THREE.MeshStandardMaterial({ color: "#1b2c33", roughness: 1, side: THREE.DoubleSide })));
    const edgeMat = new THREE.LineBasicMaterial({ color: "#bdeff7", transparent: true, opacity: 0.45 });
    for (const pts of [edgeN, edgeS, edgeW, edgeE]) {
      const g = new THREE.BufferGeometry().setFromPoints(pts.map(([x, y, z]) => new THREE.Vector3(x, y! + 0.6, z)));
      this.scene.add(new THREE.Line(g, edgeMat));
    }
    const floor = new THREE.Mesh(
      new THREE.PlaneGeometry(20000, 20000),
      new THREE.MeshStandardMaterial({ color: "#16242a", roughness: 1 }),
    );
    floor.rotateX(-Math.PI / 2);
    floor.position.set(this.width / 2, base - 0.5, this.height / 2);
    floor.receiveShadow = true;
    this.scene.add(floor);
  }

  // ------------------------------------------------------------ buildings

  private buildBuildingGeometry(): { geometry: THREE.BufferGeometry; ids: Float32Array } {
    const parts: THREE.BufferGeometry[] = [];
    const wallTones = WALL_TONES.map((c) => new THREE.Color(c));
    const roofTones = ROOF_TONES.map((c) => new THREE.Color(c));
    const paint = (geo: THREE.BufferGeometry, color: THREE.Color, id: number, roof: number) => {
      const g = geo.index ? geo.toNonIndexed() : geo;
      if (g !== geo) geo.dispose();
      g.deleteAttribute("uv");
      if (!g.getAttribute("normal")) g.computeVertexNormals();
      const n = g.getAttribute("position").count;
      const ca = new Float32Array(n * 3);
      const ia = new Float32Array(n).fill(id);
      const ra = new Float32Array(n).fill(roof);
      for (let k = 0; k < n; k++) {
        ca[k * 3] = color.r;
        ca[k * 3 + 1] = color.g;
        ca[k * 3 + 2] = color.b;
      }
      g.setAttribute("color", new THREE.BufferAttribute(ca, 3));
      g.setAttribute("bid", new THREE.BufferAttribute(ia, 1));
      g.setAttribute("roof", new THREE.BufferAttribute(ra, 1));
      g.clearGroups();
      parts.push(g);
    };
    for (const b of this.site.buildings) {
      const fallback = (b.units >= 6 ? 10.5 : b.areaM2 > 260 ? 8.5 : 6.6) + (hsh(b.id) - 0.5) * 1.4;
      // Scenery heights are overall heights; walls stop at the eaves, below the ridge.
      const real = this.scenery?.data.heights[String(b.id)];
      const height = typeof real === "number" && Number.isFinite(real) && real > 2 ? Math.max(2.5, real * 0.82) : fallback;
      const g0 = b.groundZ - 1.2;
      const eave = b.groundZ + height;
      const wall = wallTones[Math.floor(hsh(b.id + 7) * wallTones.length)]!;
      const roofTone = roofTones[Math.floor(hsh(b.id + 3) * roofTones.length)]!;
      for (const polygon of b.polygons) {
        const outer = polygon[0];
        if (!outer || outer.length < 4) continue;
        const ring = outer.slice(0, -1).map((p) => this.toLocal(p));
        const shape = new THREE.Shape(ring.map(([x, z]) => new THREE.Vector2(x, -z)));
        shape.holes = polygon
          .slice(1)
          .map((h) => new THREE.Path(h.map((p) => this.toLocal(p)).map(([x, z]) => new THREE.Vector2(x, -z))));
        const wg = new THREE.ExtrudeGeometry(shape, { depth: eave - g0, bevelEnabled: false });
        wg.rotateX(-Math.PI / 2);
        wg.translate(0, g0, 0);
        paint(wg, wall, b.id, 0);

        // Pitched roof on simple, near-rectangular footprints; flat otherwise.
        let best = 0;
        let th = 0;
        for (let k = 0; k < ring.length; k++) {
          const [x1, z1] = ring[k]!;
          const [x2, z2] = ring[(k + 1) % ring.length]!;
          const l = Math.hypot(x2 - x1, z2 - z1);
          if (l > best) {
            best = l;
            th = Math.atan2(z2 - z1, x2 - x1);
          }
        }
        const ct = Math.cos(th);
        const st = Math.sin(th);
        let u0 = Infinity;
        let u1 = -Infinity;
        let v0 = Infinity;
        let v1 = -Infinity;
        for (const [x, z] of ring) {
          const u = x * ct + z * st;
          const v = -x * st + z * ct;
          u0 = Math.min(u0, u);
          u1 = Math.max(u1, u);
          v0 = Math.min(v0, v);
          v1 = Math.max(v1, v);
        }
        const rect = b.areaM2 / Math.max((u1 - u0) * (v1 - v0), 1);
        if (rect > 0.82 && b.areaM2 < 420 && polygon.length === 1) {
          const o = 0.35;
          const U0 = u0 - o;
          const U1 = u1 + o;
          const V0 = v0 - o;
          const V1 = v1 + o;
          const Vm = (V0 + V1) / 2;
          const rh = Math.min(0.42 * (V1 - V0), 3.6);
          const w = (u: number, v: number, y: number) => [u * ct - v * st, y, u * st + v * ct];
          const A = w(U0, V0, eave);
          const B = w(U1, V0, eave);
          const C = w(U1, V1, eave);
          const D = w(U0, V1, eave);
          const E = w(U0, Vm, eave + rh);
          const F = w(U1, Vm, eave + rh);
          const tri = [A, B, F, A, F, E, C, D, E, C, E, F, A, E, D, B, C, F];
          const rg = new THREE.BufferGeometry();
          rg.setAttribute("position", new THREE.Float32BufferAttribute(tri.flat(), 3));
          rg.computeVertexNormals();
          paint(rg, roofTone, b.id, 1);
        } else {
          const fg = new THREE.ShapeGeometry(shape);
          fg.rotateX(-Math.PI / 2);
          fg.translate(0, eave + 0.02, 0);
          paint(fg, roofTone, b.id, 1);
        }
      }
    }
    const geometry = parts.length > 0 ? (mergeGeometries(parts, false) ?? new THREE.BufferGeometry()) : new THREE.BufferGeometry();
    parts.forEach((p) => p.dispose());
    geometry.computeBoundingSphere();
    const bid = geometry.getAttribute("bid") as THREE.BufferAttribute | undefined;
    return { geometry, ids: bid ? (bid.array as Float32Array) : new Float32Array() };
  }

  private buildingMaterial(stateTex: THREE.DataTexture): THREE.MeshStandardMaterial {
    const material = new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.82, metalness: 0 });
    const uniforms = { uStates: { value: stateTex }, uTime: this.timeUniform, uKindle: { value: this.reduced ? 1e-3 : KINDLE_S } };
    material.onBeforeCompile = (sh) => {
      Object.assign(sh.uniforms, uniforms);
      sh.vertexShader = sh.vertexShader
        .replace(
          "#include <common>",
          `#include <common>
attribute float bid; attribute float roof; uniform sampler2D uStates; uniform float uTime, uKindle;
varying vec3 vSC; varying float vSW; varying float vH; varying float vG; varying vec3 vWp;`,
        )
        .replace(
          "#include <begin_vertex>",
          `#include <begin_vertex>
ivec2 ti=ivec2(int(bid+0.5),0);
vec4 sFrom=texelFetch(uStates,ti,0); vec4 sTo=texelFetch(uStates,ti+ivec2(0,1),0); vec4 sMeta=texelFetch(uStates,ti+ivec2(0,2),0);
float k=clamp((uTime-sMeta.x)/uKindle,0.0,1.0);
vSC=mix(sFrom.rgb,sTo.rgb,k); vSW=mix(sFrom.a,sTo.a,k)*(roof>0.5?1.0:0.85); vH=sMeta.y*step(0.5,k); vG=mix(sMeta.z,sMeta.w,k);
vWp=(modelMatrix*vec4(position,1.0)).xyz;`,
        );
      sh.fragmentShader = sh.fragmentShader
        .replace("#include <common>", "#include <common>\nvarying vec3 vSC; varying float vSW; varying float vH; varying float vG; varying vec3 vWp;")
        .replace(
          "#include <color_fragment>",
          `#include <color_fragment>
diffuseColor.rgb=mix(diffuseColor.rgb,vSC,vSW);
if(vH>0.5){ float s=step(0.5,fract((vWp.x+vWp.z+vWp.y)/2.6)); diffuseColor.rgb=mix(diffuseColor.rgb,vec3(0.13,0.07,0.16),s*0.75); }`,
        )
        .replace("#include <emissivemap_fragment>", "#include <emissivemap_fragment>\ntotalEmissiveRadiance+=diffuseColor.rgb*vG*0.55;");
    };
    material.customProgramCacheKey = () => "stage-buildings";
    return material;
  }

  private readonly timeUniform = { value: 0 };

  // ---------------------------------------------------------------- sides

  private makeSide(sunDir: THREE.Vector3): Side {
    const { grid } = this.site.manifest;
    const n = grid.rows * grid.cols;
    const { rows: wr, cols: wc, cell } = this.waterGrid;
    const geometry = new THREE.PlaneGeometry(1, 1, wc - 1, wr - 1);
    geometry.rotateX(-Math.PI / 2);
    geometry.deleteAttribute("uv");
    geometry.deleteAttribute("normal");
    const pos = geometry.getAttribute("position") as THREE.BufferAttribute;
    for (let r = 0; r < wr; r++) {
      for (let c = 0; c < wc; c++) {
        pos.setXYZ(r * wc + c, (c + 0.5) * cell, 0, (r + 0.5) * cell);
      }
    }
    pos.setUsage(THREE.DynamicDrawUsage);
    const depthAttr = new THREE.BufferAttribute(new Float32Array(wr * wc), 1);
    depthAttr.setUsage(THREE.DynamicDrawUsage);
    geometry.setAttribute("depth", depthAttr);
    const material = new THREE.ShaderMaterial({
      transparent: true,
      depthWrite: false,
      fog: true,
      uniforms: THREE.UniformsUtils.merge([
        THREE.UniformsLib.fog,
        {
          sunDir: { value: sunDir },
          sunCol: { value: new THREE.Color(SUN.color) },
          skyCol: { value: new THREE.Color("#c9dbe0") },
          t: { value: 3.7 },
          ghost: { value: 0 },
          flow: { value: new THREE.Vector2(0.45, 0.89) },
        },
      ]),
      vertexShader: WATER_VERT,
      fragmentShader: WATER_FRAG,
    });
    const water = new THREE.Mesh(geometry, material);
    water.frustumCulled = false;
    water.renderOrder = 2;
    this.scene.add(water);

    const nb = this.site.buildings.length;
    const stateTex = new THREE.DataTexture(new Float32Array(Math.max(nb, 1) * 3 * 4), Math.max(nb, 1), 3, THREE.RGBAFormat, THREE.FloatType);
    stateTex.minFilter = THREE.NearestFilter;
    stateTex.magFilter = THREE.NearestFilter;
    stateTex.needsUpdate = true;
    const buildings = new THREE.Mesh(this.buildingGeometry, this.buildingMaterial(stateTex));
    buildings.castShadow = true;
    buildings.receiveShadow = true;
    this.scene.add(buildings);

    const wetTex = new THREE.DataTexture(new Uint8Array(n), grid.cols, grid.rows, THREE.RedFormat, THREE.UnsignedByteType);
    wetTex.minFilter = THREE.LinearFilter;
    wetTex.magFilter = THREE.LinearFilter;
    wetTex.needsUpdate = true;

    const lines = new THREE.Group();
    this.scene.add(lines);
    return {
      water,
      wetTex,
      buildings,
      stateTex,
      states: new Array<BuildingState>(nb).fill("neutral"),
      lines,
      linesKey: "",
      layer: null,
      depthRef: undefined,
    };
  }

  private applyLayer(side: Side, layer: StageLayer): void {
    side.layer = layer;
    if (layer.depth !== side.depthRef || side.water.material.uniforms.ghost!.value !== (layer.ghost ? 1 : 0)) {
      side.depthRef = layer.depth;
      side.water.material.uniforms.ghost!.value = layer.ghost ? 1 : 0;
      this.updateWater(side, layer.depth ?? this.channelDepth);
    }
    this.updateStates(side, layer.buildings);
    this.updateLines(side, layer.lines);
  }

  /**
   * Water surface on the terrain's 4 m grid: the sim water surface elevation
   * (z + h of wet cells), upsampled by validity-weighted bilinear
   * interpolation, so the shoreline follows the finer terrain. Depth for the
   * colour ramp is that surface above the 4 m terrain.
   */
  private computeWaterGrid(raster: { data: Float32Array; rows: number; cols: number }, cell: number) {
    const { grid } = this.site.manifest;
    const n = raster.rows * raster.cols;
    const taps = new Int32Array(n * 4);
    const weights = new Float32Array(n * 4);
    const ratio = grid.dx / cell;
    for (let r = 0; r < raster.rows; r++) {
      for (let c = 0; c < raster.cols; c++) {
        const fr = (r + 0.5) / ratio - 0.5;
        const fc = (c + 0.5) / ratio - 0.5;
        const r0 = Math.max(0, Math.min(grid.rows - 1, Math.floor(fr)));
        const c0 = Math.max(0, Math.min(grid.cols - 1, Math.floor(fc)));
        const r1 = Math.min(grid.rows - 1, r0 + 1);
        const c1 = Math.min(grid.cols - 1, c0 + 1);
        const tr = Math.min(1, Math.max(0, fr - r0));
        const tc = Math.min(1, Math.max(0, fc - c0));
        const k = (r * raster.cols + c) * 4;
        taps[k] = r0 * grid.cols + c0;
        taps[k + 1] = r0 * grid.cols + c1;
        taps[k + 2] = r1 * grid.cols + c0;
        taps[k + 3] = r1 * grid.cols + c1;
        weights[k] = (1 - tr) * (1 - tc);
        weights[k + 1] = (1 - tr) * tc;
        weights[k + 2] = tr * (1 - tc);
        weights[k + 3] = tr * tc;
      }
    }
    return { rows: raster.rows, cols: raster.cols, cell, ground: raster.data, taps, weights };
  }

  private updateWater(side: Side, depth: Float32Array): void {
    const dem = this.site.demSim;
    const { ground, taps, weights } = this.waterGrid;
    const geometry = side.water.geometry;
    const pos = geometry.getAttribute("position") as THREE.BufferAttribute;
    const dAttr = geometry.getAttribute("depth") as THREE.BufferAttribute;
    const p = pos.array as Float32Array;
    const d = dAttr.array as Float32Array;
    const wet = side.wetTex.image.data as Uint8Array;
    for (let k = 0; k < depth.length; k++) {
      wet[k] = Math.min(255, Math.round(((depth[k] ?? 0) / 0.5) * 255));
    }
    for (let v = 0; v < ground.length; v++) {
      let s = 0;
      let sh = 0;
      let ws = 0;
      for (let j = 0; j < 4; j++) {
        const i = taps[v * 4 + j]!;
        const h = depth[i]!;
        if (h >= DRAW_DEPTH_M) {
          const w = weights[v * 4 + j]!;
          s += (dem[i]! + h) * w;
          sh += h * w;
          ws += w;
        }
      }
      const z = ground[v]!;
      if (ws > 0.25) {
        const wse = s / ws;
        p[v * 3 + 1] = wse + 0.05;
        // Colour by the simulated depth; hide where the finer terrain stands above the surface.
        d[v] = wse < z ? -0.3 : (sh / ws) * Math.min(1, ws * 1.5);
      } else {
        p[v * 3 + 1] = z - 0.6;
        d[v] = -0.3;
      }
    }
    pos.needsUpdate = true;
    dAttr.needsUpdate = true;
    side.wetTex.needsUpdate = true;
  }

  private updateStates(side: Side, buildings: ReadonlyMap<number, BuildingState>): void {
    const n = side.states.length;
    const data = side.stateTex.image.data as Float32Array;
    const now = this.timeUniform.value;
    const kindle = this.reduced ? 1e-3 : KINDLE_S;
    const col = new THREE.Color();
    let changed = false;
    for (let i = 0; i < n; i++) {
      const next = buildings.get(i) ?? "neutral";
      if (next === side.states[i]) continue;
      changed = true;
      side.states[i] = next;
      const from = i * 4;
      const to = (n + i) * 4;
      const meta = (2 * n + i) * 4;
      // Start from what is on screen now (mid-kindle included).
      const k = Math.min(Math.max((now - data[meta]!) / kindle, 0), 1);
      for (let j = 0; j < 4; j++) data[from + j] = data[from + j]! + (data[to + j]! - data[from + j]!) * k;
      const glowNow = data[meta + 2]! + (data[meta + 3]! - data[meta + 2]!) * k;
      const look = STATE_LOOK[next];
      col.set(look.color);
      data[to] = col.r;
      data[to + 1] = col.g;
      data[to + 2] = col.b;
      data[to + 3] = look.weight;
      if (look.weight === 0) {
        // Fading back to neutral: keep the hue, fade the weight.
        data[to] = data[from]!;
        data[to + 1] = data[from + 1]!;
        data[to + 2] = data[from + 2]!;
      }
      data[meta] = now;
      data[meta + 1] = look.hatch;
      data[meta + 2] = glowNow;
      data[meta + 3] = look.glow;
    }
    if (changed) side.stateTex.needsUpdate = true;
  }

  private updateLines(side: Side, lines: readonly StageLine[]): void {
    const key = lines
      .map((l) => `${l.id}|${l.style}|${l.crestAboveGroundM ?? ""}|${l.fade ?? 0}|${l.coords.length}|${l.coords[0]?.join(",") ?? ""}|${l.coords[l.coords.length - 1]?.join(",") ?? ""}`)
      .join(";");
    if (key === side.linesKey) return;
    side.linesKey = key;
    for (const child of [...side.lines.children]) {
      side.lines.remove(child);
      disposeTree(child);
      const m = (child as Partial<Line2>).material;
      if (m instanceof LineMaterial) this.lineMaterials.delete(m);
    }
    for (const line of lines) {
      if (line.coords.length < 2) continue;
      const local = line.coords.map((p) => this.toLocal(p));
      if (line.style === "defence" && line.crestAboveGroundM !== undefined && line.crestAboveGroundM > 0) {
        side.lines.add(this.wallMesh(local, line.crestAboveGroundM));
      }
      const look = LINE_LOOK[line.style];
      const fade = Math.min(Math.max(line.fade ?? 0, 0), 1);
      this.drape(side.lines, local, { ...look, opacity: look.opacity * (1 - fade) });
    }
  }

  // ------------------------------------------------------------ lines

  private densify(line: [number, number][], step: number): [number, number][] {
    const out: [number, number][] = [];
    for (let k = 0; k + 1 < line.length; k++) {
      const [x1, z1] = line[k]!;
      const [x2, z2] = line[k + 1]!;
      const n = Math.max(1, Math.ceil(Math.hypot(x2 - x1, z2 - z1) / step));
      for (let s = 0; s < n; s++) out.push([x1 + ((x2 - x1) * s) / n, z1 + ((z2 - z1) * s) / n]);
    }
    out.push(line[line.length - 1]!);
    return out;
  }

  private drape(
    group: THREE.Group,
    line: [number, number][],
    o: { color: string; width: number; lift: number; dashed: boolean; opacity: number; under: boolean; dash?: number; gap?: number },
  ): void {
    const pos: number[] = [];
    for (const [x, z] of this.densify(line, 3)) pos.push(x, this.heightAt(x, z) + o.lift, z);
    const add = (color: string, width: number, opacity: number, isUnder: boolean) => {
      const g = new LineGeometry();
      g.setPositions(pos);
      const m = new LineMaterial({
        color,
        linewidth: width,
        transparent: true,
        opacity,
        dashed: o.dashed && !isUnder,
        dashSize: o.dash ?? 9,
        gapSize: o.gap ?? 6,
        worldUnits: false,
      });
      m.depthWrite = false;
      m.fog = true;
      this.renderer.getSize(m.resolution);
      this.lineMaterials.add(m);
      const l = new Line2(g, m);
      l.computeLineDistances();
      l.renderOrder = isUnder ? 5 : 6;
      group.add(l);
    };
    if (o.under) add("#0b1b22", o.width + 2.5, Math.min(1, o.opacity + 0.2), true);
    add(o.color, o.width, o.opacity, false);
  }

  private wallMesh(line: [number, number][], height: number): THREE.Mesh {
    const pts = this.densify(line, 2);
    const pos: number[] = [];
    const thick = 1.6;
    for (let k = 0; k + 1 < pts.length; k++) {
      const [x1, z1] = pts[k]!;
      const [x2, z2] = pts[k + 1]!;
      const l = Math.hypot(x2 - x1, z2 - z1) || 1;
      const nx = (-(z2 - z1) / l) * (thick / 2);
      const nz = ((x2 - x1) / l) * (thick / 2);
      const h1 = this.heightAt(x1, z1);
      const h2 = this.heightAt(x2, z2);
      const A = [x1 + nx, h1 - 0.5, z1 + nz];
      const B = [x2 + nx, h2 - 0.5, z2 + nz];
      const C = [x2 + nx, h2 + height, z2 + nz];
      const D = [x1 + nx, h1 + height, z1 + nz];
      const A2 = [x1 - nx, h1 - 0.5, z1 - nz];
      const B2 = [x2 - nx, h2 - 0.5, z2 - nz];
      const C2 = [x2 - nx, h2 + height, z2 - nz];
      const D2 = [x1 - nx, h1 + height, z1 - nz];
      const q = (a: number[], b: number[], c: number[], d: number[]) => pos.push(...a, ...b, ...c, ...a, ...c, ...d);
      q(A, B, C, D);
      q(B2, A2, D2, C2);
      q(D, C, C2, D2);
    }
    const g = new THREE.BufferGeometry();
    g.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3));
    g.computeVertexNormals();
    const m = new THREE.MeshStandardMaterial({
      color: "#ffcf54",
      roughness: 0.45,
      metalness: 0.1,
      emissive: "#ffcf54",
      emissiveIntensity: 0.25,
      side: THREE.DoubleSide,
    });
    const mesh = new THREE.Mesh(g, m);
    mesh.castShadow = true;
    mesh.renderOrder = 4;
    return mesh;
  }

  private buildOutline(): THREE.Group {
    const group = new THREE.Group();
    const polygons = this.site.outline;
    if (!polygons) return group;
    const inside = ([x, z]: [number, number]) => x > 3 && x < this.width - 3 && z > 3 && z < this.height - 3;
    for (const polygon of polygons) {
      for (const ring of polygon) {
        if (ring.length < 12) continue;
        let run: [number, number][] = [];
        const flush = () => {
          if (run.length > 1)
            this.drape(group, run, { color: "#ffffff", width: 2.2, lift: 1.5, dashed: true, opacity: 1, under: true, dash: 10, gap: 6 });
          run = [];
        };
        for (const p of ring) {
          const l = this.toLocal(p);
          if (inside(l)) run.push(l);
          else flush();
        }
        flush();
      }
    }
    return group;
  }

  private buildMist(): THREE.Mesh<THREE.BufferGeometry, THREE.ShaderMaterial> | null {
    const material = new THREE.ShaderMaterial({
      transparent: true,
      depthWrite: false,
      fog: false,
      uniforms: { c: { value: new THREE.Color("#dfe7e6") }, o: { value: 1 } },
      vertexShader: "varying vec2 vP; void main(){ vP=position.xy; gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.0);}",
      fragmentShader:
        "uniform vec3 c; uniform float o; varying vec2 vP; float h(vec2 p){return fract(sin(dot(p,vec2(127.1,311.7)))*43758.5453);} float n(vec2 p){vec2 i=floor(p),f=fract(p);vec2 u=f*f*(3.-2.*f);return mix(mix(h(i),h(i+vec2(1,0)),u.x),mix(h(i+vec2(0,1)),h(i+vec2(1,1)),u.x),u.y);} void main(){ vec2 p=vP*0.004; float a=n(p)*0.5+n(p*2.1)*0.3+n(p*4.3)*0.2; gl_FragColor=vec4(c, smoothstep(0.5,0.85,a)*0.32*o);}",
    });
    const mesh = new THREE.Mesh(new THREE.PlaneGeometry(this.width * 0.98, this.height * 0.98), material);
    mesh.rotateX(-Math.PI / 2);
    mesh.position.set(this.width / 2, this.ground + 5, this.height / 2);
    mesh.renderOrder = 7;
    this.scene.add(mesh);
    return mesh;
  }

  // -------------------------------------------------------------- camera

  /** Wheel zooms to the cursor, left-drag pans, right- or Ctrl/⌘-drag rotates; shares `target`. */
  private makeControls(canvas: HTMLCanvasElement): MapControls {
    const c = new MapControls(this.camera, canvas);
    c.target = this.target;
    c.enableDamping = !this.reduced;
    c.dampingFactor = 0.08;
    c.zoomToCursor = true;
    // Any input cancels a flight; only real movement (not a still click) counts as moved.
    c.addEventListener("start", () => {
      const t = this.tween;
      this.tween = null;
      t?.resolve();
      this.inputFrom = { position: this.camera.position.clone(), target: this.target.clone() };
    });
    c.addEventListener("change", () => {
      const from = this.inputFrom;
      if (from === null || this.tween !== null) return;
      if (this.camera.position.distanceTo(from.position) > 0.5 || this.target.distanceTo(from.target) > 0.5) {
        this.moved = true;
        this.inputFrom = null;
      }
    });
    return c;
  }

  /** Distance and tilt limits, widened to include a shot's pose so update() never snaps it. */
  private fitLimits(p: Pose): void {
    const offset = new THREE.Vector3(...p.position).sub(new THREE.Vector3(...p.target));
    const d = offset.length();
    const polar = Math.acos(THREE.MathUtils.clamp(offset.y / d, -1, 1));
    const c = this.controls;
    c.minDistance = Math.min(MIN_DISTANCE_M, d);
    c.maxDistance = Math.max(MAX_DISTANCE_SPANS * Math.max(this.width, this.height), d);
    c.maxPolarAngle = Math.max(MAX_POLAR, polar);
  }

  /** Keep the pan target over the site, moving the camera with it. */
  private clampTarget(): void {
    const t = this.target;
    const x = THREE.MathUtils.clamp(t.x, 0, this.width);
    const z = THREE.MathUtils.clamp(t.z, 0, this.height);
    if (x === t.x && z === t.z) return;
    this.camera.position.x += x - t.x;
    this.camera.position.z += z - t.z;
    t.x = x;
    t.z = z;
  }

  private applyPose(p: Pose): void {
    this.camera.position.set(...p.position);
    this.target.set(...p.target);
    this.camera.lookAt(this.target);
    if (this.camera.fov !== p.fov) {
      this.camera.fov = p.fov;
      this.camera.updateProjectionMatrix();
    }
  }

  private currentPose(): Pose {
    const c = this.camera.position;
    return { position: [c.x, c.y, c.z], target: [this.target.x, this.target.y, this.target.z], fov: this.camera.fov };
  }

  private stepTween(now: number): void {
    const t = this.tween;
    if (t === null) return;
    const f = Math.min((now - t.start) / t.ms, 1);
    const e = cubicBezier(t.ease, f);
    const lerp3 = (a: number[], b: number[]) => a.map((v, i) => v + (b[i]! - v) * e) as [number, number, number];
    this.applyPose({
      position: lerp3(t.from.position, t.to.position),
      target: lerp3(t.from.target, t.to.target),
      fov: t.from.fov + (t.to.fov - t.from.fov) * e,
    });
    if (f >= 1) {
      this.tween = null;
      t.resolve();
    }
  }

  private rayAt(clientX: number, clientY: number): THREE.Ray | null {
    const rect = this.renderer.domElement.getBoundingClientRect();
    if (rect.width === 0) return null;
    let x = clientX - rect.left;
    let w = rect.width;
    if (this.compare?.mode === "twin") {
      w = rect.width / 2;
      if (x >= w) x -= w;
    }
    const ndc = new THREE.Vector2((x / w) * 2 - 1, -((clientY - rect.top) / rect.height) * 2 + 1);
    const restore = this.useViewCamera();
    const raycaster = new THREE.Raycaster();
    raycaster.setFromCamera(ndc, this.camera);
    restore();
    return raycaster.ray;
  }

  /** In twin mode, switch the camera to one half-width viewport's projection; returns the undo. */
  private useViewCamera(): () => void {
    if (this.compare?.mode !== "twin") return () => {};
    const { aspect, fov } = this.camera;
    const tanV = Math.tan(THREE.MathUtils.degToRad(fov / 2)) * 2;
    this.camera.aspect = aspect / 2;
    this.camera.fov = THREE.MathUtils.radToDeg(2 * Math.atan(tanV));
    this.camera.updateProjectionMatrix();
    return () => {
      this.camera.aspect = aspect;
      this.camera.fov = fov;
      this.camera.updateProjectionMatrix();
    };
  }

  // -------------------------------------------------------------- render

  private splitCss(splitX: number, width: number): number {
    return splitX <= 1 ? splitX * width : splitX;
  }

  private show(side: Side, visible: boolean): void {
    side.water.visible = visible;
    side.buildings.visible = visible;
    side.lines.visible = visible;
  }

  /** Called by the composer's first pass. */
  renderSides(renderer: THREE.WebGLRenderer, target: THREE.WebGLRenderTarget): void {
    const [a, b] = this.sides;
    const w = target.width;
    const h = target.height;
    const c = this.compare;
    const renderSide = (side: Side) => {
      this.terrainUniforms.uWet.value = side.wetTex;
      this.show(a, side === a);
      this.show(b, side === b);
      renderer.setRenderTarget(target);
      renderer.render(this.scene, this.camera);
    };
    if (c === null) {
      target.scissorTest = false;
      target.viewport.set(0, 0, w, h);
      renderSide(a);
      return;
    }
    if (c.mode === "swipe") {
      const css = this.renderer.domElement.clientWidth || 1;
      const split = Math.round((this.splitCss(c.splitX, css) / css) * w);
      target.viewport.set(0, 0, w, h);
      target.scissorTest = true;
      target.scissor.set(0, 0, split, h);
      renderSide(a);
      target.scissor.set(split, 0, w - split, h);
      renderSide(b);
      target.scissorTest = false;
      target.scissor.set(0, 0, w, h);
      return;
    }
    // Twin: two side-by-side viewports, same camera pose, each the whole view.
    const half = Math.floor(w / 2);
    const aspect = this.camera.aspect;
    const fov = this.camera.fov;
    // Keep the full view's horizontal coverage in each half: the whole town in both.
    const tanV = Math.tan(THREE.MathUtils.degToRad(fov / 2)) * (aspect / (half / h));
    this.camera.aspect = half / h;
    this.camera.fov = THREE.MathUtils.radToDeg(2 * Math.atan(tanV));
    this.camera.updateProjectionMatrix();
    target.scissorTest = true;
    target.viewport.set(0, 0, half, h);
    target.scissor.set(0, 0, half, h);
    renderSide(a);
    target.viewport.set(half, 0, w - half, h);
    target.scissor.set(half, 0, w - half, h);
    renderSide(b);
    target.scissorTest = false;
    target.viewport.set(0, 0, w, h);
    target.scissor.set(0, 0, w, h);
    this.camera.aspect = aspect;
    this.camera.fov = fov;
    this.camera.updateProjectionMatrix();
  }

  private currentDim(now: number): number {
    const f = this.reduced ? 1 : Math.min((now - this.dim.start) / MOTION.dim, 1);
    return this.dim.from + (this.dim.to - this.dim.from) * f;
  }

  private currentMist(now: number): number {
    const f = this.reduced ? 1 : Math.min((now - this.mistOpacity.start) / MOTION.fly, 1);
    return this.mistOpacity.from + (this.mistOpacity.to - this.mistOpacity.from) * f;
  }

  private resize(): void {
    const w = Math.max(1, this.container.clientWidth);
    const h = Math.max(1, this.container.clientHeight);
    this.renderer.setSize(w, h, false);
    this.composer.setPixelRatio(this.renderer.getPixelRatio());
    this.composer.setSize(w, h);
    this.bloom.resolution.set(w / 2, h / 2);
    this.camera.aspect = w / h;
    this.camera.updateProjectionMatrix();
    (this.grade.uniforms.res!.value as THREE.Vector2).set(w, h);
    for (const m of this.lineMaterials) m.resolution.set(w, h);
  }

  private measureFps(now: number): void {
    if (this.fpsStart === 0) {
      this.fpsStart = now;
      this.fpsFrames = 0;
      return;
    }
    this.fpsFrames++;
    const span = now - this.fpsStart;
    if (span < 1000) return;
    this.fpsValue = (this.fpsFrames * 1000) / span;
    this.fpsStart = now;
    this.fpsFrames = 0;
    if (!this.fpsChecked && this.clockS > 3 && document.visibilityState === "visible") {
      this.fpsChecked = true;
      // Slow machine: drop to 1:1 pixels before anything else.
      if (this.fpsValue < TARGET_FPS && this.renderer.getPixelRatio() > 1) {
        this.renderer.setPixelRatio(1);
        this.resize();
      }
      // Far below target (software GL): drop bloom and shadow updates too.
      if (this.fpsValue < TARGET_FPS / 3) {
        this.bloom.enabled = false;
        this.renderer.shadowMap.autoUpdate = false;
        this.renderer.shadowMap.needsUpdate = true;
      }
    }
  }

  private readonly frame = (now: number): void => {
    if (this.disposed || this.paused) return;
    this.raf = requestAnimationFrame(this.frame);
    const dt = this.lastNow === 0 ? 0 : Math.min((now - this.lastNow) / 1000, 0.1);
    this.lastNow = now;
    this.clockS += dt;
    this.timeUniform.value = now / 1000;
    this.measureFps(now);
    // Controls first (damping decays even mid-flight); a running flight then owns the pose.
    this.controls.update(dt);
    this.clampTarget();
    this.stepTween(now);
    const ripple = this.reduced ? 3.7 : 3.7 + this.clockS * 0.05;
    for (const s of this.sides) s.water.material.uniforms.t!.value = ripple;
    this.grade.uniforms.dim!.value = this.currentDim(now);
    if (this.mist) {
      const o = this.currentMist(now);
      this.mist.material.uniforms.o!.value = o;
      this.mist.visible = o > 0.001;
    }
    this.composer.render(dt);
    for (const l of this.listeners) l();
  };
}
