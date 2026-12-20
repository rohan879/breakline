import type { Diagnostic } from "../contracts";
import { worldToBasemapPixel, type GridLike } from "../lib/geo";

export interface DiagnosticPin {
  key: string;
  code: string;
  severity: Diagnostic["severity"];
  message: string;
  /** Position in basemap pixels (render_grid resolution). */
  x: number;
  y: number;
}

function locationOf(
  diagnostic: Diagnostic,
): { x: number; y: number } | null {
  const location = diagnostic.location;
  if (!Array.isArray(location) || location.length < 2) {
    return null;
  }
  const [x, y] = location;
  if (
    typeof x !== "number" ||
    typeof y !== "number" ||
    !Number.isFinite(x) ||
    !Number.isFinite(y)
  ) {
    return null;
  }
  return { x, y };
}

/**
 * Diagnostic pins at `Diagnostic.location` on the large map (WEB §4.2).
 * Diagnostics without a location, or whose point falls outside the map, get
 * no pin.
 */
export function diagnosticPins(
  diagnostics: readonly Diagnostic[] | undefined,
  renderGrid: GridLike,
): DiagnosticPin[] {
  const pins: DiagnosticPin[] = [];
  const entries = diagnostics ?? [];
  for (let i = 0; i < entries.length; i++) {
    const diagnostic = entries[i]!;
    const world = locationOf(diagnostic);
    if (world === null) {
      continue;
    }
    const pixel = worldToBasemapPixel(renderGrid, world.x, world.y);
    if (
      pixel.x < 0 ||
      pixel.y < 0 ||
      pixel.x > renderGrid.cols ||
      pixel.y > renderGrid.rows
    ) {
      continue;
    }
    pins.push({
      key: `${diagnostic.code}-${i}`,
      code: diagnostic.code,
      severity: diagnostic.severity,
      message: diagnostic.message,
      x: pixel.x,
      y: pixel.y,
    });
  }
  return pins;
}
