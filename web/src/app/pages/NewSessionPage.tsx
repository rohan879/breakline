import { useEffect, useMemo } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { useStore } from "zustand";

import { BriefPanel } from "../../brief/BriefPanel";
import { createBriefStore } from "../../brief/store";
import { dataSource } from "../../datasource";
import { initialSessionView } from "../../lib/reducer";
import { Wall } from "../../wall/Wall";
import { Panel } from "../Panel";

export function NewSessionPage() {
  const { siteId = "" } = useParams();
  const navigate = useNavigate();
  const isReplay = dataSource.mode === "replay";
  const store = useMemo(
    () => createBriefStore(dataSource, siteId),
    [siteId],
  );
  const emptyView = useMemo(() => initialSessionView(), []);

  useEffect(() => {
    if (!isReplay) {
      void store.getState().begin();
    }
    return () => store.getState().stop();
  }, [store, isReplay]);

  const load = useStore(store, (state) => state.load);
  const error = useStore(store, (state) => state.error);
  const manifest = useStore(store, (state) => state.manifest);

  return (
    <div className="mx-auto max-w-6xl p-8">
      <h1 className="text-2xl font-semibold">New session</h1>
      <p className="mt-1 text-sm text-muted">Site: {siteId}</p>
      {isReplay ? (
        <p className="mt-4 text-sm">Live mode needs the API — see README</p>
      ) : (
        <div className="mt-6 grid grid-cols-[360px_minmax(0,1fr)] gap-4">
          <Panel label="Brief">
            {load === "error" ? (
              <p role="alert" className="text-xs text-flooded">
                Failed to load site: {error}
              </p>
            ) : (
              <BriefPanel
                store={store}
                onStarted={(info) => navigate(`/s/${info.session_id}`)}
              />
            )}
          </Panel>
          <Panel label="Wall" className="min-h-[320px]">
            {manifest !== null && (
              <Wall
                view={emptyView}
                round={1}
                source={dataSource}
                siteId={siteId}
                manifest={manifest}
                latestRound={1}
                onChangeRound={() => undefined}
              />
            )}
          </Panel>
        </div>
      )}
    </div>
  );
}
