import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { afterEach, describe, expect, it, vi } from "vitest";

import type { FrameHeader, SessionEvent } from "../contracts";
import { createReplaySource } from "../datasource/replay";
import type { DecodedFrames } from "../lib/blf";
import { COLORMAP, DEFENCE_RGB } from "../lib/colormap";
import { reduceAll } from "../lib/reducer";
import {
  RETRY_DELAYS_MS,
  RunFramesStore,
  buildFrameBitmaps,
  type RgbaImage,
} from "./frames";

const FIXTURE = new URL("../lib/__fixtures__/tiny-fixture/", import.meta.url);

function fixtureText(relative: string): string {
  return readFileSync(fileURLToPath(new URL(relative, FIXTURE)), "utf8");
}

function fixtureBytes(relative: string): Uint8Array<ArrayBuffer> {
  return new Uint8Array(readFileSync(fileURLToPath(new URL(relative, FIXTURE))));
}

/** The recorded tiny-fixture session, reduced as the wall sees it. */
const view = reduceAll(
  fixtureText("events.jsonl")
    .split("\n")
    .filter((line) => line.trim() !== "")
    .map((line) => JSON.parse(line) as SessionEvent),
);

/**
 * Serve the replay data tree (CONTRACTS §6) from the recorded fixture:
 * `./replays/sessions/tiny-fixture/runs/<run_id>.blf.gz` and nothing else.
 */
function serveFixtureTree() {
  const prefix = "./replays/sessions/tiny-fixture/";
  const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
    const url = String(input);
    if (url.startsWith(prefix)) {
      try {
        return new Response(fixtureBytes(url.slice(prefix.length)));
      } catch {
        // fall through to 404
      }
    }
    return new Response("not found", { status: 404, statusText: "Not Found" });
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

interface FakeBitmap {
  id: number;
  closed: boolean;
  close(): void;
}

function fakeFactory() {
  const made: FakeBitmap[] = [];
  const factory = async () => {
    const bitmap: FakeBitmap = {
      id: made.length,
      closed: false,
      close() {
        this.closed = true;
      },
    };
    made.push(bitmap);
    return bitmap as unknown as ImageBitmap;
  };
  return { made, factory };
}

function asFakes(bitmaps: ImageBitmap[]): FakeBitmap[] {
  return bitmaps as unknown as FakeBitmap[];
}

/** Wait for real async work (fetch, gzip decode) without the faked timers. */
async function until(condition: () => boolean): Promise<void> {
  for (let i = 0; i < 1000 && !condition(); i++) {
    await new Promise((resolve) => setImmediate(resolve));
  }
  expect(condition()).toBe(true);
}

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("RunFramesStore with the replay source", () => {
  it("fetches a session run from sessions/<id>/runs/<run_id>.blf.gz, not its session-relative frames_file", async () => {
    const fetchMock = serveFixtureTree();
    const run = view.runs["east-wall"]!;
    // The logged path is relative to the session directory (AI §5 store).
    expect(run.frames_file).toBe("runs/east-wall.blf.gz");

    const { factory } = fakeFactory();
    const store = new RunFramesStore(
      createReplaySource(),
      view.info!.session_id,
      factory,
    );
    store.request([run.run_id]);
    await vi.waitFor(() => expect(store.bitmaps("east-wall")).not.toBeNull());

    expect(fetchMock.mock.calls.map((call) => String(call[0]))).toEqual([
      "./replays/sessions/tiny-fixture/runs/east-wall.blf.gz",
    ]);
    // The recorded run has 12 frames.
    expect(store.bitmaps("east-wall")!.frames).toHaveLength(12);
  });

  it("recovers from one HTTP 503 by itself, with a single request() as the wall makes it", async () => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
    const serve = serveFixtureTree();
    const fetchMock = vi.fn(async (input: RequestInfo | URL) =>
      fetchMock.mock.calls.length === 1
        ? new Response("down", { status: 503, statusText: "Unavailable" })
        : serve(input),
    );
    vi.stubGlobal("fetch", fetchMock);
    const { factory } = fakeFactory();
    const store = new RunFramesStore(createReplaySource(), "tiny-fixture", factory);
    const changes = vi.fn();
    store.subscribe(changes);

    store.request(["east-wall"]); // the only call, as Wall makes it once
    await until(() => store.failed("east-wall"));
    expect(store.bitmaps("east-wall")).toBeNull();
    expect(changes).toHaveBeenCalled(); // the tile re-renders to show it

    await vi.advanceTimersByTimeAsync(RETRY_DELAYS_MS[0]!);
    await until(() => store.bitmaps("east-wall") !== null);
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(String(fetchMock.mock.calls[1]![0])).toBe(
      "./replays/sessions/tiny-fixture/runs/east-wall.blf.gz",
    );
    expect(store.failed("east-wall")).toBe(false);
  });

  it("stops retrying a run that is no longer shown, and retries it when shown again", async () => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
    const fetchMock = vi.fn<(input: RequestInfo | URL) => Promise<Response>>(
      async () => new Response("down", { status: 503, statusText: "Unavailable" }),
    );
    vi.stubGlobal("fetch", fetchMock);
    const { factory } = fakeFactory();
    const store = new RunFramesStore(createReplaySource(), "tiny-fixture", factory);

    store.request(["east-wall"]);
    await until(() => store.failed("east-wall"));
    store.request(["west-wall"]); // scrubbed away
    await until(() => store.failed("west-wall"));
    await vi.advanceTimersByTimeAsync(RETRY_DELAYS_MS[0]!);
    const eastCalls = () =>
      fetchMock.mock.calls.filter((c) => String(c[0]).includes("east-wall"))
        .length;
    expect(eastCalls()).toBe(1);

    serveFixtureTree();
    store.request(["east-wall"]); // scrubbed back
    await until(() => store.bitmaps("east-wall") !== null);

    // A run that keeps failing gives up after the last delay.
    const failing = vi.fn(async () =>
      new Response("gone", { status: 404, statusText: "Not Found" }),
    );
    vi.stubGlobal("fetch", failing);
    store.request(["east-wall", "v-west-wall"]);
    for (const delay of RETRY_DELAYS_MS) {
      await until(() => store.failed("v-west-wall"));
      await vi.advanceTimersByTimeAsync(delay);
    }
    await until(() => store.failed("v-west-wall"));
    await vi.advanceTimersByTimeAsync(60_000);
    expect(failing).toHaveBeenCalledTimes(1 + RETRY_DELAYS_MS.length);
  });

  it("converts each frame once and never hands out closed bitmaps when scrubbing away and back", async () => {
    serveFixtureTree();
    const { made, factory } = fakeFactory();
    const store = new RunFramesStore(createReplaySource(), "tiny-fixture", factory);
    const roundA = ["b-nothing", "east-wall", "east-embankment"];
    const roundB = ["b-nothing", "west-wall"];
    const ready = (ids: string[]) =>
      vi.waitFor(() => {
        for (const id of ids) expect(store.bitmaps(id)).not.toBeNull();
      });

    store.request(roundA);
    await ready(roundA);
    const firstVisit = store.bitmaps("east-wall")!;
    // 12 frames + 1 footprint per run.
    expect(made).toHaveLength(3 * 13);

    store.request(roundB); // scrub away
    await ready(roundB);
    store.request(roundA); // and back
    await ready(roundA);

    expect(made).toHaveLength(4 * 13); // only west-wall was new
    expect(store.bitmaps("east-wall")).toBe(firstVisit);
    for (const id of [...roundA, ...roundB]) {
      const bitmaps = store.bitmaps(id)!;
      expect(bitmaps.closed).toBe(false);
      expect(asFakes(bitmaps.frames).some((b) => b.closed)).toBe(false);
    }
    expect(made.some((b) => b.closed)).toBe(false);
  });

  it("closes evicted runs and stops handing them out, but never evicts the runs just requested", async () => {
    serveFixtureTree();
    const { made, factory } = fakeFactory();
    const store = new RunFramesStore(
      createReplaySource(),
      "tiny-fixture",
      factory,
      2,
    );
    store.request(["b-nothing", "east-wall"]);
    await vi.waitFor(() => expect(store.bitmaps("east-wall")).not.toBeNull());
    const evicted = store.bitmaps("b-nothing")!;

    store.request(["east-wall", "west-wall"]);
    expect(evicted.closed).toBe(true);
    expect(asFakes(evicted.frames).every((b) => b.closed)).toBe(true);
    expect(store.bitmaps("b-nothing")).toBeNull();
    await vi.waitFor(() => expect(store.bitmaps("west-wall")).not.toBeNull());
    expect(store.bitmaps("east-wall")!.closed).toBe(false);

    // More visible runs than the limit: all of them are kept.
    store.request(["b-nothing", "east-wall", "west-wall"]);
    await vi.waitFor(() => expect(store.bitmaps("b-nothing")).not.toBeNull());
    expect(store.bitmaps("east-wall")!.closed).toBe(false);

    store.clear();
    expect(store.bitmaps("east-wall")).toBeNull();
    expect(made.every((b) => b.closed)).toBe(true);
  });
});

