import type { DataSource } from "../datasource";
import type { DecodedFrames } from "../lib/blf";
import { DEFENCE_RGB, applyColormap, maskToRgba } from "../lib/colormap";

export interface RgbaImage {
  data: Uint8ClampedArray;
  width: number;
  height: number;
}

export interface FrameBitmaps {
  frames: ImageBitmap[];
  footprint: ImageBitmap;
  /** Set by `disposeFrameBitmaps`; a closed bitmap must never be drawn. */
  closed: boolean;
}

export type BitmapFactory = (image: RgbaImage) => Promise<ImageBitmap>;

async function defaultBitmapFactory(image: RgbaImage): Promise<ImageBitmap> {
  return createImageBitmap(
    new ImageData(new Uint8ClampedArray(image.data), image.width, image.height),
  );
}

/**
 * Convert every depth frame and the footprint mask to an ImageBitmap once,
 * after the BLF file has been decoded.
 */
export async function buildFrameBitmaps(
  decoded: DecodedFrames,
  factory: BitmapFactory = defaultBitmapFactory,
): Promise<FrameBitmaps> {
  const { rows, cols } = decoded.header;
  const frames: ImageBitmap[] = [];
  for (const frame of decoded.frames) {
    frames.push(
      await factory({
        data: applyColormap(frame),
        width: cols,
        height: rows,
      }),
    );
  }
  const footprint = await factory({
    data: maskToRgba(decoded.footprint, DEFENCE_RGB),
    width: cols,
    height: rows,
  });
  return { frames, footprint, closed: false };
}

export function disposeFrameBitmaps(bitmaps: FrameBitmaps): void {
  bitmaps.closed = true;
  for (const bitmap of bitmaps.frames) {
    bitmap.close();
  }
  bitmaps.footprint.close();
}

function release(entry: Entry): void {
  if (entry.status === "ready") {
    disposeFrameBitmaps(entry.bitmaps);
  } else if (entry.status === "failed" && entry.timer) {
    clearTimeout(entry.timer);
  }
}

/** Runs whose bitmaps are kept; matches the frames cache (WEB §2). */
export const RUN_BITMAP_LIMIT = 64;

/** Delays before retrying a failed load, while the run is still visible. */
export const RETRY_DELAYS_MS = [1000, 2000, 4000, 8000, 16000];

type Entry =
  | { status: "loading" }
  | { status: "ready"; bitmaps: FrameBitmaps }
  | { status: "failed"; timer?: ReturnType<typeof setTimeout> };

/**
 * Per-session store of each run's frame bitmaps, shared by all wall tiles so
 * a run's frames are converted once however often its round is revisited.
 *
 * Session runs are fetched by (session, run) id: their `frames_file` is
 * session-relative, while `DataSource.frames`' `framesPath` is the
 * data-tree-relative path used only for adhoc runs (WEB §2).
 */
export class RunFramesStore {
  private readonly entries = new Map<string, Entry>(); // least recent first
  private readonly listeners = new Set<() => void>();
  private wanted = new Set<string>();
  private version = 0;

  constructor(
    private readonly source: DataSource,
    private readonly sessionId: string,
    private readonly factory: BitmapFactory = defaultBitmapFactory,
    private readonly limit: number = RUN_BITMAP_LIMIT,
  ) {}

  subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  };

  getVersion = (): number => this.version;

  /**
   * The runs currently shown: mark them most recently used and load the
   * missing ones. A failed load retries by itself after `RETRY_DELAYS_MS`
   * while the run is still shown; once those are used up, the next request
   * that includes the run starts again. Least recently used runs beyond the
   * limit are closed; the runs just requested never are.
   */
  request(runIds: readonly string[]): void {
    this.wanted = new Set(runIds);
    for (const runId of runIds) {
      const entry = this.entries.get(runId);
      if (entry === undefined || (entry.status === "failed" && !entry.timer)) {
        this.load(runId, 0);
        continue;
      }
      this.entries.delete(runId);
      this.entries.set(runId, entry);
    }
    const keep = Math.max(this.limit, runIds.length);
    for (const [runId, entry] of this.entries) {
      if (this.entries.size <= keep) {
        break;
      }
      this.entries.delete(runId);
      release(entry);
    }
  }

  private load(runId: string, attempt: number): void {
    const loading: Entry = { status: "loading" };
    this.entries.delete(runId);
    this.entries.set(runId, loading);
    this.source
      .frames(this.sessionId, runId)
      .then((decoded) => buildFrameBitmaps(decoded, this.factory))
      .then(
        (bitmaps) => {
          if (this.entries.get(runId) !== loading) {
            disposeFrameBitmaps(bitmaps); // evicted or cleared meanwhile
            return;
          }
          this.entries.set(runId, { status: "ready", bitmaps });
          this.changed();
        },
        () => {
          if (this.entries.get(runId) !== loading) {
            return;
          }
          const failed: Entry = { status: "failed" };
          const delay = RETRY_DELAYS_MS[attempt];
          if (delay !== undefined && this.wanted.has(runId)) {
            failed.timer = setTimeout(() => {
              if (this.entries.get(runId) !== failed) {
                return;
              }
              if (this.wanted.has(runId)) {
                this.load(runId, attempt + 1);
              } else {
                delete failed.timer; // the next request retries it
              }
            }, delay);
          }
          this.entries.set(runId, failed);
          this.changed();
        },
      );
  }

  /** True when the run's last load failed (a retry may be scheduled). */
  failed(runId: string): boolean {
    return this.entries.get(runId)?.status === "failed";
  }

  /** The run's bitmaps when loaded; never closed ones. */
  bitmaps(runId: string): FrameBitmaps | null {
    const entry = this.entries.get(runId);
    return entry?.status === "ready" && !entry.bitmaps.closed
      ? entry.bitmaps
      : null;
  }

  /** Close every bitmap. The store stays usable; later requests reload. */
  clear(): void {
    for (const entry of this.entries.values()) {
      release(entry);
    }
    this.entries.clear();
    this.wanted.clear();
    this.changed();
  }

  private changed(): void {
    this.version++;
    for (const listener of this.listeners) {
      listener();
    }
  }
}
