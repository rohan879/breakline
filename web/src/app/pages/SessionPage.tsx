import { useParams } from "react-router-dom";

import { Panel } from "../Panel";

export function SessionPage() {
  const { sessionId } = useParams();

  return (
    <div className="flex min-h-screen min-w-[1280px] flex-col">
      <header className="flex h-12 items-center gap-4 border-b border-panel px-6 text-sm">
        <h1 className="font-semibold">Breakline</h1>
        <span className="text-muted" aria-label="Site">
          Site
        </span>
        <span className="text-muted" aria-label="Event">
          Event
        </span>
        <span className="rounded border border-panel px-2 text-xs text-muted">
          Arm
        </span>
        <span className="rounded border border-panel px-2 text-xs text-muted">
          LIVE/REPLAY
        </span>
        <span className="ml-auto text-xs text-muted">Speed</span>
        <span className="sr-only">{sessionId}</span>
      </header>
      <div className="grid flex-1 grid-cols-[260px_minmax(0,1fr)_360px] grid-rows-[minmax(0,1fr)_auto] gap-2 p-2">
        <Panel label="Brief">Read-only brief summary</Panel>
        <Panel label="Wall">
          Wall 4×4 (round N of 8, ◀ ▶ round scrubber)
        </Panel>
        <Panel label="Detail">Detail of the selected run</Panel>
        <div className="col-span-3 grid grid-cols-[minmax(0,1fr)_320px] gap-2">
          <Panel label="Progress chart">
            Best feasible score vs seconds (toggle: vs simulations)
          </Panel>
          <Panel label="Round timing">Round timing bars</Panel>
        </div>
      </div>
    </div>
  );
}
