import { useEffect, useRef, useState, type PointerEvent } from "react";

import { attributionLines } from "../app/attribution";
import { methodLabel } from "../app/landing";
import { DISCLAIMER } from "../content/disclaimer";
import { dataSource as defaultSource, type DataSource } from "../datasource";
import { loadHeroData, type HeroData, type HeroRun } from "./data";
import { isBaselineRun, VERIFIED_BASELINE_RUN } from "./runs";
import { HeroScene, type HeroStatus } from "./scene";

export interface Hero3DProps {
  sessionId: string;
  /** Defaults to the 48 h do-nothing run, falling back to the screen-window `b-nothing`. */
  runId?: string;
  /** Scheme shown in the right half of a split-screen compare. */
  compareRunId?: string | null;
  /** `?capture=1`: no UI, scripted 20 s camera path. */
  capture?: boolean;
  source?: DataSource;
}

type LoadState =
  | { kind: "loading" }
  | { kind: "error"; message: string }
  | { kind: "ready"; data: HeroData };

const LOADING: LoadState = { kind: "loading" };

const dateFormat = new Intl.DateTimeFormat("en-GB", {
  timeZone: "UTC",
  weekday: "short",
  day: "numeric",
  month: "short",
  year: "numeric",
  hour: "2-digit",
  minute: "2-digit",
});

function runLabel({ record, window }: HeroRun): string {
  const name = isBaselineRun(record.run_id) ? "Do nothing" : record.scheme.label;
  const hours = Math.round((window.end_s - window.start_s) / 3600);
  const span = record.window === "full" ? `${hours} h` : `${hours} h screening`;
  return `${name} · ${span}`;
}

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

