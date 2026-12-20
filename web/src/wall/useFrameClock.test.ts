import { describe, expect, it } from "vitest";

import {
  FRAME_FPS,
  createSharedClock,
  frameIndexAt,
} from "./useFrameClock";

function fakeRaf() {
  let nextId = 1;
  const callbacks = new Map<number, FrameRequestCallback>();
  return {
    raf: (cb: FrameRequestCallback) => {
      const id = nextId++;
      callbacks.set(id, cb);
      return id;
    },
    cancel: (id: number) => {
      callbacks.delete(id);
    },
    flush(timeMs: number) {
      const entries = [...callbacks.values()];
      callbacks.clear();
      for (const cb of entries) {
        cb(timeMs);
      }
    },
    pending: () => callbacks.size,
  };
}

describe("shared frame clock", () => {
  it("runs one rAF loop shared by all subscribers", () => {
    const fake = fakeRaf();
    const clock = createSharedClock(fake.raf, fake.cancel);
    const seenA: number[] = [];
    const seenB: number[] = [];

    const offA = clock.subscribe((elapsed) => seenA.push(elapsed));
    expect(fake.pending()).toBe(1);
    const offB = clock.subscribe((elapsed) => seenB.push(elapsed));
    expect(fake.pending()).toBe(1);

    fake.flush(1000);
    fake.flush(1250);
    expect(seenA).toEqual([0, 250]);
    expect(seenB).toEqual([0, 250]);
    expect(fake.pending()).toBe(1);

    offA();
    expect(fake.pending()).toBe(1);
    fake.flush(1500);
    expect(seenA).toEqual([0, 250]);
    expect(seenB).toEqual([0, 250, 500]);

    offB();
    expect(fake.pending()).toBe(0);
  });

  it("starts a fresh epoch when the last subscriber leaves and someone returns", () => {
    const fake = fakeRaf();
    const clock = createSharedClock(fake.raf, fake.cancel);
    const off = clock.subscribe(() => {});
    fake.flush(1000);
    off();
    const seen: number[] = [];
    const offAgain = clock.subscribe((elapsed) => seen.push(elapsed));
    fake.flush(5000);
    expect(seen).toEqual([0]);
    offAgain();
  });
});

describe("frameIndexAt", () => {
  it("loops the run's frames at 6 fps (WEB §4.1)", () => {
    expect(FRAME_FPS).toBe(6);
    expect(frameIndexAt(0, 4)).toBe(0);
    expect(frameIndexAt(166, 4)).toBe(0);
    expect(frameIndexAt(167, 4)).toBe(1);
    expect(frameIndexAt(333, 4)).toBe(1);
    expect(frameIndexAt(334, 4)).toBe(2);
    expect(frameIndexAt(500, 4)).toBe(3);
    expect(frameIndexAt(667, 4)).toBe(0);
    expect(frameIndexAt(1000, 4)).toBe(2);
  });

  it("returns 0 when there are no frames", () => {
    expect(frameIndexAt(500, 0)).toBe(0);
    expect(frameIndexAt(500, 1)).toBe(0);
  });
});
