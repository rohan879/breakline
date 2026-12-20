import { useEffect, useMemo, useRef } from "react";

import { isBaselineRun } from "../hero3d/runs";
import { formatTileFooter } from "../lib/format";
import {
  basemapCropRect,
  canvasSize,
  worldToPixel,
  type GridLike,
} from "../lib/geo";
import type { SiteAssets } from "./assets";
import {
  wallBuildingStatuses,
  type BuildingFeature,
  type BuildingStatus,
} from "./buildingStatus";
import type { FrameBitmaps } from "./frames";
import type { WallSlot } from "./layout";
import {
  firstCriticalMessage,
  modelBadge,
  strategistLabel,
  tileHasCanvas,
  topDiagnosticMessage,
} from "./tileInfo";
import { useFrameClock } from "./useFrameClock";

type PixelRing = [number, number][];

const STATUS_COLOUR: Record<Exclude<BuildingStatus, "none">, string> = {
  flooded: "#f85149",
  protected: "#3fb950",
  newly_flooded: "#ff7b72",
};

function buildingRings(
  building: BuildingFeature,
  grid: GridLike,
): PixelRing[] {
  const polygons =
    building.geometry.type === "Polygon"
      ? [building.geometry.coordinates]
      : building.geometry.coordinates;
  const rings: PixelRing[] = [];
  for (const polygon of polygons) {
    for (const ring of polygon) {
      const pixels: PixelRing = [];
      for (const point of ring) {
        const x = point[0];
        const y = point[1];
        if (typeof x !== "number" || typeof y !== "number") {
          continue;
        }
        const pixel = worldToPixel(grid, x, y);
        pixels.push([pixel.x, pixel.y]);
      }
      if (pixels.length > 0) {
        rings.push(pixels);
      }
    }
  }
  return rings;
}

function traceRings(ctx: CanvasRenderingContext2D, rings: PixelRing[]): void {
  ctx.beginPath();
  for (const ring of rings) {
    const first = ring[0];
    if (first === undefined) {
      continue;
    }
    ctx.moveTo(first[0], first[1]);
    for (let i = 1; i < ring.length; i++) {
      const point = ring[i]!;
      ctx.lineTo(point[0], point[1]);
    }
    ctx.closePath();
  }
}

function ringBounds(rings: PixelRing[]): {
  minX: number;
  minY: number;
  maxX: number;
  maxY: number;
} {
  let minX = Infinity;
  let minY = Infinity;
  let maxX = -Infinity;
  let maxY = -Infinity;
  for (const ring of rings) {
    for (const [x, y] of ring) {
      minX = Math.min(minX, x);
      minY = Math.min(minY, y);
      maxX = Math.max(maxX, x);
      maxY = Math.max(maxY, y);
    }
  }
  return { minX, minY, maxX, maxY };
}

function drawBuildingOutlines(
  ctx: CanvasRenderingContext2D,
  pixelPolygons: PixelRing[][],
  statuses: BuildingStatus[],
): void {
  ctx.save();
  ctx.lineWidth = 1;
  for (let i = 0; i < pixelPolygons.length; i++) {
    const status = statuses[i] ?? "none";
    if (status === "none") {
      continue;
    }
    const rings = pixelPolygons[i]!;
    if (rings.length === 0) {
      continue;
    }
    if (status === "newly_flooded") {
      // Hatched red: diagonal lines clipped to the footprint.
      const bounds = ringBounds(rings);
      const height = bounds.maxY - bounds.minY;
      ctx.save();
      traceRings(ctx, rings);
      ctx.clip();
      ctx.strokeStyle = STATUS_COLOUR.newly_flooded;
      ctx.beginPath();
      for (
        let x = bounds.minX - height;
        x < bounds.maxX;
        x += 4
      ) {
        ctx.moveTo(x, bounds.minY);
        ctx.lineTo(x + height, bounds.maxY);
      }
      ctx.stroke();
      ctx.restore();
    }
    ctx.strokeStyle = STATUS_COLOUR[status];
    traceRings(ctx, rings);
    ctx.stroke();
  }
  ctx.restore();
}

export interface TileProps {
  slot: WallSlot;
  /** The run's frame bitmaps, built once per run by `RunFramesStore`. */
  bitmaps?: FrameBitmaps | null;
  /** The run's frames failed to load (`RunFramesStore` retries them). */
  framesFailed?: boolean;
  /** `flooded_buildings` of the do-nothing run the run is compared with. */
  doNothingFlooded?: readonly number[] | null;
  assets?: SiteAssets | null;
  grid: GridLike;
  renderGrid: GridLike;
  selected?: boolean;
  onSelect?: (runId: string) => void;
}

