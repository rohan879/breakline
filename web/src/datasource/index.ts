import { createLiveSource } from "./live";
import { createReplaySource } from "./replay";
import type { DataSource } from "./types";

export { createLiveSource, createReplaySource };
export type { DataSource } from "./types";

export function createDataSource(
  mode: "live" | "replay" = import.meta.env.VITE_MODE === "replay"
    ? "replay"
    : "live",
): DataSource {
  return mode === "replay" ? createReplaySource() : createLiveSource();
}

export const dataSource: DataSource = createDataSource();
