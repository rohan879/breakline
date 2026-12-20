import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";

import type { Brief, RunRecord } from "../contracts";
import type { DecodedFrames } from "../datasource/types";
import type { Stage, StageLayer, StageLine, XY } from "../stage/types";
import { depthOf, depthStep, type SandboxData } from "./data";
import {
  areaNames,
  buildingsInState,
  clusterBuildings,
  compareStates,
  hhmm,
  joinNames,
  peakFrameIndex,
  pinnedDiagnostics,
  timeDayLabel,
  verdictSentence,
  windowTime,
} from "./result";
import { Callouts, CompareLabels, DiagnosticPins, SwipeHandle, Timeline, Verdict } from "./ResultView";
import { focusPose, useStageFrame } from "./stageHooks";
import { UnderTheHood } from "./UnderTheHood";

const PLAY_STEP_MS = 600;

function resultLines(record: RunRecord, style: StageLine["style"]): StageLine[] {
  return (record.element_stats ?? []).flatMap((s) => {
    const coords = (s.line ?? []).filter((p): p is [number, number] => typeof p[0] === "number" && typeof p[1] === "number");
    return coords.length >= 2 ? [{ id: `e${s.index}`, coords, style, crestAboveGroundM: s.mean_height_m }] : [];
  });
}

/**
 * A simulated run against do nothing on the stage: swipe compare through the
 * kept buildings ("hold W to see without"), verdict, callouts, pinned
 * diagnostics, one clock for both sides, and the Under-the-hood sheet.
 */
