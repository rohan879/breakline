import type { RunMetrics } from "../contracts";

function trimTrailingZero(value: number): string {
  return value.toFixed(1).replace(/\.0$/, "");
}

/** Compact pounds for tile footers, e.g. £9.6M, £950k, £0. */
export function formatGbpCompact(gbp: number): string {
  const sign = gbp < 0 ? "−" : "";
  const abs = Math.abs(gbp);
  if (abs >= 1_000_000) {
    return `${sign}£${trimTrailingZero(abs / 1_000_000)}M`;
  }
  if (abs >= 1_000) {
    return `${sign}£${trimTrailingZero(abs / 1_000)}k`;
  }
  return `${sign}£${Math.round(abs)}`;
}

export function formatScore(score: number): string {
  return score.toFixed(2);
}

/**
 * Display name of a model ID (WEB §4.2 origin line, §4.3 timing tooltip).
 * Known Fireworks/Anthropic models get their product names; otherwise the
 * Fireworks account prefix is dropped.
 */
export function modelLabel(model: string): string {
  const lower = model.toLowerCase();
  if (lower.includes("deepseek-v4p1-flash")) {
    return lower.includes("ultrafast") || lower.includes("ultra-fast")
      ? "DeepSeek V4.1 Flash Ultra-fast"
      : "DeepSeek V4.1 Flash";
  }
  if (lower.includes("opus") || lower.includes("claude")) {
    return "Claude Opus 5.5";
  }
  return model.replace(/^accounts\/fireworks\/(?:models|routers)\//, "");
}

/** Footer text of a wall tile: `score · +protected · −newly flooded · £cost`. */
export function formatTileFooter(metrics: RunMetrics): string {
  return [
    formatScore(metrics.score),
    `+${metrics.properties_protected}`,
    `−${metrics.properties_newly_flooded}`,
    formatGbpCompact(metrics.cost_gbp),
  ].join(" · ");
}
