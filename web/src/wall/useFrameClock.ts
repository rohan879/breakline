import { useEffect, useState } from "react";

/** Wall tile animation rate (WEB §4.1). */
export const FRAME_FPS = 6;

export type FrameListener = (elapsedMs: number) => void;

export interface SharedClock {
  subscribe(listener: FrameListener): () => void;
}

function defaultRaf(callback: FrameRequestCallback): number {
  return requestAnimationFrame(callback);
}

function defaultCancelRaf(id: number): void {
  cancelAnimationFrame(id);
}

/**
 * One requestAnimationFrame loop shared by every wall tile. The loop runs
 * while at least one listener is subscribed and restarts its epoch when the
 * last listener leaves.
 */
export function createSharedClock(
  raf: (callback: FrameRequestCallback) => number = defaultRaf,
  cancelRaf: (id: number) => void = defaultCancelRaf,
): SharedClock {
  const listeners = new Set<FrameListener>();
  let nextId: number | null = null;
  let epoch: number | null = null;

  const loop = (timeMs: number) => {
    nextId = null;
    if (epoch === null) {
      epoch = timeMs;
    }
    const elapsed = timeMs - epoch;
    for (const listener of [...listeners]) {
      if (listeners.has(listener)) {
        listener(elapsed);
      }
    }
    if (listeners.size > 0 && nextId === null) {
      nextId = raf(loop);
    }
  };

  return {
    subscribe(listener) {
      listeners.add(listener);
      if (nextId === null) {
        nextId = raf(loop);
      }
      return () => {
        listeners.delete(listener);
        if (listeners.size === 0) {
          if (nextId !== null) {
            cancelRaf(nextId);
            nextId = null;
          }
          epoch = null;
        }
      };
    },
  };
}

export const sharedFrameClock = createSharedClock();

/** Frame index for an elapsed time, looping at `fps` frames per second. */
export function frameIndexAt(
  elapsedMs: number,
  frameCount: number,
  fps: number = FRAME_FPS,
): number {
  if (frameCount <= 0) {
    return 0;
  }
  return Math.floor((elapsedMs * fps) / 1000) % frameCount;
}

/**
 * Current frame index for a tile, driven by the wall's shared rAF clock.
 * Re-renders only when the displayed frame changes.
 */
export function useFrameClock(
  frameCount: number,
  fps: number = FRAME_FPS,
): number {
  const [state, setState] = useState<{
    frameCount: number;
    fps: number;
    index: number;
  }>({ frameCount, fps, index: 0 });

  useEffect(() => {
    if (frameCount <= 1) {
      return;
    }
    return sharedFrameClock.subscribe((elapsedMs) => {
      const next = frameIndexAt(elapsedMs, frameCount, fps);
      setState((previous) =>
        previous.frameCount === frameCount &&
        previous.fps === fps &&
        previous.index === next
          ? previous
          : { frameCount, fps, index: next },
      );
    });
  }, [frameCount, fps]);

  if (
    frameCount <= 1 ||
    state.frameCount !== frameCount ||
    state.fps !== fps
  ) {
    return 0;
  }
  return state.index;
}