export function Tile({
  slot,
  bitmaps = null,
  framesFailed = false,
  doNothingFlooded = null,
  assets = null,
  grid,
  renderGrid,
  selected = false,
  onSelect,
}: TileProps) {
  const run = slot.run;
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const basemapCanvasRef = useRef<HTMLCanvasElement | null>(null);

  const { width, height } = canvasSize(grid);

  // Draw the basemap once per tile into an offscreen canvas (WEB §4.1).
  useEffect(() => {
    if (!assets) {
      basemapCanvasRef.current = null;
      return;
    }
    const offscreen = document.createElement("canvas");
    offscreen.width = width;
    offscreen.height = height;
    const ctx = offscreen.getContext("2d");
    if (!ctx) {
      return;
    }
    const crop = basemapCropRect(grid, renderGrid);
    ctx.imageSmoothingEnabled = true;
    ctx.drawImage(
      assets.basemap,
      crop.sx,
      crop.sy,
      crop.sw,
      crop.sh,
      0,
      0,
      width,
      height,
    );
    basemapCanvasRef.current = offscreen;
  }, [assets, grid, renderGrid, width, height]);

  const frameIndex = useFrameClock(bitmaps?.frames.length ?? 0);

  const pixelPolygons = useMemo(
    () =>
      assets
        ? assets.buildings.map((building) => buildingRings(building, grid))
        : [],
    [assets, grid],
  );

  // WEB §4.1: status from the logged flooded_buildings, once per run.
  const flooded = run?.flooded_buildings;
  const statuses = useMemo(
    () =>
      assets
        ? wallBuildingStatuses(
            assets.buildings.map((building) => building.units),
            flooded,
            doNothingFlooded,
          )
        : null,
    [assets, flooded, doNothingFlooded],
  );

  // Redraw the visible canvas whenever the displayed frame changes.
  useEffect(() => {
    if (!tileHasCanvas(slot.state)) {
      return;
    }
    const canvas = canvasRef.current;
    if (!canvas) {
      return;
    }
    const ctx = canvas.getContext("2d");
    if (!ctx) {
      return;
    }
    ctx.clearRect(0, 0, width, height);
    const basemap = basemapCanvasRef.current;
    if (basemap) {
      ctx.drawImage(basemap, 0, 0);
    }
    if (bitmaps && !bitmaps.closed && frameIndex < bitmaps.frames.length) {
      ctx.imageSmoothingEnabled = false;
      ctx.drawImage(bitmaps.frames[frameIndex]!, 0, 0, width, height);
      ctx.drawImage(bitmaps.footprint, 0, 0, width, height);
    }
    if (assets && statuses) {
      drawBuildingOutlines(ctx, pixelPolygons, statuses);
    }
  }, [
    slot.state,
    width,
    height,
    bitmaps,
    frameIndex,
    assets,
    statuses,
    pixelPolygons,
  ]);

  const badge = run ? modelBadge(run.scheme, slot.call) : null;
  const headerName = run
    ? strategistLabel(run, slot.strategist)
    : (slot.strategist ?? "simulating");

  let message: string | undefined;
  if (run && slot.state === "not_simulated") {
    message =
      firstCriticalMessage(run) ??
      topDiagnosticMessage(run) ??
      "Not simulated";
  } else if (run && slot.state === "infeasible") {
    message = topDiagnosticMessage(run) ?? "Infeasible";
  }
  const showCanvas = tileHasCanvas(slot.state);

  const borderClass =
    slot.state === "pending"
      ? "border-rule"
      : slot.state === "not_simulated"
        ? "border-rule"
        : slot.state === "infeasible"
          ? "border-flooded"
          : slot.isBestOfRound
            ? "border-protected"
            : "border-rule";

  const cardClass = [
    "flex h-full min-h-0 w-full flex-col overflow-hidden rounded border bg-bg/40 text-left font-normal transition-colors",
    borderClass,
    selected ? "ring-1 ring-text/60" : "",
  ]
    .filter(Boolean)
    .join(" ");

  const content = (
    <>
      <div className="flex items-center justify-between gap-1 px-1.5 pt-1 text-caption">
        <span className="truncate font-semibold text-text/90">{headerName}</span>
        <span className="flex shrink-0 items-center gap-1">
          {slot.state === "feasible" && run && !isBaselineRun(run.run_id) && (
            <span className="font-semibold text-protected">✓ Feasible</span>
          )}
          {badge !== null && (
            <span className="rounded border border-rule px-1 text-caption text-muted">
              {badge}
            </span>
          )}
          {slot.escalated && (
            <span
              aria-label="escalated"
              title="Escalated"
              className="text-ultrafast"
            >
              ★
            </span>
          )}
        </span>
      </div>

      {slot.state === "pending" && (
        <div className="shimmer flex min-h-0 flex-1 items-center justify-center bg-panel/40 text-caption text-muted">
          simulating
        </div>
      )}

      {slot.state === "not_simulated" && (
        <div className="flex min-h-0 flex-1 items-center justify-center gap-1 overflow-hidden px-1 text-center">
          <span aria-hidden="true" className="text-base leading-none text-muted">
            ✕
          </span>
          <span className="line-clamp-2 text-caption text-muted" title={message}>
            {message}
          </span>
        </div>
      )}

      {showCanvas && (
        <div className="relative min-h-0 flex-1">
          <canvas
            ref={canvasRef}
            width={width}
            height={height}
            aria-label={`${headerName} depth map`}
            className="block h-full w-full object-contain"
            style={{ imageRendering: "pixelated" }}
          />
          {framesFailed && bitmaps === null && (
            <div
              role="status"
              className="pointer-events-none absolute inset-x-0 top-0 bg-bg/85 px-1.5 py-0.5 text-caption text-flooded"
            >
              Flood frames failed to load
            </div>
          )}
          {slot.state === "infeasible" && (
            <div className="pointer-events-none absolute inset-x-0 bottom-0 flex items-center gap-1 bg-bg/85 px-1.5 py-0.5 text-caption text-muted">
              <span aria-hidden="true" className="shrink-0 text-flooded">
                ✕
              </span>
              <span className="truncate" title={message}>{message}</span>
            </div>
          )}
        </div>
      )}

      {run?.metrics && (
        <div className="truncate px-1.5 py-0.5 text-caption tabular-nums text-text">
          {formatTileFooter(run.metrics)}
        </div>
      )}
    </>
  );

  if (run?.run_id && onSelect) {
    const runId = run.run_id;
    return (
      <button
        type="button"
        data-testid="wall-tile"
        className={cardClass}
        aria-pressed={selected}
        onClick={() => onSelect(runId)}
      >
        {content}
      </button>
    );
  }
  return (
    <div data-testid="wall-tile" className={cardClass}>
      {content}
    </div>
  );
}
