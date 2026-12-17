import { Panel } from "../Panel";

export function LandingPage() {
  return (
    <div className="mx-auto max-w-6xl p-8">
      <h1 className="text-2xl font-semibold">Breakline</h1>
      <div className="mt-6 grid gap-4">
        <Panel label="Sites">Site cards</Panel>
        <Panel label="Showcase sessions">Showcase sessions</Panel>
        <Panel label="Links">3D flood replay · race · evidence</Panel>
      </div>
    </div>
  );
}
