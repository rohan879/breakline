import { useEffect, useRef, useState } from "react";

import type { GridSpec, RunRecord } from "../contracts";
import type { DecodedFrames } from "../lib/blf";
import {
  DEFENCE_RGB,
  applyColormap,
  applyDifferenceMap,
} from "../lib/colormap";
import { basemapCropRect, worldToBasemapPixel } from "../lib/geo";
import { useFrameClock } from "../wall/useFrameClock";
import type { OutlineRing } from "./outline";
import { diagnosticPins } from "./pins";

const DEFENCE_COLOUR = `rgb(${DEFENCE_RGB[0]}, ${DEFENCE_RGB[1]}, ${DEFENCE_RGB[2]})`;
const OUTLINE_COLOUR = "#ffffff";

const SEVERITY_PIN_CLASS: Record<string, string> = {
  critical: "border-flooded text-flooded",
  warning: "border-defence text-defence",
  info: "border-muted text-muted",
};

export interface DetailMapProps {
  run: RunRecord;
  frames: DecodedFrames | null;
  framesError?: string | null;
  basemap: CanvasImageSource | null;
  grid: GridSpec;
  renderGrid: GridSpec;
  /** Do-nothing max depth layer, for the difference map. */
  baselineMax: Uint8Array | null;
  showDifference: boolean;
  outline: OutlineRing[] | null;
  showOutline: boolean;
}

/**
 * Large map at basemap resolution (WEB §4.2): depth animation over the
 * basemap with a time slider (frame times from the BLF header), element
 * lines labelled E1…E6, diagnostic pins at their locations, the difference
 * map vs do nothing and the recorded outline.
 */
