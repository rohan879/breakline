import type {
  DataIndex,
  Event,
  SessionEvent,
  SessionInfo,
  SiteManifest,
} from "../contracts";
import { abortError, createFramesLoader, fetchJson, fetchText } from "./shared";
import type { DataSource } from "./types";

export const REPLAY_BASE = "./replays";

function wait(ms: number, signal: AbortSignal): Promise<void> {
  if (signal.aborted) {
    return Promise.reject(abortError());
  }
  if (ms <= 0) {
    return Promise.resolve();
  }
  return new Promise((resolve, reject) => {
    const onAbort = () => {
      clearTimeout(timer);
      reject(abortError());
    };
    const timer = setTimeout(() => {
      signal.removeEventListener("abort", onAbort);
      resolve();
    }, ms);
    signal.addEventListener("abort", onAbort, { once: true });
  });
}

export function parseEventsJsonl(text: string): SessionEvent[] {
  const events: SessionEvent[] = [];
  for (const line of text.split("\n")) {
    const trimmed = line.trim();
    if (trimmed === "") {
      continue;
    }
    events.push(JSON.parse(trimmed) as SessionEvent);
  }
  return events;
}

async function* replayEvents(
  base: string,
  sessionId: string,
  opts: { speed: number; signal: AbortSignal },
): AsyncGenerator<SessionEvent> {
  const { speed, signal } = opts;
  if (!(speed > 0)) {
    throw new Error(`replay speed must be positive, got ${speed}`);
  }
  const url = `${base}/sessions/${sessionId}/events.jsonl`;
  const response = await fetch(url, { signal });
  if (!response.ok) {
    throw new Error(
      `GET ${url} failed: ${response.status} ${response.statusText}`,
    );
  }
  const events = parseEventsJsonl(await response.text());
  const start = performance.now();
  for (const event of events) {
    if (signal.aborted) {
      throw abortError();
    }
    if (speed !== Infinity) {
      const dueMs = (event.t / speed) * 1000;
      const elapsedMs = performance.now() - start;
      // Timers run on whole milliseconds: round up so an event is never
      // yielded before (now - start) * speed >= event.t.
      await wait(Math.ceil(dueMs - elapsedMs), signal);
    }
    yield event;
  }
}

export function createReplaySource(base: string = REPLAY_BASE): DataSource {
  const frames = createFramesLoader(base);
  return {
    mode: "replay",
    index: () => fetchJson<DataIndex>(`${base}/index.json`),
    manifest: (siteId) =>
      fetchJson<SiteManifest>(`${base}/sites/${siteId}/manifest.json`),
    assetUrl: (siteId, file) => `${base}/sites/${siteId}/web/${file}`,
    event: (siteId, eventId) =>
      fetchJson<Event>(`${base}/sites/${siteId}/events/${eventId}.json`),
    session: (sessionId) =>
      fetchJson<SessionInfo>(`${base}/sessions/${sessionId}/session.json`),
    events: (sessionId, opts) => replayEvents(base, sessionId, opts),
    eventsText: (sessionId, signal) =>
      fetchText(`${base}/sessions/${sessionId}/events.jsonl`, signal),
    frames,
  };
}
