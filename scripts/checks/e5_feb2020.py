#!/usr/bin/env python3
"""Defended-event check: Feb 2020 with the pre-2010 EA defences in place (pack crests)."""

from __future__ import annotations

import numpy as np

from breakline.engine.solver import simulate
from breakline.impacts.metrics import building_state
from breakline.schemes.compiler import compile_scheme
from breakline.sites import sitepack
from breakline.validation.csi import sloping_plane_wet
from breakline.validation.hydraulic import ea_scheme

AREAS = ("severnside_north", "severnside_south", "load_street", "beales_corner")


def main() -> None:
    """Print flooded properties by area for no defences, pre-2010 defences and a flat plane."""
    site = sitepack.load("bewdley")
    units = np.array([b["units"] for b in site.buildings])
    area = np.array([b.get("area_id") or "-" for b in site.buildings])
    for evid in ("feb2020", "nov2000"):
        ev = site.events[evid]
        print(
            evid,
            "peak stage_ref",
            max(ev.series.stage_ref_m),
            "peak Q",
            max(ev.series.inflow_m3s),
            "has_outline",
            ev.has_outline,
        )
        compiled = compile_scheme(site, ea_scheme(site, before=2010))
        runs = {
            "no defences": simulate(site, ev, "screen", n_frames=0).max_depth,
            "EA pre-2010 defences": simulate(
                site, ev, "screen", dem=compiled.dem, n_frames=0
            ).max_depth,
            "flat plane (no flow model)": np.where(
                sloping_plane_wet(site, ev), 1.0, 0.0
            ).astype(np.float32),
        }
        for name, depth in runs.items():
            if name.startswith("flat"):
                grid = site.manifest.grid
                dist = np.arange(grid.rows) * grid.dx - (
                    grid.y_top - site.manifest.gauge.xy[1]
                )
                level = max(ev.series.stage_ref_m) - site.manifest.initial_slope * dist
                depth = np.maximum(0.0, level[:, None] - site.dem).astype(np.float32)
            state = building_state(site, depth)
            counts = ", ".join(
                f"{a} {units[state.flooded & (area == a)].sum()}/{units[area == a].sum()}"
                for a in AREAS
            )
            print(
                f"   {name:28s} flooded props: {counts}, "
                f"total {units[state.flooded].sum()}"
            )


if __name__ == "__main__":
    main()
