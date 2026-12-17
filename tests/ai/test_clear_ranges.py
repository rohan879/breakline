"""Building clearance in the shared prompt prefix, AI section 3."""

from dataclasses import replace

import numpy as np
import pytest
from shapely.geometry import LineString

from breakline.ai.prompts.site_context import _building_ranges, _clear_ranges
from breakline.contracts import BankElement, Scheme, SchemeOrigin
from breakline.schemes import compiler
from breakline.sites.sitepack import load


def test_single_cell_splits_clear_ranges_and_buffer_matters():
    site = load("tiny")
    grid = site.manifest.grid
    dx = grid.dx
    x, y = grid.x0 + 5.5 * dx, grid.y_top - 2.5 * dx
    line = LineString([(x, y), (x, y - 12 * dx)])
    site = replace(
        site, banks={"left": line}, channel=np.zeros_like(site.channel, dtype=bool)
    )
    occupied = np.zeros_like(site.channel, dtype=bool)
    occupied[8, 5] = True
    # A single building cell is a warning in the compiler, but not building-free.
    spans = _clear_ranges(site, "left", 0, "wall", occupied)
    assert len(spans) == 2 and spans[0][1] < 6 * dx < spans[1][0]
    site.channel[8, 5] = True
    assert _clear_ranges(site, "left", 0, "wall", occupied) == [(0, 12 * dx)]
    site.channel[8, 5] = False
    occupied[:] = False
    occupied[8, 6] = True
    assert _clear_ranges(site, "left", 0, "wall", occupied) == [(0, 12 * dx)]
    assert len(_clear_ranges(site, "left", 0, "embankment", occupied)) == 2
    occupied[:] = False
    site.channel[:] = True
    assert _clear_ranges(site, "left", 0, "wall", occupied) == []
    site.channel[:] = False
    occupied[:] = True
    assert _clear_ranges(site, "left", 0, "wall", occupied) == []


@pytest.mark.parametrize("site_id", ["tiny", "bewdley"])
def test_every_displayed_range_is_clear_in_the_compiler(site_id, monkeypatch):
    site = load(site_id)
    text = _building_ranges(site)
    assert "do not mix endpoints" in text
    assert "Recheck changed endpoints and crest-dependent tie-ins" in text
    monkeypatch.setattr(compiler, "tie_in", lambda *args: None)
    rows = text.splitlines()[1:]
    assert len(rows) == len(site.banks) * len(site.manifest.setbacks_m)
    assert all(
        any(row.split(" | ")[column] != "none" for row in rows) for column in (1, 2)
    )
    for row in rows:
        label, narrow, wide = row.split(" | ")
        bank, setback = label.split()
        assert int(setback) in site.manifest.setbacks_m
        for kind, ranges in (
            ("wall", narrow),
            ("demountable", narrow),
            ("embankment", wide),
        ):
            if ranges == "none":
                continue
            previous = 0
            for pair in ranges.split(","):
                lo, hi = map(int, pair.split("-"))
                assert previous <= lo < hi <= site.banks[bank].length
                assert hi - lo >= 3 * site.manifest.grid.dx
                previous = hi
                element = BankElement(
                    kind=kind,
                    bank=bank,
                    setback_m=int(setback),
                    from_ch_m=lo,
                    to_ch_m=hi,
                    crest_m_aod=20,
                )
                proposal = Scheme(
                    scheme_id="probe",
                    label="probe",
                    bank_elements=[element],
                    origin=SchemeOrigin(kind="baseline"),
                )
                compiled = compiler.compile_scheme(site, proposal)
                assert (
                    len(compiled.element_cells) == 1 and compiled.element_cells[0].size
                )
                assert not any(
                    d.code in {"crosses_building", "crosses_channel", "outside_domain"}
                    for d in compiled.diagnostics
                )