export function DetailMap({
  run,
  frames,
  framesError = null,
  basemap,
  grid,
  renderGrid,
  baselineMax,
  showDifference,
  outline,
  showOutline,
}: DetailMapProps) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const frameCount = frames?.frames.length ?? 0;
  const [playing, setPlaying] = useState(true);
  const [scrub, setScrub] = useState<number | null>(null);
  const [hoveredPin, setHoveredPin] = useState<string | null>(null);
  const difference = showDifference && baselineMax !== null && frames !== null;
  const clockFrame = useFrameClock(playing && !difference ? frameCount : 0);
  const frameIndex =
    scrub !== null
      ? Math.min(scrub, Math.max(0, frameCount - 1))
      : frameCount > 0
        ? Math.min(clockFrame, frameCount - 1)
        : 0;

  const width = renderGrid.cols;
  const height = renderGrid.rows;
  const pins = diagnosticPins(run.diagnostics, renderGrid);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) {
      return;
    }
    const ctx = canvas.getContext("2d");
    if (!ctx) {
      return;
    }
    ctx.clearRect(0, 0, width, height);
    if (basemap) {
      ctx.imageSmoothingEnabled = true;
      ctx.drawImage(basemap, 0, 0, width, height);
    }

    if (frames && frameCount > 0) {
      const { rows, cols } = frames.header;
      let rgba: Uint8ClampedArray | null = null;
      if (difference && baselineMax !== null) {
        rgba = applyDifferenceMap(frames.max, baselineMax);
      } else {
        const frame = frames.frames[frameIndex];
        if (frame) {
          rgba = applyColormap(frame);
        }
      }
      if (rgba !== null) {
        const offscreen = document.createElement("canvas");
        offscreen.width = cols;
        offscreen.height = rows;
        const offCtx = offscreen.getContext("2d");
        if (offCtx) {
          offCtx.putImageData(
            new ImageData(new Uint8ClampedArray(rgba), cols, rows),
            0,
            0,
          );
          const crop = basemapCropRect(grid, renderGrid);
          ctx.imageSmoothingEnabled = false;
          ctx.drawImage(
            offscreen,
            0,
            0,
            cols,
            rows,
            crop.sx,
            crop.sy,
            crop.sw,
            crop.sh,
          );
        }
      }
    }

    // Recorded outline, validation events only (WEB §4.2).
    if (showOutline && outline !== null) {
      ctx.save();
      ctx.lineWidth = 1.5;
      ctx.strokeStyle = OUTLINE_COLOUR;
      ctx.setLineDash([6, 4]);
      for (const ring of outline) {
        if (ring.length === 0) {
          continue;
        }
        ctx.beginPath();
        const first = worldToBasemapPixel(renderGrid, ring[0]![0], ring[0]![1]);
        ctx.moveTo(first.x, first.y);
        for (let i = 1; i < ring.length; i++) {
          const point = worldToBasemapPixel(
            renderGrid,
            ring[i]![0],
            ring[i]![1],
          );
          ctx.lineTo(point.x, point.y);
        }
        ctx.closePath();
        ctx.stroke();
      }
      ctx.restore();
    }

    // Element lines from RunRecord.element_stats[i].line (WEB §4.2).
    const stats = run.element_stats ?? [];
    ctx.save();
    ctx.lineWidth = 2;
    ctx.strokeStyle = DEFENCE_COLOUR;
    ctx.fillStyle = DEFENCE_COLOUR;
    ctx.font = "11px sans-serif";
    for (let i = 0; i < stats.length; i++) {
      const line = stats[i]?.line;
      if (!line || line.length === 0) {
        continue;
      }
      const points: Array<{ x: number; y: number }> = [];
      for (const pair of line) {
        const x = pair[0];
        const y = pair[1];
        if (typeof x !== "number" || typeof y !== "number") {
          continue;
        }
        points.push(worldToBasemapPixel(renderGrid, x, y));
      }
      if (points.length === 0) {
        continue;
      }
      ctx.beginPath();
      ctx.moveTo(points[0]!.x, points[0]!.y);
      for (let j = 1; j < points.length; j++) {
        ctx.lineTo(points[j]!.x, points[j]!.y);
      }
      ctx.stroke();
      // Labels follow ElementStats.index (1-based E1…E6), not list position:
      // the compiler can omit an element's stats, leaving gaps in index.
      const elementNumber = (stats[i]?.index ?? i) + 1;
      ctx.fillText(`E${elementNumber}`, points[0]!.x + 4, points[0]!.y - 4);
    }
    ctx.restore();
  }, [
    run,
    frames,
    frameCount,
    frameIndex,
    difference,
    baselineMax,
    outline,
    showOutline,
    basemap,
    grid,
    renderGrid,
    width,
    height,
  ]);

  const frameTimes = frames?.header.frame_times_s ?? [];
  const frameTime = frameTimes[frameIndex];

  return (
    <div className="flex flex-col gap-1">
      <div className="relative">
        <canvas
          ref={canvasRef}
          width={width}
          height={height}
          aria-label="Depth map"
          className="block h-auto w-full rounded border border-panel"
        />
        {pins.map((pin) => (
          <div
            key={pin.key}
            className="absolute z-20 -translate-x-1/2 -translate-y-1/2"
            style={{
              left: `${(pin.x / width) * 100}%`,
              top: `${(pin.y / height) * 100}%`,
            }}
          >
            <button
              type="button"
              aria-label={`${pin.severity} ${pin.code}: ${pin.message}`}
              title={pin.message}
              onMouseEnter={() => setHoveredPin(pin.key)}
              onMouseLeave={() =>
                setHoveredPin((key) => (key === pin.key ? null : key))
              }
              onFocus={() => setHoveredPin(pin.key)}
              onBlur={() =>
                setHoveredPin((key) => (key === pin.key ? null : key))
              }
              className={`flex h-4 w-4 items-center justify-center rounded-full border bg-bg/90 text-[9px] font-bold leading-none ${
                SEVERITY_PIN_CLASS[pin.severity] ?? "border-muted text-muted"
              }`}
            >
              !
            </button>
            {hoveredPin === pin.key && (
              <div
                role="tooltip"
                className={`pointer-events-none absolute bottom-full z-10 mb-1 w-max max-w-[220px] rounded border border-panel bg-bg/95 px-2 py-1 text-[11px] text-text ${
                  pin.x / width > 0.75
                    ? "right-0"
                    : pin.x / width < 0.25
                      ? "left-0"
                      : "left-1/2 -translate-x-1/2"
                }`}
              >
                {pin.message}
              </div>
            )}
          </div>
        ))}
        {!run.simulated && (
          <div className="pointer-events-none absolute inset-0 flex items-center justify-center bg-bg/70 text-xs text-muted">
            Not simulated — no flood frames
          </div>
        )}
        {run.simulated && frames === null && framesError === null && (
          <div className="pointer-events-none absolute inset-0 flex items-center justify-center bg-bg/70 text-xs text-muted">
            Loading flood frames…
          </div>
        )}
        {framesError !== null && (
          <div
            role="alert"
            className="pointer-events-none absolute inset-x-0 bottom-0 bg-bg/85 px-2 py-1 text-xs text-flooded"
          >
            Flood frames failed to load: {framesError}
          </div>
        )}
      </div>

      {difference && (
        <div className="text-xs text-muted">
          Max depth vs do nothing:{" "}
          <span className="text-protected">green drier</span> ·{" "}
          <span className="text-flooded">red wetter</span> (±1 m)
        </div>
      )}

      {frames && frameCount > 0 && !difference && (
        <div className="flex items-center gap-2 text-xs text-muted">
          <button
            type="button"
            className="rounded border border-panel px-1.5 py-0.5 text-text"
            onClick={() => {
              if (playing) {
                setScrub(frameIndex);
                setPlaying(false);
              } else {
                setScrub(null);
                setPlaying(true);
              }
            }}
          >
            {playing ? "Pause" : "Play"}
          </button>
          <input
            type="range"
            aria-label="Frame time"
            min={0}
            max={frameCount - 1}
            step={1}
            value={frameIndex}
            className="min-w-0 flex-1"
            onChange={(event) => {
              setScrub(Number(event.target.value));
              setPlaying(false);
            }}
          />
          <span className="w-16 shrink-0 text-right tabular-nums">
            {frameTime !== undefined
              ? `${frameTime.toFixed(0)} s`
              : `frame ${frameIndex + 1}/${frameCount}`}
          </span>
        </div>
      )}
    </div>
  );
}
