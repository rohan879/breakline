import type { DataIndex, SessionEvent, SessionInfo } from "../contracts";
import type { DataSource } from "../datasource";
import { reduceAll } from "../lib/reducer";
import {
  comparisonLine,
  matchingSessions,
  type ComparisonLine,
} from "./chart";

/** At most this many comparison event streams run at once. */
export const COMPARISON_CONCURRENCY = 4;
/** A comparison stream slower than this is aborted and its line dropped. */
export const COMPARISON_TIMEOUT_MS = 5000;

export interface ComparisonLoadOptions {
  signal?: AbortSignal;
  concurrency?: number;
  timeoutMs?: number;
}

async function loadOne(
  source: DataSource,
  session: SessionInfo,
  outerSignal: AbortSignal | undefined,
  timeoutMs: number,
): Promise<ComparisonLine | null> {
  const controller = new AbortController();
  const onOuterAbort = () => controller.abort();
  if (outerSignal?.aborted) {
    return null;
  }
  outerSignal?.addEventListener("abort", onOuterAbort, { once: true });
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const events: SessionEvent[] = [];
    for await (const event of source.events(session.session_id, {
      speed: Infinity,
      signal: controller.signal,
    })) {
      events.push(event);
    }
    return comparisonLine(session, reduceAll(events).best);
  } catch {
    // A failed, stalled or aborted stream drops only its own line.
    return null;
  } finally {
    clearTimeout(timer);
    outerSignal?.removeEventListener("abort", onOuterAbort);
  }
}

/**
 * Best-so-far lines of the other sessions in `index.json` that match
 * `current` (WEB §4.3). Streams run with a concurrency cap and a per-session
 * timeout; one failed or stalled session drops only its own line.
 */
export async function loadComparisonLines(
  source: DataSource,
  index: DataIndex,
  current: SessionInfo,
  options: ComparisonLoadOptions = {},
): Promise<ComparisonLine[]> {
  const sessions = matchingSessions(index, current);
  if (sessions.length === 0) {
    return [];
  }
  const concurrency = Math.max(
    1,
    options.concurrency ?? COMPARISON_CONCURRENCY,
  );
  const timeoutMs = options.timeoutMs ?? COMPARISON_TIMEOUT_MS;
  const results: Array<ComparisonLine | null> = sessions.map(() => null);
  let next = 0;
  const worker = async (): Promise<void> => {
    while (next < sessions.length) {
      const indexInList = next++;
      const session = sessions[indexInList]!;
      results[indexInList] = await loadOne(
        source,
        session,
        options.signal,
        timeoutMs,
      );
    }
  };
  await Promise.all(
    Array.from({ length: Math.min(concurrency, sessions.length) }, worker),
  );
  return results.filter((line): line is ComparisonLine => line !== null);
}
