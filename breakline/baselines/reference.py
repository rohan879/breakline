"""Reference baselines: nothing and EA as built (IMPACTS §6)."""

from __future__ import annotations

from pathlib import Path

from breakline.baselines.common import BaselineSession, baseline_arm
from breakline.contracts import Brief, Event, PolylineElement, Scheme, SchemeOrigin
from breakline.sites.sitepack import SitePack

NOTHING_ID = "b-nothing"
EA_ID = "b-ea"


def nothing_scheme() -> Scheme:
    """The empty scheme; its run is the session baseline."""
    return Scheme(
        scheme_id=NOTHING_ID,
        label="Do nothing",
        origin=SchemeOrigin(kind="baseline"),
    )


def _built_year(asset: dict) -> int | None:
    built = asset.get("built")
    if built is None:
        return None
    return int(built)


def ea_scheme(site: SitePack, before: int | None = None) -> Scheme:
    """One scheme of EA assets as polylines; ``before`` keeps assets built earlier."""
    assets = site.defences_ea
    if before is not None:
        assets = [
            asset
            for asset in assets
            if (year := _built_year(asset)) is not None and year < before
        ]
    elements: list[PolylineElement] = []
    for asset in assets:
        geometry = asset["geometry"]
        parts = (
            list(geometry.geoms)
            if geometry.geom_type == "MultiLineString"
            else [geometry]
        )
        for part in parts:
            elements.append(
                PolylineElement(
                    kind=asset["kind"],
                    coords=[(float(x), float(y)) for x, y in part.coords],
                    crest_m_aod=float(asset["crest_m_aod"]),
                    source="ea_asset",
                    ref=str(asset["asset_id"]),
                )
            )
    label = "EA defences" if before is None else f"EA defences built before {before}"
    return Scheme(
        scheme_id=EA_ID,
        label=label,
        polyline_elements=elements,
        origin=SchemeOrigin(kind="baseline", strategist="ea"),
    )


def run_nothing(site: SitePack, brief: Brief, event: Event, root: Path) -> Path:
    """Write the do-nothing baseline session; returns its directory."""
    arm = baseline_arm(
        "nothing", rounds=0, schemes_per_call=0, verify_top=0, strategists=0
    )
    session = BaselineSession(root, brief, arm, "Do nothing baseline", site, event)
    session.start()
    shortlist = session.verify([], 0)
    session.finish(shortlist)
    return session.path


def run_ea(
    site: SitePack, brief: Brief, event: Event, root: Path, *, before: int | None = None
) -> Path:
    """Write the EA as-built baseline session; returns its directory."""
    scheme = ea_scheme(site, before)
    arm = baseline_arm("ea", rounds=1, schemes_per_call=1, verify_top=1)
    title = "EA defences baseline" if before is None else f"EA defences before {before}"
    session = BaselineSession(root, brief, arm, title, site, event)
    session.start()
    session.begin_round(1)
    session.propose(1, [scheme])
    records = session.run_schemes(1, [scheme], [EA_ID])
    session.end_round(1, records)
    shortlist = session.verify(records, arm.verify_top)
    session.finish(shortlist)
    return session.path
