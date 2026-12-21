#!/usr/bin/env python3
"""EA defences and template raises under calibrated parameter sets."""

from __future__ import annotations

import numpy as np

from breakline.contracts import Scheme, SchemeOrigin, TemplateElement
from breakline.engine.solver import ParamOverrides, simulate
from breakline.impacts.metrics import building_state
from breakline.schemes.compiler import compile_scheme
from breakline.sites import sitepack
from breakline.validation.hydraulic import ea_scheme

PARAMETER_SETS = (
    ("as shipped n=0.035 bed+0", None),
    ("n=0.030 bed+1.0", ParamOverrides(0.030, 1.0)),
    ("n=0.025 bed+1.5", ParamOverrides(0.025, 1.5)),
    ("n=0.020 bed+3.0", ParamOverrides(0.020, 3.0)),
)


def templates(raises: dict[str, float]) -> Scheme:
    """Scheme of template raises on the existing EA defence lines."""
    return Scheme(
        scheme_id="t",
        label="t",
        origin=SchemeOrigin(kind="baseline"),
        template_elements=[
            TemplateElement(template_id=key, crest_raise_m=value)
            for key, value in raises.items()
        ],
    )


def main() -> None:
    """Run the pre-2010 EA defences and template raises under each parameter set."""
    site = sitepack.load("bewdley")
    ev = site.events["nov2000"]
    units = np.array([b["units"] for b in site.buildings])
    area = np.array([b.get("area_id") or "-" for b in site.buildings])
    sev = np.isin(area, ["severnside_north", "severnside_south"])
    schemes = {
        "EA<2010 registered 22.30": ea_scheme(
            site, before=2010, crest_overrides={"164677": 22.30}
        ),
        "EA<2010 pack crest 23.30": ea_scheme(site, before=2010),
        "EA all 17 assets": ea_scheme(site),
        "tmpl sevN+sevS +0.0": templates(
            {"severnside_north": 0.0, "severnside_south": 0.0}
        ),
        "tmpl sevN+sevS +0.1": templates(
            {"severnside_north": 0.1, "severnside_south": 0.1}
        ),
        "tmpl all four +0.0": templates(
            {
                key: 0.0
                for key in (
                    "severnside_north",
                    "severnside_south",
                    "beales_corner_north",
                    "beales_corner_south",
                )
            }
        ),
    }
    for label, overrides in PARAMETER_SETS:
        base = simulate(site, ev, "screen", n_frames=0, overrides=overrides)
        base_state = building_state(site, base.max_depth)
        print(
            f"== {label}: do-nothing flooded {units[base_state.flooded].sum()} props "
            f"({base_state.flooded.sum()} bld), Severnside flooded "
            f"{units[base_state.flooded & sev].sum()} of {units[sev].sum()}"
        )
        for name, scheme in schemes.items():
            compiled = compile_scheme(site, scheme)
            if not compiled.feasible:
                critical = [
                    d.code for d in compiled.diagnostics if d.severity == "critical"
                ]
                print("  ", name, "REJECTED", critical)
                continue
            out = simulate(
                site, ev, "screen", dem=compiled.dem, n_frames=0, overrides=overrides
            )
            state = building_state(site, out.max_depth)
            protected = base_state.flooded & ~state.flooded
            newly = ~base_state.flooded & state.flooded
            top = (
                float(out.max_depth[compiled.footprint].max())
                if compiled.footprint.any()
                else 0.0
            )
            print(
                f"   {name:26s} protected {units[protected].sum():3d} "
                f"(Severnside {units[protected & sev].sum():2d}) "
                f"newly {units[newly].sum():3d} in {newly.sum()} bld "
                f"{sorted(zip(np.flatnonzero(newly).tolist(), units[newly].tolist()))[:6]} "
                f"max depth over wall cells {top:.2f} m"
            )


if __name__ == "__main__":
    main()
