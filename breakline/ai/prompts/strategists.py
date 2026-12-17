"""The four strategist instructions (AI §3)."""

from __future__ import annotations

from dataclasses import dataclass

from breakline.sites.sitepack import SitePack


@dataclass(frozen=True)
class Strategist:
    index: int
    name: str
    template: str

    def instruction(self, site: SitePack) -> str:
        small, large = _setback_ranges(site)
        return self.template.replace("{small_setbacks}", small).replace(
            "{large_setbacks}", large
        )


STRATEGISTS: tuple[Strategist, ...] = (
    Strategist(
        index=0,
        name="direct",
        template=(
            "Protect the priority areas with continuous defences on or near the bank "
            "(setback {small_setbacks} m). Use the lowest crest that clears the peak "
            "level with 0.3–0.5 m freeboard."
        ),
    ),
    Strategist(
        index=1,
        name="setback",
        template=(
            "Keep room for the river: set defences back {large_setbacks} m, use "
            "embankments where ground allows, and avoid raising levels downstream."
        ),
    ),
    Strategist(
        index=2,
        name="targeted",
        template=(
            "Minimise cost: short walls or demountables only in front of the densest "
            "flooded building clusters; tie each end into high ground."
        ),
    ),
    Strategist(
        index=3,
        name="explorer",
        template=(
            "Explore: propose schemes that differ clearly from the current best (other "
            "bank, other setbacks, combinations). Test one hypothesis per scheme and say "
            "which in the rationale."
        ),
    ),
)


def _format_range(values: list[int]) -> str:
    if not values:
        return "none"
    if len(values) == 1:
        return str(values[0])
    return f"{values[0]}–{values[-1]}"


def _setback_ranges(site: SitePack) -> tuple[str, str]:
    setbacks = sorted(site.manifest.setbacks_m)
    return _format_range(setbacks[:2]), _format_range(setbacks[2:])


def get_strategist(index: int) -> Strategist:
    for strategist in STRATEGISTS:
        if strategist.index == index:
            return strategist
    raise ValueError(f"unknown strategist {index!r}")
