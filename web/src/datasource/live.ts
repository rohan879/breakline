import type {
  BriefParseResult,
  DataIndex,
  Event,
  Health,
  RunRecord,
  RunRequest,
  SessionEvent,
  SessionInfo,
  SessionRequest,
  SiteManifest,
} from "../contracts";
import {
  abortError,
  createFramesLoader,
  fetchJson,
  fetchText,
  postJson,
} from "./shared";
import type { DataSource } from "./types";

export const LIVE_DATA_BASE = "/api/data";
export const API_BASE = "/api";

const EVENT_SOURCE_CLOSED = 2;

async function* liveEvents(
  sessionId: string,
  signal: AbortSignal,
): AsyncGenerator<SessionEvent> {
  const url = `${API_BASE}/sessions/${encodeURIComponent(sessionId)}/stream`;
  const queue: SessionEvent[] = [];
  let finished = false;
  let failure: unknown = null;
  let wake: (() => void) | null = null;
  // The stream replays all past events after every reconnect (CONTRACTS §7);
  // drop anything at or before the last event already yielded.
  let lastSeq: number | null = null;

  const notify = () => {
    const pending = wake;
    wake = null;
    pending?.();
  };

  const source = new EventSource(url);
  source.onmessage = (message: MessageEvent) => {
    let event: SessionEvent;
    try {
      event = JSON.parse(message.data) as SessionEvent;
    } catch (error) {
      failure = error;
      finished = true;
      source.close();
      notify();
      return;
    }
    queue.push(event);
    if (event.type === "session.completed" || event.type === "session.failed") {
      finished = true;
      source.close();
    }
    notify();
  };
  source.onerror = () => {
    if (!finished && source.readyState === EVENT_SOURCE_CLOSED) {
      failure = new Error("session event stream closed unexpectedly");
      finished = true;
      source.close();
      notify();
    }
  };
  const onAbort = () => {
    if (!failure) {
      failure = abortError();
    }
    finished = true;
    source.close();
    notify();
  };
  signal.addEventListener("abort", onAbort, { once: true });

  try {
    while (true) {
      if (signal.aborted) {
        throw abortError();
      }
      const next = queue.shift();
      if (next !== undefined) {
        if (lastSeq !== null && next.seq <= lastSeq) {
          continue;
        }
        lastSeq = next.seq;
        yield next;
        continue;
      }
      if (failure !== null) {
        throw failure;
      }
      if (finished) {
        return;
      }
      await new Promise<void>((resolve) => {
        wake = resolve;
      });
    }
  } finally {
    signal.removeEventListener("abort", onAbort);
    source.close();
  }
}

export function createLiveSource(): DataSource {
  const frames = createFramesLoader(LIVE_DATA_BASE);
  return {
    mode: "live",
    index: () => fetchJson<DataIndex>(`${LIVE_DATA_BASE}/index.json`),
    manifest: (siteId) =>
      fetchJson<SiteManifest>(
        `${LIVE_DATA_BASE}/sites/${siteId}/manifest.json`,
      ),
    assetUrl: (siteId, file) => `${LIVE_DATA_BASE}/sites/${siteId}/web/${file}`,
    event: (siteId, eventId) =>
      fetchJson<Event>(
        `${LIVE_DATA_BASE}/sites/${siteId}/events/${eventId}.json`,
      ),
    session: (sessionId) =>
      fetchJson<SessionInfo>(
        `${LIVE_DATA_BASE}/sessions/${sessionId}/session.json`,
      ),
    // The live stream is not paced: speed is ignored.
    events: (sessionId, { signal }) => liveEvents(sessionId, signal),
    eventsText: (sessionId, signal) =>
      fetchText(`${LIVE_DATA_BASE}/sessions/${sessionId}/events.jsonl`, signal),
    frames,
    health: () => fetchJson<Health>(`${API_BASE}/health`),
    startSession: (req: SessionRequest) =>
      postJson<SessionInfo>(`${API_BASE}/sessions`, req),
    cancel: (sessionId) =>
      postJson<SessionInfo>(
        `${API_BASE}/sessions/${encodeURIComponent(sessionId)}/cancel`,
      ),
    runScheme: (req: RunRequest) =>
      postJson<RunRecord>(`${API_BASE}/runs`, req),
    parseBrief: (siteId, text) =>
      postJson<BriefParseResult>(`${API_BASE}/brief/parse`, {
        site_id: siteId,
        text,
      }),
  };
}
