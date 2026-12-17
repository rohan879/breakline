import { useParams } from "react-router-dom";

import { dataSource } from "../../datasource";
import { Panel } from "../Panel";

export function NewSessionPage() {
  const { siteId } = useParams();
  const isReplay = dataSource.mode === "replay";

  return (
    <div className="mx-auto max-w-6xl p-8">
      <h1 className="text-2xl font-semibold">New session</h1>
      <p className="mt-1 text-sm text-muted">Site: {siteId}</p>
      {isReplay ? (
        <p className="mt-4 text-sm">
          Live mode needs the API — see README
        </p>
      ) : (
        <div className="mt-6 grid grid-cols-[360px_minmax(0,1fr)] gap-4">
          <Panel label="Brief">Brief panel</Panel>
          <Panel label="Wall">Empty wall</Panel>
        </div>
      )}
    </div>
  );
}
