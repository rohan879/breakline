import { decodeBlf, type DecodedFrames } from "../lib/blf";

const FRAME_CACHE_LIMIT = 64;

export function abortError(): Error {
  return new DOMException("The operation was aborted.", "AbortError");
}

export async function fetchJson<T>(
  url: string,
  signal?: AbortSignal,
): Promise<T> {
  const response = await fetch(url, signal ? { signal } : undefined);
  if (!response.ok) {
    throw new Error(
      `GET ${url} failed: ${response.status} ${response.statusText}`,
    );
  }
  return (await response.json()) as T;
}

export async function fetchText(
  url: string,
  signal?: AbortSignal,
): Promise<string> {
  const response = await fetch(url, signal ? { signal } : undefined);
  if (!response.ok) {
    throw new Error(
      `GET ${url} failed: ${response.status} ${response.statusText}`,
    );
  }
  return response.text();
}

export class ApiError extends Error {
  readonly status: number;
  readonly detail: string;

  constructor(status: number, detail: string, url: string) {
    super(`POST ${url} failed: ${detail}`);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
  }
}

/** FastAPI body-validation 422s carry `detail` as a list of `{msg, ...}` items. */
function validationMessages(detail: unknown[]): string[] {
  const messages: string[] = [];
  for (const item of detail) {
    if (typeof item === "string") {
      messages.push(item);
    } else if (
      item !== null &&
      typeof item === "object" &&
      "msg" in item &&
      typeof (item as { msg: unknown }).msg === "string"
    ) {
      messages.push((item as { msg: string }).msg);
    }
  }
  return messages;
}

export async function postJson<T>(url: string, body?: unknown): Promise<T> {
  const init: RequestInit = { method: "POST" };
  if (body !== undefined) {
    init.headers = { "Content-Type": "application/json" };
    init.body = JSON.stringify(body);
  }
  const response = await fetch(url, init);
  if (!response.ok) {
    let detail = `${response.status} ${response.statusText}`;
    try {
      const parsed = (await response.json()) as { detail?: unknown };
      if (typeof parsed.detail === "string") {
        detail = parsed.detail;
      } else if (Array.isArray(parsed.detail)) {
        const messages = validationMessages(parsed.detail);
        if (messages.length > 0) {
          detail = messages.join("; ");
        }
      }
    } catch {
      // Non-JSON error body: keep the status line.
    }
    throw new ApiError(response.status, detail, url);
  }
  return (await response.json()) as T;
}

export function createFramesLoader(
  baseUrl: string,
): (
  sessionId: string,
  runId: string,
  framesPath?: string,
) => Promise<DecodedFrames> {
  const cache = new Map<string, Promise<DecodedFrames>>();

  const peek = (key: string): Promise<DecodedFrames> | undefined =>
    cache.get(key);

  return (sessionId, runId, framesPath) => {
    const key = `${sessionId}/${runId}`;
    const cached = cache.get(key);
    if (cached !== undefined) {
      // Refresh LRU position.
      cache.delete(key);
      cache.set(key, cached);
      return cached;
    }
    const relativePath =
      framesPath ?? `sessions/${sessionId}/runs/${runId}.blf.gz`;
    const url = `${baseUrl}/${relativePath}`;
    const promise = (async () => {
      const response = await fetch(url);
      if (!response.ok) {
        throw new Error(
          `GET ${url} failed: ${response.status} ${response.statusText}`,
        );
      }
      return decodeBlf(await response.arrayBuffer());
    })();
    cache.set(key, promise);
    promise.catch(() => {
      if (peek(key) === promise) {
        cache.delete(key);
      }
    });
    if (cache.size > FRAME_CACHE_LIMIT) {
      const oldest = cache.keys().next().value;
      if (oldest !== undefined) {
        cache.delete(oldest);
      }
    }
    return promise;
  };
}
