import { useEffect, useRef, useState } from "react";

import { dataSource } from "../datasource";
import { BuildingLens } from "./Lens";
import type { StageScene } from "./scene";
import { loadSite, type LoadStep } from "./site";
import { useStageSite } from "./layers";
import { useSetStage } from "./StageProvider";

type HostState =
  | { kind: "loading"; steps: Partial<Record<LoadStep, string>> }
  | { kind: "error"; message: string }
  | { kind: "ready" };

/**
 * The one persistent stage canvas, mounted by the Shell behind every chapter.
 * three.js loads as its own chunk; the shell paints first.
 */
export function StageHost({ siteId, siteName, paused }: { siteId: string | null; siteName: string | null; paused: boolean }) {
  const holder = useRef<HTMLDivElement>(null);
  const setStage = useSetStage();
  const [scene, setScene] = useState<StageScene | null>(null);
  const [state, setState] = useState<HostState>({ kind: "loading", steps: {} });
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const el = holder.current;
    if (siteId === null || el === null) return;
    const abort = new AbortController();
    let built: StageScene | null = null;
    setState({ kind: "loading", steps: {} });
    const onStep = (step: LoadStep, detail: string) =>
      setState((s) => (s.kind === "loading" ? { kind: "loading", steps: { ...s.steps, [step]: detail } } : s));
    // Scenery is optional orientation detail: any failure leaves the stage without it.
    const scenery = import("./scenery").then((m) => m.loadScenery(dataSource, siteId, abort.signal)).catch(() => null);
    Promise.all([import("./scene"), loadSite(dataSource, siteId, abort.signal, onStep), scenery])
      .then(([mod, site, extra]) => {
        if (abort.signal.aborted) return;
        built = new mod.StageScene(el, site, extra);
        setScene(built);
        setStage(built);
        useStageSite.getState().setSite(site);
        // Dev builds expose the stage for console checks (compare modes, fps).
        if (import.meta.env.DEV) (window as unknown as { __stage?: StageScene }).__stage = built;
        setState({ kind: "ready" });
      })
      .catch((error: unknown) => {
        if (abort.signal.aborted) return;
        setState({ kind: "error", message: error instanceof Error ? error.message : String(error) });
      });
    return () => {
      abort.abort();
      setStage(null);
      useStageSite.getState().setSite(null);
      setScene(null);
      built?.dispose();
    };
  }, [siteId, attempt, setStage]);

  useEffect(() => {
    scene?.setPaused(paused);
  }, [scene, paused]);

  return (
    <>
      <div
        ref={holder}
        className="fixed inset-0 z-0 bg-[radial-gradient(ellipse_at_40%_45%,#2a4048_0%,#0b1d25_60%,#04121a_100%)]"
        data-testid="stage"
        aria-hidden="true"
      />
      {scene !== null && !paused && <BuildingLens scene={scene} />}
      {state.kind === "loading" && siteId !== null && (
        <div className="pointer-events-none fixed inset-0 z-30 grid place-items-center backdrop-blur-md">
          <div role="status" className="glass-dense animate-condense w-[400px] px-10 py-8 text-center">
            <div className="mx-auto mb-5 size-12 animate-spin rounded-full border-2 border-glass-edge border-t-lumen motion-reduce:animate-none" />
            <p className="font-display text-[2rem] leading-tight">Building {siteName ?? "the town"}</p>
            <p className="mt-2 text-ui text-mist">
              {state.steps.terrain ? `Terrain ${state.steps.terrain} ✓` : "Terrain…"}
              {" · "}
              {state.steps.buildings ? `${state.steps.buildings} ✓` : "buildings…"}
            </p>
            <div className="shimmer mx-auto mt-6 h-2 w-60 rounded-full bg-glass-edge" />
            <div className="shimmer mx-auto mt-2 h-2 w-44 rounded-full bg-glass-edge" />
          </div>
        </div>
      )}
      {state.kind === "error" && (
        <div className="fixed top-28 left-1/2 z-30 -translate-x-1/2">
          <div role="alert" className="glass-dense animate-condense max-w-xl px-6 py-5">
            <p className="font-semibold text-flooded">✕ The 3D town didn't load</p>
            <p className="mt-1 text-ui text-mist">The chapters and their numbers still work; only the town behind them is missing.</p>
            <div className="mt-4 flex items-center gap-4">
              <button
                type="button"
                className="rounded-full bg-lumen px-6 py-2 text-ui text-abyss shadow-[0_0_24px_rgb(143_243_255/0.35)]"
                onClick={() => setAttempt((n) => n + 1)}
              >
                Retry
              </button>
              <code className="font-mono text-label text-lumen">{state.message}</code>
            </div>
          </div>
        </div>
      )}
    </>
  );
}
