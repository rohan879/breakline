import { describe, expect, it } from "vitest";

import { parseOutlineRings } from "./outline";

describe("recorded outline GeoJSON (WEB §4.2)", () => {
  it("reads every ring of Polygon and MultiPolygon features in world coordinates", () => {
    const rings = parseOutlineRings({
      type: "FeatureCollection",
      features: [
        {
          type: "Feature",
          properties: { name: "Oct 1998" },
          geometry: {
            type: "Polygon",
            coordinates: [
              [
                [378000, 275500],
                [378100, 275500],
                [378100, 275400],
                [378000, 275500],
              ],
              [
                [378020, 275480],
                [378040, 275480],
                [378040, 275460],
                [378020, 275480],
              ],
            ],
          },
        },
        {
          type: "Feature",
          properties: {},
          geometry: {
            type: "MultiPolygon",
            coordinates: [
              [
                [
                  [379000, 275000],
                  [379100, 275000],
                  [379100, 274900],
                  [379000, 275000],
                ],
              ],
            ],
          },
        },
      ],
    });
    expect(rings).toEqual([
      [
        [378000, 275500],
        [378100, 275500],
        [378100, 275400],
        [378000, 275500],
      ],
      [
        [378020, 275480],
        [378040, 275480],
        [378040, 275460],
        [378020, 275480],
      ],
      [
        [379000, 275000],
        [379100, 275000],
        [379100, 274900],
        [379000, 275000],
      ],
    ]);
  });

  it("ignores malformed features and non-numeric coordinates", () => {
    expect(parseOutlineRings(null)).toEqual([]);
    expect(
      parseOutlineRings({
        type: "FeatureCollection",
        features: [
          { type: "Feature", geometry: null },
          {
            type: "Feature",
            geometry: {
              type: "MultiPolygon",
              coordinates: [
                [
                  [
                    [1, 2],
                    ["x", 3],
                    [4, 5],
                  ],
                ],
              ],
            },
          },
        ],
      }),
    ).toEqual([]);
  });
});
