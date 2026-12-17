"""Bank profiles step (SITES §4.5)."""

from __future__ import annotations

import numpy as np
from shapely.geometry import LineString
from shapely.ops import substring

from breakline.contracts import Bank, BankProfiles, GridSpec
from breakline.schemes.geometry import offset_landward
from breakline.sites.build.profiles import sample_ground

PROFILE_STEP_M = 25.0


def _point_at(line: LineString, chainage: float) -> tuple[float, float]:
    """Point at ``chainage`` along ``line``, clamped to its end."""
    if chainage <= 0.0:
        x, y = line.coords[0]
        return float(x), float(y)
    if chainage >= line.length:
        x, y = line.coords[-1]
        return float(x), float(y)
    part = substring(line, 0.0, float(chainage))
    x, y = part.coords[-1]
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

    Setback 0 samples the bank line itself; larger setbacks use the compiler's
    landward offset (``offset_landward``). Points in the channel or outside the
    grid give ``None``.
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
            offset_line = line if setback == 0 else offset_landward(line, bank, setback)
            values: list[float | None] = []
            for chainage in chainages:
                x, y = _point_at(offset_line, float(chainage))
                value = sample_ground(dem, channel, grid, x, y)
                values.append(None if value is None else round(value, 3))
            per_setback[str(setback)] = values
        profiles[bank] = per_setback
    return BankProfiles(step_m=step_m, profiles=profiles)
