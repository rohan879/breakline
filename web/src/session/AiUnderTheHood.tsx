import { useCallback } from "react";

import type { RunRecord, SessionInfo } from "../contracts";
import { UnderTheHood } from "../draw/UnderTheHood";
import { focusPose } from "../draw/stageHooks";
import { useStage } from "../stage/StageProvider";
import type { XY } from "../stage/types";
import { aiOriginLine } from "./search";
import { useRunFrameInfo, useSessionContext } from "./stageData";

/**
 * The Under-the-hood sheet (WEB §4.2) for one AI proposal of a recorded
 * session: score, feasibility, metrics, compiler notes and impacts with
 * locate, timing, provenance and exports, from the run's own record.
 */
export function AiUnderTheHood({
  sessionId,
  info,
  run,
  onClose,
}: {
  sessionId: string;
  info: SessionInfo;
  run: RunRecord;
  onClose: () => void;
}) {
  const stage = useStage();
  const context = useSessionContext(info.site_id, info.brief.event_id);
  const frames = useRunFrameInfo(sessionId, run);
  const onLocate = useCallback(
    (xy: XY) => {
      if (context === null) return;
      void stage?.flyTo(focusPose(context.manifest.grid, context.dem, xy), 900);
    },
    [stage, context],
  );
  if (context === null) return null;
  const framesPath =
    frames?.framesPath ?? (run.frames_file ? `sessions/${sessionId}/${run.frames_file}` : null);
  return (
    <UnderTheHood
      record={run}
      brief={info.brief}
      event={context.event}
      dx={context.manifest.grid.dx}
      provenance={{
        origin: aiOriginLine(run, sessionId),
        framesPath,
        frameCount: frames?.frameCount ?? null,
        frameStepS: frames?.frameStepS ?? null,
      }}
      onLocate={onLocate}
      onClose={onClose}
      source="ai"
    />
  );
}
