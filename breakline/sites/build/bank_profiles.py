"""Bank profiles step (SITES §4.5)."""

from __future__ import annotations

import numpy as np
from shapely.geometry import LineString
from shapely.ops import substring

from breakline.contracts import Bank, BankProfiles, GridSpec
from breakline.schemes.geometry import offset_landward
from breakline.sites.build.profiles import sample_ground

PROFILE_STEP_M = 25.0


def _point_at(
    line: LineString, bank: Bank, setback: int, chainage: float, step_m: float
) -> tuple[float, float] | None:
    """The compiler's point for an element starting at ``chainage`` (ENGINE §6
    step 3): take ``substring(line, chainage, chainage + step_m)`` first, then
    offset it landward. Chainage is measured along the bank line.

    Returns ``None`` when the short substring has no offset, as the compiler
    rejects such an element with ``bad_setback``."""
    segment = substring(line, chainage, min(chainage + step_m, line.length))
    try:
        offset = offset_landward(segment, bank, setback)
    except ValueError:
        return None
    x, y = offset.coords[0]
    return float(x), float(y)


def build_bank_profiles(
    dem: np.ndarray,
    channel: np.ndarray,
    grid: GridSpec,
    banks: dict[Bank, LineString],
    setbacks_m: list[int],
    *,
    step_m: float = PROFILE_STEP_M,
) -> BankProfiles:
    """Ground level every ``step_m`` along each bank at each setback.

    Setback 0 samples the bank line itself; larger setbacks offset the bank
    substring that starts at each chainage, as the compiler does
    (``offset_landward``). Points in the channel or outside the grid give
    ``None``.
    """
    profiles: dict[str, dict[str, list[float | None]]] = {}
    for bank in ("left", "right"):
        if bank not in banks:
            raise ValueError(f"missing bank line {bank!r}")
        line = banks[bank]  # type: ignore[index]
        length_m = round(line.length, 3)
        chainages = np.arange(0.0, length_m, step_m)
        per_setback: dict[str, list[float | None]] = {}
        for setback in setbacks_m:
            values: list[float | None] = []
            for chainage in chainages:
                point = _point_at(line, bank, setback, float(chainage), step_m)
                if point is None:
                    values.append(None)
                    continue
                x, y = point
                value = sample_ground(dem, channel, grid, x, y)
                values.append(None if value is None else round(value, 3))
            per_setback[str(setback)] = values
        profiles[bank] = per_setback
    return BankProfiles(step_m=step_m, profiles=profiles)