export function ResultScene({
  stage,
  data,
  brief,
  record,
  frames,
  eyebrow,
  subject,
  provenance,
  description,
  actions,
  chromeTop = 110,
}: {
  /** Top of the compare labels (lower when a banner sits above them). */
  chromeTop?: number;
  stage: Stage | null;
  data: SandboxData;
  brief: Brief;
  record: RunRecord;
  frames: DecodedFrames;
  eyebrow: string;
  subject: string;
  provenance: string;
  description?: string;
  actions: (openHood: () => void) => ReactNode;
}) {
  useStageFrame(stage);
  const metrics = record.metrics!;
  const event = data.event;
  const window_ = record.window === "full" ? event.full_window : event.screen_window;
  const times = frames.header.frame_times_s ?? [];
  const peakIdx = peakFrameIndex(event, window_, times);
  const [frame, setFrame] = useState(peakIdx);
  const [playing, setPlaying] = useState(false);
  const [holding, setHolding] = useState(false);
  const [hood, setHood] = useState(false);

  const states = useMemo(
    () => compareStates(data.buildings, record.flooded_buildings ?? [], data.base.record.flooded_buildings ?? []),
    [data, record],
  );
  const kept = useMemo(() => clusterBuildings(buildingsInState(data.buildings, states.withLine, "kept")), [data, states]);
  const newly = useMemo(() => clusterBuildings(buildingsInState(data.buildings, states.withLine, "newly")), [data, states]);
  const keptAreaNames = joinNames(areaNames(kept.flatMap((c) => c.areas), data.manifest.areas));

  const [splitPx, setSplitPx] = useState(() => {
    const w = window.innerWidth;
    const p = kept[0] && stage ? stage.project(kept[0].centroid) : null;
    const x = p && p.visible ? p.x : w * 0.55;
    return Math.min(w * 0.8, Math.max(w * 0.35, x));
  });

  const step = depthStep(frames);
  const baseStep = depthStep(data.base.frames);
  const withLayer: StageLayer = useMemo(
    () => ({
      depth: frames.frames[frame] ? depthOf(frames.frames[frame], step) : null,
      buildings: states.withLine,
      lines: resultLines(record, "defence"),
    }),
    [frames, frame, step, states, record],
  );
  const withoutLayer: StageLayer = useMemo(
    () => ({
      depth: data.base.frames.frames[frame] ? depthOf(data.base.frames.frames[frame], baseStep) : null,
      buildings: states.without,
      lines: [],
    }),
    [data, frame, baseStep, states],
  );

  useEffect(() => {
    if (!stage) return;
    stage.setDim(hood ? 0.35 : 0);
    stage.setCompare({ mode: "swipe", left: withLayer, right: withoutLayer, splitX: holding ? 0 : splitPx / window.innerWidth });
  }, [stage, withLayer, withoutLayer, splitPx, holding, hood]);
  useEffect(() => () => stage?.setCompare(null), [stage]);

  useEffect(() => {
    if (!playing) return;
    const id = window.setInterval(() => {
      setFrame((f) => {
        if (f + 1 >= times.length) {
          setPlaying(false);
          return f;
        }
        return f + 1;
      });
    }, PLAY_STEP_MS);
    return () => window.clearInterval(id);
  }, [playing, times.length]);

  useEffect(() => {
    const down = (e: KeyboardEvent) => {
      if ((e.key === "w" || e.key === "W") && !(e.target instanceof HTMLInputElement)) setHolding(true);
    };
    const up = (e: KeyboardEvent) => {
      if (e.key === "w" || e.key === "W") setHolding(false);
    };
    window.addEventListener("keydown", down);
    window.addEventListener("keyup", up);
    return () => {
      window.removeEventListener("keydown", down);
      window.removeEventListener("keyup", up);
    };
  }, []);

  const show = useCallback(
    (xy: XY) => {
      void stage?.flyTo(focusPose(data.grid, data.dem, xy), 900);
    },
    [stage, data],
  );

  const t = times[frame] ?? 0;
  const label = `${hhmm(windowTime(event, window_, t))}${frame === peakIdx ? " · peak" : ""}`;
  const diags = pinnedDiagnostics(record);
  const baseFlooded = data.base.record.metrics?.properties_flooded;

  return (
    <>
      {stage && !hood && (
        <>
          <Callouts stage={stage} kept={kept} newly={newly} keptProperties={metrics.properties_protected}
            keptBuildings={kept.reduce((s, c) => s + c.ids.length, 0)} keptAreaNames={keptAreaNames}
            diagnostics={diags} onShow={show} />
          <DiagnosticPins stage={stage} diagnostics={diags} />
          <SwipeHandle splitPx={holding ? 0 : splitPx}
            onSplit={(px) => setSplitPx(Math.min(window.innerWidth - 40, Math.max(40, px)))} />
          <CompareLabels splitPx={splitPx} withLabel={`With ${subject.toLowerCase()}`} withCount={metrics.properties_flooded}
            withoutCount={baseFlooded ?? metrics.properties_flooded + metrics.properties_protected - metrics.properties_newly_flooded}
            holding={holding} onHold={setHolding} top={chromeTop} />
        </>
      )}
      <div className="pointer-events-auto fixed left-12 top-[300px]">
        <Verdict eyebrow={eyebrow} metrics={metrics} brief={brief}
          sentence={description ?? verdictSentence(metrics, states.withLine, data.buildings, data.manifest.areas, subject)}>
          {actions(() => setHood(true))}
        </Verdict>
      </div>
      {times.length > 0 && (
        <Timeline frameTimes={times} index={frame} playing={playing} label={label}
          startLabel={timeDayLabel(windowTime(event, window_, 0))}
          endLabel={hhmm(windowTime(event, window_, window_.end_s - window_.start_s))}
          onIndex={(i) => {
            setPlaying(false);
            setFrame(i);
          }}
          onPlay={() => {
            if (!playing && frame >= times.length - 1) setFrame(0);
            setPlaying(!playing);
          }} />
      )}
      {hood && (
        <UnderTheHood record={record} brief={brief} event={event} dx={data.grid.dx}
          provenance={{
            origin: provenance,
            framesPath: record.frames_file ?? null,
            frameCount: frames.header.n_frames,
            frameStepS: times.length > 1 ? times[1]! - times[0]! : null,
          }}
          onLocate={show} onClose={() => setHood(false)} />
      )}
    </>
  );
}
