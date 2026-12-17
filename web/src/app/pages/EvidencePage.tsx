import { Panel } from "../Panel";

export function EvidencePage() {
  return (
    <div className="mx-auto max-w-6xl p-8">
      <h1 className="text-2xl font-semibold">Evidence</h1>
      <div className="mt-6">
        <Panel label="Evidence">Validation, engine speed, AI contribution, robustness, cost, user value</Panel>
      </div>
    </div>
  );
}
