#!/usr/bin/env python3
"""Which buildings newly flood under the Severnside raises, and why."""

from __future__ import annotations

import json
import sys

import numpy as np

from breakline.contracts import Scheme, SchemeOrigin, TemplateElement
from breakline.engine.solver import simulate
from breakline.impacts.metrics import building_state
from breakline.schemes.compiler import compile_scheme
from breakline.session.pipeline import run_baseline
from breakline.sites import sitepack

DEFAULT_COMBO = {"severnside_north": 0.1, "severnside_south": 0.1}


def main() -> None:
    """Print newly flooded buildings, threshold margins, wall cross-section and river rise."""
    combo = json.loads(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_COMBO
    site = sitepack.load("bewdley")
    ev = site.events["nov2000"]
    _, _, base = run_baseline(site, ev, "screen", 0.0)
    scheme = Scheme(
        scheme_id="x",
        label="x",
        origin=SchemeOrigin(kind="baseline"),
        template_elements=[
            TemplateElement(template_id=key, crest_raise_m=value)
            for key, value in combo.items()
        ],
    )
    compiled = compile_scheme(site, scheme)
    print(
        "diag",
        [(d.code, d.severity, d.message[:90]) for d in compiled.diagnostics],
    )
    out = simulate(site, ev, "screen", dem=compiled.dem)
    base_state = building_state(site, base.h_max)
    scheme_state = building_state(site, out.max_depth)
    units = np.array([b["units"] for b in site.buildings])
    floor = np.array([b["floor_m_aod"] for b in site.buildings])
    newly = np.flatnonzero(~base_state.flooded & scheme_state.flooded)
    protected = np.flatnonzero(base_state.flooded & ~scheme_state.flooded)
    print("protected", units[protected].sum(), "newly", units[newly].sum())

    ptr, cells = site.building_cells.bld_ptr, site.building_cells.bld_cells
    outline = site.outlines["nov2000"].astype(bool)
    wse = np.full(len(units), np.nan)
    for i in range(len(units)):
        cc = cells[ptr[i] : ptr[i + 1]]
        h = base.h_max.ravel()[cc]
        if (h >= 0.10).any():
            wse[i] = (site.dem.ravel()[cc] + h)[h >= 0.10].max()
    margin = floor - wse
    near = (~base_state.flooded) & (margin >= 0) & (margin <= 0.05)
    print(
        "dry buildings within 5 cm of flooding:",
        int(near.sum()),
        "bld,",
        int(units[near].sum()),
        "props",
    )
    for i in newly:
        cc = cells[ptr[i] : ptr[i + 1]]
        print(
            f"  bld {i} units={units[i]} cells_in_recorded_outline="
            f"{int(outline.ravel()[cc].sum())}/{len(cc)} "
            f"baseline_margin={margin[i] * 100:.1f} cm "
            f"floor={floor[i]:.2f} wse0={wse[i]:.2f}"
        )

    fp = compiled.footprint
    rows = np.where(fp.any(axis=1))[0]
    cross = [
        fp[r].sum() / (site.channel[r].sum() + fp[r].sum())
        for r in range(rows.min(), rows.max() + 1)
        if fp[r].any()
    ]
    print(
        f"wall rows {rows.min()}-{rows.max()}; wall share of channel+wall width: "
        f"median {np.median(cross):.3f}, max {max(cross):.3f}"
    )
    rise = out.max_depth - base.h_max
    blocks = [
        float(rise[r : r + 16][site.channel[r : r + 16]].mean())
        for r in range(0, 160, 16)
    ]
    print("channel rise by 16-row block (m):", [round(b, 3) for b in blocks])
    print(
        "channel rise upstream to wall (m):",
        round(min(blocks[:-1]), 2),
        "-",
        round(max(blocks[:-1]), 2),
    )


if __name__ == "__main__":
    main()
