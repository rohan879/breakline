"""Integration tests for validation reports and overlays."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from breakline.sites.sitepack import load
from breakline.validation import validate as validate_module
from breakline.validation.validate import validate_site


def test_validate_site_writes_both_windows_and_spec_metrics(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    site = load("tiny")
    depth = np.zeros_like(site.dem)
    depth[0, 0:2] = 0.2
    depth[1, 0] = 0.2
    depth[2, 0:3] = 0.2
    outline = np.zeros_like(site.channel)
    outline[0, 0:2] = True
    outline[1, 0] = True
    outline[2, 2] = True
    channel = np.zeros_like(site.channel)
    channel[2, 2] = True
    site = replace(
        site,
        dem=np.zeros_like(site.dem),
        channel=channel,
        outlines={"synth": outline},
        manifest=site.manifest.model_copy(update={"validation_events": ["synth"]}),
    )
    output = SimpleNamespace(max_depth=depth, mass_error_pct=0.25, unstable=False)
    monkeypatch.setattr(validate_module, "simulate", lambda *args, **kwargs: output)
    results = tmp_path / "results"
    evidence = tmp_path / "evidence"

    full = validate_site(site, "full", results_dir=results, evidence_dir=evidence)
    screen = validate_site(site, "screen", results_dir=results, evidence_dir=evidence)

    assert set(screen["windows"]) == {"full", "screen"}
    event = full["windows"]["full"]["events"][0]
    assert event["event_id"] == "synth"
    assert event["csi"] == pytest.approx(3 / 5)
    assert event["hit_rate"] == pytest.approx(1.0)
    assert event["false_alarm_ratio"] == pytest.approx(2 / 5)
    assert event["bias"] == pytest.approx(5 / 3)
    assert event["mass_error_pct"] == 0.25
    assert event["gauge_peak_error_m"] is not None
    assert event["plane_csi"] is not None
    assert (evidence / "validation_tiny_synth.png").is_file()
    saved = json.loads((results / "validation_tiny.json").read_text())
    assert saved == screen
