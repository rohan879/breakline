"""EA defence-line template catalogue from the site pack (CONTRACTS §2, §4)."""

from __future__ import annotations

from dataclasses import dataclass

from shapely.geometry import LineString, MultiLineString
from shapely.ops import linemerge

from breakline.contracts import ElementKind
from breakline.sites.sitepack import SitePack

CREST_RAISES_M = (0.0, 0.1, 0.2, 0.3, 0.4, 0.5)


@dataclass(frozen=True)
class TemplateLine:
    """One connected EA defence line, grouped by the pack's ``line_id``."""

    template_id: str
    assets: tuple[dict, ...]  # site-pack features, ascending asset ID as text
    line: LineString  # constituents merged into one line
    kind: ElementKind  # longest constituent's kind; ties by ascending asset ID
    length_m: float  # sum of the constituents' full lengths


def _parts(geometry) -> list[LineString]:
    if isinstance(geometry, LineString):
        return [geometry]
    if isinstance(geometry, MultiLineString):
        return list(geometry.geoms)
    raise ValueError(f"EA asset geometry must be a line, got {geometry.geom_type}")


def template_catalogue(site: SitePack) -> dict[str, TemplateLine]:
    """Group the pack's EA features by ``line_id``; features without one are not templates.

    Raises ValueError for a blank or padded ``line_id`` or a group that does not
    merge into one connected LineString: the pack is invalid.
    """
    groups: dict[str, list[dict]] = {}
    for asset in site.defences_ea:
        line_id = asset.get("line_id")
        if line_id is None:
            continue
        if not isinstance(line_id, str) or not line_id or line_id != line_id.strip():
            raise ValueError(
                f"invalid line_id {line_id!r} on asset {asset['asset_id']}"
            )
        groups.setdefault(line_id, []).append(asset)

    catalogue: dict[str, TemplateLine] = {}
    for template_id in sorted(groups):
        assets = tuple(sorted(groups[template_id], key=lambda a: str(a["asset_id"])))
        parts = [part for asset in assets for part in _parts(asset["geometry"])]
        merged = linemerge(MultiLineString(parts)) if len(parts) > 1 else parts[0]
        if not isinstance(merged, LineString):
            raise ValueError(
                f"line_id {template_id!r} does not merge into one connected line"
            )
        lengths = [float(asset["geometry"].length) for asset in assets]
        longest = max(range(len(assets)), key=lambda i: (lengths[i], -i))
        catalogue[template_id] = TemplateLine(
            template_id=template_id,
            assets=assets,
            line=merged,
            kind=assets[longest]["kind"],
            length_m=sum(lengths),
        )
    return catalogue