export function Hero3D({
  sessionId,
  runId = VERIFIED_BASELINE_RUN,
  compareRunId = null,
  capture = false,
  source = defaultSource,
}: Hero3DProps) {
  const key = JSON.stringify([sessionId, runId, compareRunId]);
  const [loaded, setLoaded] = useState<{ key: string; state: LoadState }>({
    key: "",
    state: LOADING,
  });
  const load = loaded.key === key ? loaded.state : LOADING;
  const [status, setStatus] = useState<HeroStatus | null>(null);
  const [split, setSplit] = useState(0.5);
  // A new scene starts at the divider's current position.
  const splitRef = useRef(0.5);
  const viewport = useRef<HTMLDivElement>(null);
  const scene = useRef<HeroScene | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    loadHeroData(source, sessionId, runId, compareRunId, controller.signal)
      .then((data) => setLoaded({ key, state: { kind: "ready", data } }))
      .catch((error: unknown) => {
        if (!controller.signal.aborted) {
          setLoaded({
            key,
            state: { kind: "error", message: errorMessage(error) },
          });
        }
      });
    return () => controller.abort();
  }, [source, key, sessionId, runId, compareRunId]);

  useEffect(() => {
    const container = viewport.current;
    if (load.kind !== "ready" || container === null) return;
    let cancelled = false;
    HeroScene.create(container, load.data, { capture, onStatus: setStatus })
      .then((created) => {
        if (cancelled) {
          created.dispose();
        } else {
          created.setSplit(splitRef.current);
          scene.current = created;
        }
      })
      .catch((error: unknown) => {
        if (!cancelled) {
          setLoaded({
            key,
            state: {
              kind: "error",
              message: `3D view failed: ${errorMessage(error)}`,
            },
          });
        }
      });
    return () => {
      cancelled = true;
      scene.current?.dispose();
      scene.current = null;
      setStatus(null);
    };
  }, [load, key, capture]);

  const onDividerMove = (event: PointerEvent<HTMLDivElement>) => {
    if (!event.currentTarget.hasPointerCapture(event.pointerId)) return;
    const rect = viewport.current?.getBoundingClientRect();
    if (rect === undefined || rect.width === 0) return;
    const fraction = Math.min(Math.max((event.clientX - rect.left) / rect.width, 0), 1);
    splitRef.current = fraction;
    setSplit(fraction);
    scene.current?.setSplit(fraction);
  };

  const data = load.kind === "ready" ? load.data : null;
  const showUi = !capture;
  const stopOrbit = () => scene.current?.stopAutoOrbit();
  const method = data && methodLabel(
    (data.compare ?? data.primary).record.scheme.origin.kind === "random"
      ? "random"
      : data.info.arm.arm_id,
  );
  const statusLogged =
    data !== null &&
    (data.compare ?? data.primary).record.flooded_buildings != null;
  const captureState =
    load.kind === "error" ? "error" : (status?.captureState ?? "loading");

  return (
    <div
      className="relative h-full w-full overflow-hidden bg-bg text-text"
      onPointerDownCapture={stopOrbit}
      onKeyDownCapture={stopOrbit}
      onWheelCapture={stopOrbit}
      data-capture-state={capture ? captureState : undefined}
      data-fps={status?.fps?.toFixed(1)}
    >
      <div ref={viewport} className="absolute inset-0" />

      {load.kind === "loading" && (
        <p className="absolute inset-0 grid place-items-center text-sm text-muted">
          Loading 3D flood replay…
        </p>
      )}
      {load.kind === "error" && (
        <p
          role="alert"
          className="absolute inset-x-0 top-1/3 mx-auto max-w-lg rounded border border-flooded bg-panel p-4 text-sm"
        >
          {load.message}
        </p>
      )}
      {status?.contextLost && (
        <p
          role="status"
          className="absolute inset-x-0 top-4 mx-auto w-fit rounded bg-panel px-3 py-2 text-sm"
        >
          Graphics context lost. Restoring…
        </p>
      )}

      {showUi && data !== null && data.compare !== null && (
        <div
          role="separator"
          aria-orientation="vertical"
          aria-label="Compare split"
          className="absolute inset-y-0 w-4 -translate-x-1/2 cursor-ew-resize touch-none"
          style={{ left: `${split * 100}%` }}
          onPointerDown={(e) => e.currentTarget.setPointerCapture(e.pointerId)}
          onPointerMove={onDividerMove}
        >
          <div className="mx-auto h-full w-0.5 bg-text/80" />
        </div>
      )}

      {showUi && data !== null && (
        <>
          <header className="pointer-events-none absolute inset-x-0 top-0 flex items-start justify-between gap-4 p-4">
            <div className="rounded bg-bg/70 px-3 py-2">
              <div className="mb-1 flex items-center gap-3 text-ui">
                <a
                  className="pointer-events-auto font-semibold text-action hover:underline"
                  href={`#/s/${encodeURIComponent(sessionId)}`}
                >
                  View search →
                </a>
                <span>{method}</span>
              </div>
              <h1 className="text-section font-semibold">
                {data.manifest.name} · {data.event.label}
              </h1>
              {data.compare === null && (
                <p className="text-xs text-muted">{runLabel(data.primary)}</p>
              )}
              {data.fellBack && (
                <p className="text-xs text-muted">
                  No full-window do-nothing run in this session: showing the screening run.
                </p>
              )}
              {!statusLogged && (
                <p className="text-xs text-muted">
                  This session predates logged building status: buildings are not coloured.
                </p>
              )}
            </div>
            {status !== null && (
              <div className="rounded bg-bg/70 px-3 py-2 text-right text-xs">
                <p className="text-sm tabular-nums">
                  {dateFormat.format(
                    Date.parse(data.event.start_utc) + status.time * 1000,
                  )}{" "}
                  UTC
                </p>
                <p className="text-muted tabular-nums">
                  {status.fps === null ? "— fps" : `${Math.round(status.fps)} fps`}
                  {status.terrainFactor !== 2 && " · reduced terrain"}
                </p>
              </div>
            )}
          </header>

          {data.compare !== null && (
            <div className="pointer-events-none absolute inset-x-0 top-36 flex justify-between px-4 text-ui">
              <span className="rounded bg-bg/70 px-2 py-1">{runLabel(data.primary)}</span>
              <span className="rounded bg-bg/70 px-2 py-1">{runLabel(data.compare)}</span>
            </div>
          )}

          <footer className="absolute inset-x-0 bottom-0 space-y-2 p-4">
            {statusLogged && (
              <p className="w-fit rounded bg-bg/85 px-3 py-1 text-ui">
                Building colours show outcomes over the whole window. Water shows the selected time.
              </p>
            )}
            {status !== null && (
              <div className="flex items-center gap-3 rounded bg-bg/70 px-3 py-2">
                <button
                  type="button"
                  className="w-16 rounded border border-control px-2 py-1 text-ui"
                  onClick={() =>
                    status.playing ? scene.current?.pause() : scene.current?.play()
                  }
                >
                  {status.playing ? "Pause" : "Play"}
                </button>
                <input
                  type="range"
                  aria-label="Time"
                  className="flex-1 accent-action"
                  min={status.start}
                  max={status.end}
                  step={60}
                  value={status.time}
                  onChange={(e) => {
                    scene.current?.pause();
                    scene.current?.seek(Number(e.target.value));
                  }}
                />
              </div>
            )}
            <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-muted">
              <ul className="flex flex-wrap gap-3 rounded bg-bg/70 px-3 py-1">
                {statusLogged && <li><span className="text-flooded">■</span> Flooded</li>}
                {statusLogged &&
                  (data.primaryReference !== null || data.compareReference !== null) && (
                  <li><span className="text-protected">■</span> Protected</li>
                )}
                <li><span className="text-muted">■</span> Other buildings</li>
                {data.outline !== null && <li>╌ Recorded outline</li>}
                {(data.compare ?? data.primary).geometry.element_stats?.length ? (
                  <li><span className="text-defence">■</span> Defence</li>
                ) : null}
              </ul>
              <p className="max-w-3xl rounded bg-bg/70 px-3 py-1">{DISCLAIMER}</p>
            </div>
            <p className="w-fit rounded bg-bg/85 px-3 py-1 text-caption text-muted">
              Attribution: {attributionLines([data.manifest]).join(" · ") || "—"}
            </p>
          </footer>
        </>
      )}
    </div>
  );
}

export default Hero3D;
