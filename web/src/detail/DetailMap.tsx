import { useEffect, useRef, useState } from "react";

import type { GridSpec, RunRecord } from "../contracts";
import type { DecodedFrames } from "../lib/blf";
import { DEFENCE_RGB, applyColormap } from "../lib/colormap";
import { basemapCropRect, worldToBasemapPixel } from "../lib/geo";
import { useFrameClock } from "../wall/useFrameClock";

const DEFENCE_COLOUR = `rgb(${DEFENCE_RGB[0]}, ${DEFENCE_RGB[1]}, ${DEFENCE_RGB[2]})`;

export interface DetailMapProps {
  run: RunRecord;
  frames: DecodedFrames | null;
  framesError?: string | null;
  basemap: CanvasImageSource | null;
  grid: GridSpec;
  renderGrid: GridSpec;
}

/**
 * Large map at basemap resolution (WEB §4.2): depth animation over the
 * basemap with a time slider (frame times from the BLF header), plus element
 * lines labelled E1…E6 from the logged element stats.
 */
export function DetailMap({
  run,
  frames,
  framesError = null,
  basemap,
  grid,
  renderGrid,
}: DetailMapProps) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const frameCount = frames?.frames.length ?? 0;
  const [playing, setPlaying] = useState(true);
  const [scrub, setScrub] = useState<number | null>(null);
  const clockFrame = useFrameClock(playing ? frameCount : 0);
  const frameIndex =
    scrub !== null
      ? Math.min(scrub, Math.max(0, frameCount - 1))
      : frameCount > 0
        ? Math.min(clockFrame, frameCount - 1)
        : 0;

  const width = renderGrid.cols;
  const height = renderGrid.rows;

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
      const frame = frames.frames[frameIndex];
      if (frame) {
        const { rows, cols } = frames.header;
        const offscreen = document.createElement("canvas");
        offscreen.width = cols;
        offscreen.height = rows;
        const offCtx = offscreen.getContext("2d");
        if (offCtx) {
          const rgba = applyColormap(frame);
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
        {!run.simulated && (
          <div className="absolute inset-0 flex items-center justify-center bg-bg/70 text-xs text-muted">
            Not simulated — no flood frames
          </div>
        )}
        {run.simulated && frames === null && framesError === null && (
          <div className="absolute inset-0 flex items-center justify-center bg-bg/70 text-xs text-muted">
            Loading flood frames…
          </div>
        )}
        {framesError !== null && (
          <div
            role="alert"
            className="absolute inset-x-0 bottom-0 bg-bg/85 px-2 py-1 text-xs text-flooded"
          >
            Flood frames failed to load: {framesError}
          </div>
        )}
      </div>

      {frames && frameCount > 0 && (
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