function header(times: number[]): FrameHeader {
  return {
    rows: 1,
    cols: 2,
    dx: 8,
    x0: 0,
    y_top: 8,
    n_frames: times.length,
    frame_times_s: times,
    depth_step_m: 0.05,
  };
}

describe("buildFrameBitmaps", () => {
  it("converts every frame and the footprint mask once each into ImageBitmaps", async () => {
    const decoded: DecodedFrames = {
      header: header([1800, 3600]),
      frames: [new Uint8Array([0, 1]), new Uint8Array([60, 255])],
      max: new Uint8Array([60, 255]),
      footprint: new Uint8Array([1, 0]),
    };
    const images: RgbaImage[] = [];
    const fakeBitmap = {} as ImageBitmap;
    const factory = async (image: RgbaImage) => {
      images.push(image);
      return fakeBitmap;
    };

    const bitmaps = await buildFrameBitmaps(decoded, factory);

    expect(bitmaps.frames).toHaveLength(2);
    expect(bitmaps.frames[0]).toBe(fakeBitmap);
    expect(bitmaps.closed).toBe(false);
    expect(images).toHaveLength(3); // two frames + footprint, one conversion each

    // Frame 0: q = 0, q = 1 -> transparent then #9ecae1.
    expect(Array.from(images[0]!.data.slice(0, 4))).toEqual(
      Array.from(COLORMAP.slice(0, 4)),
    );
    expect(Array.from(images[0]!.data.slice(4, 8))).toEqual(
      Array.from(COLORMAP.slice(4, 8)),
    );
    expect(images[0]).toMatchObject({ width: 2, height: 1 });

    // Frame 1: q = 60 (#08306b) and q = 255 (#08306b).
    expect(Array.from(images[1]!.data.slice(0, 4))).toEqual(
      Array.from(COLORMAP.slice(60 * 4, 60 * 4 + 4)),
    );
    expect(Array.from(images[1]!.data.slice(4, 8))).toEqual(
      Array.from(COLORMAP.slice(255 * 4, 256 * 4)),
    );

    // Footprint: cell 0 orange, cell 1 transparent.
    expect(Array.from(images[2]!.data.slice(0, 4))).toEqual([
      ...DEFENCE_RGB,
      255,
    ]);
    expect(Array.from(images[2]!.data.slice(4, 8))).toEqual([0, 0, 0, 0]);
  });
});
