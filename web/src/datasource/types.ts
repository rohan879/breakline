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
import type { DecodedFrames } from "../lib/blf";

export type { DecodedFrames };

export interface DataSource {
  mode: "live" | "replay";
  index(): Promise<DataIndex>;
  manifest(siteId: string): Promise<SiteManifest>;
  assetUrl(siteId: string, file: string): string;
  event(siteId: string, eventId: string): Promise<Event>;
  session(sessionId: string): Promise<SessionInfo>;
  events(
    sessionId: string,
    opts: { speed: number; signal: AbortSignal },
  ): AsyncIterable<SessionEvent>;
  /** Raw `events.jsonl` text, unpaced; for views that drive their own clock (race). */
  eventsText(sessionId: string, signal?: AbortSignal): Promise<string>;
  /**
   * Cached (LRU of 64 runs). `framesPath` is the data-tree-relative path from
   * `RunRecord.frames_file`, used for adhoc runs.
   */
  frames(
    sessionId: string,
    runId: string,
    framesPath?: string,
  ): Promise<DecodedFrames>;
  // live only (undefined in replay):
  health?(): Promise<Health>;
  startSession?(req: SessionRequest): Promise<SessionInfo>;
  cancel?(sessionId: string): Promise<SessionInfo>;
  runScheme?(req: RunRequest): Promise<RunRecord>;
  parseBrief?(siteId: string, text: string): Promise<BriefParseResult>;
}
