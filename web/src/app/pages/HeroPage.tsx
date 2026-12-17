import { useParams, useSearchParams } from "react-router-dom";

import { Panel } from "../Panel";

export function HeroPage() {
  const { sessionId } = useParams();
  const [params] = useSearchParams();
  const run = params.get("run");
  const compare = params.get("compare");

  return (
    <div className="flex min-h-screen flex-col p-4">
      <h1 className="sr-only">3D flood replay</h1>
      <Panel label="3D flood replay" className="flex-1">
        Session: {sessionId ?? "—"} · run: {run ?? "—"} · compare:{" "}
        {compare ?? "—"}
      </Panel>
    </div>
  );
}
