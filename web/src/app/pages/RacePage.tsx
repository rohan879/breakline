import { useSearchParams } from "react-router-dom";

import { Panel } from "../Panel";

export function RacePage() {
  const [params] = useSearchParams();
  const a = params.get("a");
  const b = params.get("b");

  return (
    <div className="mx-auto max-w-6xl p-8">
      <h1 className="text-2xl font-semibold">Race</h1>
      <p className="mt-1 text-sm text-muted">
        Session a: {a ?? "—"} · Session b: {b ?? "—"}
      </p>
      <div className="mt-6 grid grid-cols-2 gap-4">
        <Panel label="Session a">Race view</Panel>
        <Panel label="Session b">Race view</Panel>
      </div>
    </div>
  );
}
