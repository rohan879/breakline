"""Spec-value tests for historical outline validation."""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pytest

from breakline.sites.sitepack import load
from breakline.validation.csi import outline_metrics, sloping_plane_wet


def test_outline_metrics_match_spec_definitions() -> None:
    depth = np.array(
        [
            [0.2, 0.2, 0.0],
            [0.2, 0.0, 0.0],
            [0.2, 0.2, 0.2],
        ]
    )
    outline = np.array(
        [
            [True, True, False],
            [True, False, False],
            [False, False, True],
        ]
    )
    channel = np.zeros((3, 3), dtype=bool)
    channel[2, 2] = True

    result = outline_metrics(depth, outline, channel)

    # Land S has five cells, land O has three, and their intersection has three.
    assert result["csi"] == pytest.approx(3 / 5)
    assert result["hit_rate"] == pytest.approx(1.0)
    assert result["false_alarm_ratio"] == pytest.approx(2 / 5)
    assert result["bias"] == pytest.approx(5 / 3)


def test_sloping_plane_uses_peak_stage_and_row_distance_from_gauge() -> None:
    site = SimpleNamespace(
        dem=np.zeros((5, 1), dtype=np.float32),
        manifest=SimpleNamespace(
            initial_slope=0.01,
            grid=SimpleNamespace(rows=5, cols=1, dx=10.0, y_top=100.0),
            gauge=SimpleNamespace(xy=(0.0, 80.0)),
        ),
    )
    event = SimpleNamespace(series=SimpleNamespace(stage_ref_m=[0.1, 0.15, 0.12]))

    # The gauge is 20 m from the top. chan_dist_extended is -20, -10, 0, 10,
    # 20 m, so levels rise upstream to 0.35, 0.25, 0.15, 0.05, -0.05 m. The
    # raised bed in row 0 makes it dry; rows 1 and 2 stay wet.
    site.dem[0, 0] = 0.3
    wet = sloping_plane_wet(site, event)
    np.testing.assert_array_equal(wet[:, 0], [False, True, True, False, False])


def test_bewdley_plane_csi_matches_spike_reference() -> None:
    site = load("bewdley")
    plane = sloping_plane_wet(site, site.events["nov2000"])
    result = outline_metrics(
        plane.astype(np.float32), site.outlines["nov2000"], site.channel
    )

    # EVALUATION §2.1: spike reference plane CSI is 0.853.
    assert result["csi"] == pytest.approx(0.8529, abs=0.0002)
