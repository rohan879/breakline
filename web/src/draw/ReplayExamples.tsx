import { useEffect, useMemo, useState } from "react";

import { methodLabel } from "../app/landing";
import type { RunRecord, SessionInfo } from "../contracts";
import { dataSource } from "../datasource";
import type { DecodedFrames } from "../datasource/types";
import type { Stage } from "../stage/types";
import { recordedExamples, sessionFrames, type SandboxData } from "./data";
import { ResultScene } from "./ResultScene";
import { dateLabel } from "./result";

/** The repository's README, where the run-it-yourself steps live. */
export const RUN_LOCALLY_URL = "https://github.com/rohan879/breakline#readme";

/** What a recorded run is, in plain words: who proposed it and when it was recorded. */
export function exampleOrigin(record: RunRecord, session: SessionInfo): { eyebrow: string; who: string } {
  const o = record.scheme.origin;
  switch (o.kind) {
    case "ai":
      return {
        eyebrow: `Recorded example · AI proposal${o.round != null ? `, round ${o.round}` : ""}`,
        who: `proposed by the ${methodLabel(session.arm.arm_id)} model`,
      };
    case "random":
      return { eyebrow: "Recorded example · random search", who: "found by random search" };
    case "nsga":
      return { eyebrow: "Recorded example · NSGA-II", who: "found by the NSGA-II search" };
    default:
      return { eyebrow: "Recorded example", who: "recorded" };
  }
}

export function exampleDescription(record: RunRecord, session: SessionInfo): string {
  return `${record.scheme.label}, ${exampleOrigin(record, session).who}. Recorded on ${dateLabel(session.created_utc)}, replayed here exactly.`;
}

/** Replay mode (J10): no simulation; recorded examples labelled as exactly what they are. */
export function ReplayExamples({ stage, data }: { stage: Stage | null; data: SandboxData }) {
  const examples = useMemo(() => recordedExamples(data.records), [data]);
  const [pick, setPick] = useState(0);
  const [frames, setFrames] = useState<{ runId: string; frames: DecodedFrames } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const record = examples[pick];

  useEffect(() => {
    if (!record) return;
    let live = true;
    sessionFrames(dataSource, data.session.session_id, record).then(
      (f) => live && setFrames({ runId: record.run_id, frames: f }),
      (e: unknown) => live && setError(e instanceof Error ? e.message : String(e)),
    );
    return () => {
      live = false;
    };
  }, [record, data]);

  const banner = (
    <div className="pointer-events-auto glass fixed left-1/2 top-[100px] z-20 flex -translate-x-1/2 items-center gap-4 py-2 pl-5 pr-2 text-ui" style={{ borderRadius: 999 }}>
      <span aria-hidden className="h-2 w-2 rounded-full bg-defence" />
      <span><b>Replay mode.</b> Live simulation runs on your own machine; this public page replays recorded runs.</span>
      <a href={RUN_LOCALLY_URL} target="_blank" rel="noreferrer" className="rounded-full border border-mist/40 px-4 py-1.5 font-semibold">
        How to run locally
      </a>
    </div>
  );

  if (!record) {
    return (
      <>
        {banner}
        <p className="glass-dense fixed left-12 top-[300px] max-w-md p-6 text-ui text-mist">
          This recording has no simulated proposals to replay.
        </p>
      </>
    );
  }
  return (
    <>
      {banner}
      {error && <p role="alert" className="glass-dense fixed left-12 top-[200px] p-4 text-ui text-flooded">{error}</p>}
      {frames?.runId === record.run_id && (
        <ResultScene key={record.run_id} stage={stage} data={data} brief={data.session.brief} record={record}
          frames={frames.frames} chromeTop={180} eyebrow={exampleOrigin(record, data.session).eyebrow} subject="This scheme"
          description={exampleDescription(record, data.session)}
          provenance={`${record.scheme.origin.strategist ?? record.scheme.origin.kind} · session ${data.session.session_id}`}
          actions={(openHood) => (
            <>
              <a href={RUN_LOCALLY_URL} target="_blank" rel="noreferrer"
                className="rounded-full bg-lumen px-6 py-3 text-ui font-semibold text-abyss shadow-[0_0_32px_rgb(143_243_255/0.35)]">
                Run locally to try your own line →
              </a>
              <button type="button" className="text-ui font-semibold text-lumen" onClick={openHood}>Under the hood ›</button>
            </>
          )} />
      )}
      {examples.length > 1 && (
        <section aria-label="Other recorded examples" className="pointer-events-auto glass-dense fixed bottom-[72px] left-12 w-[34rem] p-5">
          <h2 className="label text-mist">Other recorded examples</h2>
          <ul className="mt-2">
            {examples.map((r, i) => i === pick ? null : (
              <li key={r.run_id}>
                <button type="button" onClick={() => setPick(i)} className="flex w-full justify-between gap-4 py-1.5 text-left text-ui hover:text-lumen">
                  <span>{r.scheme.label}</span>
                  <span className="shrink-0 text-mist">{r.metrics!.properties_protected} dry · {r.metrics!.properties_newly_flooded} newly flooded</span>
                </button>
              </li>
            ))}
          </ul>
        </section>
      )}
    </>
  );
}
