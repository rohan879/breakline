"""Outline and sloping-plane metrics from ENGINE §7."""

from __future__ import annotations

import numpy as np

from breakline.contracts import Event
from breakline.sites.sitepack import SitePack

WET_DEPTH_M = 0.10


def _ratio(numerator: int, denominator: int) -> float | None:
    return float(numerator / denominator) if denominator else None


def outline_metrics(
    max_depth: np.ndarray, outline: np.ndarray, channel: np.ndarray
) -> dict[str, float | None]:
    """Compare simulated and observed wet cells on land only."""
    if max_depth.shape != outline.shape or max_depth.shape != channel.shape:
        raise ValueError("depth, outline and channel arrays must have the same shape")
    land = ~channel
    simulated = (max_depth >= WET_DEPTH_M) & land
    observed = outline.astype(bool) & land
    intersection = int(np.count_nonzero(simulated & observed))
    simulated_count = int(np.count_nonzero(simulated))
    observed_count = int(np.count_nonzero(observed))
    union_count = int(np.count_nonzero(simulated | observed))
    return {
        "csi": _ratio(intersection, union_count),
        "hit_rate": _ratio(intersection, observed_count),
        "false_alarm_ratio": _ratio(simulated_count - intersection, simulated_count),
        "bias": _ratio(simulated_count, observed_count),
    }


def sloping_plane_wet(site: SitePack, event: Event) -> np.ndarray:
    """Wet mask for the gauge-fitted plane baseline, using spike row distances."""
    grid = site.manifest.grid
    gauge_distance_from_top_m = grid.y_top - site.manifest.gauge.xy[1]
    chan_dist_extended_m = np.arange(grid.rows) * grid.dx - gauge_distance_from_top_m
    peak_stage_m = max(event.series.stage_ref_m)
    water_level = (
        peak_stage_m - site.manifest.initial_slope * chan_dist_extended_m[:, np.newaxis]
    )
    return water_level - site.dem > WET_DEPTH_M
