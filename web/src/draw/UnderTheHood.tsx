import { useEffect, useRef } from "react";

import type { Brief, Diagnostic, Event, RunRecord } from "../contracts";
import { metricRows } from "../detail/metrics";
import { runGeoJson, runJson } from "../detail/export";
import { formatScore, modelLabel } from "../lib/format";
import type { XY } from "../stage/types";
import { topDiagnosticMessage } from "../wall/tileInfo";
import { briefFailures, diagnosticXY, windowHours, windowLabel } from "./result";

function download(name: string, text: string, type: string) {
  const url = URL.createObjectURL(new Blob([text], { type }));
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  URL.revokeObjectURL(url);
}

function DiagnosticList({ items, onLocate }: { items: Diagnostic[]; onLocate: (xy: XY) => void }) {
  if (items.length === 0) return <p className="mt-2 text-ui text-mist">None.</p>;
  return (
    <ul className="mt-2 divide-y divide-glass-edge">
      {items.map((d, i) => {
        const xy = diagnosticXY(d);
        return (
          <li key={`${d.code}-${i}`} className="flex gap-3 py-2 text-ui">
            <span aria-label={d.severity} className={d.severity === "critical" ? "text-flooded" : "text-defence"}>
              {d.severity === "critical" ? "✕" : "!"}
            </span>
            <span className="flex-1">{d.message}</span>
            {xy && (
              <button type="button" className="font-mono text-label text-lumen hover:underline" onClick={() => onLocate(xy)}>
                locate
              </button>
            )}
          </li>
        );
      })}
    </ul>
  );
}

export function UnderTheHood({
  record,
  brief,
  event,
  dx,
  provenance,
  onLocate,
  onClose,
  source = "user",
}: {
  record: RunRecord;
  brief: Brief;
  event: Event;
  dx: number;
  /** Who proposed it; the frames' data-tree path. */
  provenance: { origin: string; framesPath: string | null; frameCount: number | null; frameStepS: number | null };
  onLocate: (xy: XY) => void;
  onClose: () => void;
  /** "user" for the sandbox's own lines, "ai" for a model's proposals. */
  source?: "user" | "ai";
}) {
  const closeRef = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    closeRef.current?.focus();
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  const m = record.metrics;
  const compiler = (record.diagnostics ?? []).filter((d) => d.source === "compiler");
  const impacts = (record.diagnostics ?? []).filter((d) => d.source !== "compiler");
  const win = record.window === "full" ? event.full_window : event.screen_window;
  const failures = m ? briefFailures(m, brief) : [];
  return (
    <aside role="dialog" aria-label="Under the hood"
      className="glass-dense fixed bottom-0 right-0 top-[96px] z-30 w-[760px] overflow-y-auto rounded-r-none p-9 [animation:condense_480ms_var(--ease-condense)_both]">
      <div className="flex items-baseline gap-4">
        <h2 className="font-display text-[2.75rem] leading-none">Under the hood</h2>
        <span className="font-mono text-label text-mist">run {record.run_id}</span>
        <button ref={closeRef} type="button" onClick={onClose} className="ml-auto text-ui text-lumen">Close ✕</button>
      </div>
      <div className="mt-6 grid grid-cols-2 gap-8">
        <div>
          <p className="label text-mist">Score</p>
          {record.simulated && m ? (
            <>
              <p className="mt-1 flex items-baseline gap-3">
                <span className="font-mono text-[2.75rem] leading-none">{formatScore(m.score)}</span>
                <span className={m.feasible ? "text-kept" : "text-flooded"}>{m.feasible ? "✓ Feasible" : "✕ Infeasible"}</span>
              </p>
              {!m.feasible && (
                <p className="mt-2 text-ui text-mist">Fails the brief: {failures.join("; ")}. Feasibility overrides score.</p>
              )}
              <table className="mt-4 w-full font-mono text-label">
                <tbody>
                  {metricRows(m).filter((r) => r.key !== "score" && r.key !== "feasible").map((r) => (
                    <tr key={r.key} className="border-b border-glass-edge">
                      <td className="py-1.5 text-mist">{r.label}</td>
                      <td className="py-1.5 text-right">{r.value}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </>
          ) : (
            <p className="mt-2 text-ui text-mist">
              Not simulated: {topDiagnosticMessage(record) ?? "the compiler rejected the line"}.
            </p>
          )}
        </div>
        <div>
          <p className="label text-mist">
            Compiler · how {source === "ai" ? "the line" : "your line"} met the terrain
          </p>
          <DiagnosticList items={compiler} onLocate={onLocate} />
          <p className="label mt-6 text-mist">Impacts · what the flood did</p>
          <DiagnosticList items={impacts} onLocate={onLocate} />
        </div>
      </div>
      <div className="mt-8 grid grid-cols-2 gap-8 border-t border-glass-edge pt-6 font-mono text-label">
        <div>
          <p className="label font-sans text-mist">Timing</p>
          <p className="mt-2">simulation wall time {record.sim_wall_s != null ? `${record.sim_wall_s.toFixed(1)} s` : "—"}</p>
          <p>window {windowLabel(event, win)} ({record.window}, {windowHours(win)})</p>
          {provenance.frameCount != null && provenance.frameStepS != null && (
            <p>frames {provenance.frameCount} × {Math.round(provenance.frameStepS / 60)} min · {dx} m grid</p>
          )}
        </div>
        <div>
          <p className="label font-sans text-mist">Provenance</p>
          <p className="mt-2">{provenance.origin}</p>
          {record.scheme.origin.model && <p>model {modelLabel(record.scheme.origin.model)}</p>}
          {provenance.framesPath && <p className="break-all">frames {provenance.framesPath}</p>}
        </div>
      </div>
      <div className="mt-8 flex gap-3">
        <button type="button" className="rounded-full border border-mist/40 px-4 py-2 text-ui"
          onClick={() => download(`${record.run_id}.json`, runJson(record), "application/json")}>
          Export JSON
        </button>
        <button type="button" className="rounded-full border border-mist/40 px-4 py-2 text-ui"
          onClick={() => download(`${record.run_id}.geojson`, runGeoJson(record), "application/geo+json")}>
          Export GeoJSON
        </button>
      </div>
    </aside>
  );
}
