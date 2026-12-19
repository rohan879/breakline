"""Spec-value tests for the EVALUATION §2.2 item 1 hydraulic checks."""

from __future__ import annotations

from breakline.sites.sitepack import load
from breakline.validation.hydraulic import ea_scheme, hydraulic_checks


def test_ea_scheme_filters_by_built_year_and_crest_override() -> None:
    site = load("bewdley")
    before = ea_scheme(site, before=2010)
    assert len({el.ref for el in before.polyline_elements}) == 6
    crest_164677 = next(
        el.crest_m_aod for el in before.polyline_elements if el.ref == "164677"
    )
    assert crest_164677 == 23.3  # pack override (SITES §3)
    all_assets = ea_scheme(site)
    assert len({el.ref for el in all_assets.polyline_elements}) == 17


def test_bewdley_hydraulic_checks_match_recorded_values() -> None:
    site = load("bewdley")
    # Screen window keeps the test fast; the full-window rows are in
    # bench/results/hydraulic_checks.json.
    rows = hydraulic_checks(site, windows=("screen",))
    by_check = {row["check"]: row for row in rows}
    assert len(rows) == 4

    registered = by_check["ea_before_2010_protected_registered_screen"]
    assert registered["event_id"] == "nov2000"
    assert registered["value"] == 0
    assert registered["reference"] == 174
    assert "newly flooded 48 (27 in Load Street)" in registered["note"]
    assert "overtopped by 0.51 m" in registered["note"]

    override = by_check["ea_before_2010_protected_override_screen"]
    assert override["value"] == 81
    assert override["reference"] == 174
    assert "newly flooded 21;" in override["note"]
    assert "Severnside N+S protected 81 of 81" in override["note"]
    assert "fully dry from 22.78 m" in override["note"]
    assert "0.47" in override["note"]

    assert by_check["ea_all_assets_protected_override_screen"]["value"] == 107
    gauge = by_check["model_gauge_peak_error_nov2000"]
    assert gauge["value"] == 0.448
    assert gauge["reference"] == 0.0
