import { describe, expect, it } from "vitest";

import type { Diagnostic } from "../contracts";
import { diagnosticPins } from "./pins";

const renderGrid = { rows: 300, cols: 200, dx: 1, x0: 1000, y_top: 2000 };

function diagnostic(overrides: Partial<Diagnostic>): Diagnostic {
  return {
    code: "crosses_building",
    severity: "critical",
    source: "compiler",
    message: "Crosses a building",
    ...overrides,
  };
}

describe("diagnostic pins (WEB §4.2)", () => {
  it("places a pin at each diagnostic location in basemap pixels", () => {
    const pins = diagnosticPins(
      [
        diagnostic({
          code: "crosses_building",
          location: [1100, 1950],
          message: "Crosses a building at 378608, 275398",
        }),
        diagnostic({
          code: "outside_domain",
          severity: "warning",
          source: "impacts",
          location: [1200, 1900],
          message: "Line leaves the grid",
        }),
      ],
      renderGrid,
    );
    expect(pins).toEqual([
      {
        key: "crosses_building-0",
        code: "crosses_building",
        severity: "critical",
        message: "Crosses a building at 378608, 275398",
        x: 100,
        y: 50,
      },
      {
        key: "outside_domain-1",
        code: "outside_domain",
        severity: "warning",
        message: "Line leaves the grid",
        x: 200,
        y: 100,
      },
    ]);
  });

  it("skips diagnostics without a location and pins outside the map", () => {
    const pins = diagnosticPins(
      [
        diagnostic({ location: null, message: "no location" }),
        diagnostic({ location: [999, 1950], message: "west of grid" }),
        diagnostic({ location: [1100, 2001], message: "north of grid" }),
        diagnostic({ location: [1300, 1950], message: "east of grid" }),
        diagnostic({ location: [1100, 1800], message: "inside" }),
      ],
      renderGrid,
    );
    expect(pins.map((pin) => pin.message)).toEqual(["inside"]);
  });

  it("returns no pins for an absent diagnostics list", () => {
    expect(diagnosticPins(undefined, renderGrid)).toEqual([]);
  });
});
