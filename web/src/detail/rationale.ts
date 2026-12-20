import type { LlmCall, Scheme } from "../contracts";
import { modelLabel } from "../lib/format";

export { modelLabel };

export function displayRationale(text: Scheme["rationale"]): string | null {
  return !text || text === "Placeholder" ? null : text;
}

/**
 * Origin line under the rationale (WEB §4.2):
 * `strategist · model · round N · from <parent>`. The model comes from the
 * round's call when known (the requested model, as on the tile badge),
 * else from `Scheme.origin.model`.
 */
export function originLine(scheme: Scheme, call?: LlmCall | null): string {
  const origin = scheme.origin;
  const parts: string[] = [];

  if (
    origin.strategist !== undefined &&
    origin.strategist !== null &&
    origin.strategist !== ""
  ) {
    parts.push(origin.strategist);
  } else if (origin.kind === "baseline") {
    parts.push("Do nothing");
  } else {
    parts.push(origin.kind);
  }

  const model = call?.model_requested ?? origin.model ?? null;
  if (model !== null && model !== "") {
    parts.push(modelLabel(model));
  }

  if (origin.round !== undefined && origin.round !== null) {
    parts.push(`round ${origin.round}`);
  }

  const parents = origin.parent_ids ?? [];
  if (parents.length > 0) {
    parts.push(`from ${parents.join(", ")}`);
  }

  return parts.join(" · ");
}
