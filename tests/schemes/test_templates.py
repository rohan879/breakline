"""EA defence-line templates in the compiler (CONTRACTS §4, ENGINE §6 step 13)."""

from __future__ import annotations

from dataclasses import replace

import numpy as np
import pytest
from shapely.geometry import LineString

from breakline.contracts import (
    BankElement,
    PolylineElement,
    Scheme,
    SchemeOrigin,
    TemplateElement,
)
from breakline.schemes.compiler import compile_scheme
from breakline.schemes.templates import template_catalogue
from breakline.sites import sitepack


@pytest.fixture(scope="module")
def tiny():
    return sitepack.load("tiny")


def _asset(asset_id, kind, crest, coords, line_id: str | None = "east"):
    feature = {
        "asset_id": asset_id,
        "kind": kind,
        "crest_m_aod": crest,
        "crest_source": "actual",
        "built": "2025",
        "geometry": LineString(coords),
    }
    if line_id is not None:
        feature["line_id"] = line_id
    return feature


# Tiny: dx 8 m, x0 0, y_top 320; land east of the channel (cols 27-32) at col 52
# has ground about 19.8 m and no buildings in rows 15-25.
EAST = [
    _asset("a1", "wall", 20.5, [(420, 200), (420, 160)]),
    _asset("a2", "demountable", 20.9, [(420, 160), (420, 136)]),
]


def _site(tiny, assets):
    return replace(tiny, defences_ea=list(assets))


def _scheme(*, bank=(), poly=(), templates=()) -> Scheme:
    return Scheme(
        scheme_id="t",
        label="t",
        bank_elements=list(bank),
        polyline_elements=list(poly),
        template_elements=list(templates),
        origin=SchemeOrigin(kind="ai"),
    )


def _cells(site, coords, kind="wall"):
    from breakline.schemes.compiler import _rasterise_element

    mask = _rasterise_element(LineString(coords), kind, site.manifest.grid)
    return set(np.flatnonzero((mask & ~site.channel).ravel()).tolist())


def test_template_only_scheme_compiles_from_the_catalogue(tiny) -> None:
    # Regression: a template-only scheme used to compile as an empty feasible scheme.
    site = _site(tiny, EAST)
    compiled = compile_scheme(
        site,
        _scheme(templates=[TemplateElement(template_id="east", crest_raise_m=0.2)]),
    )
    assert compiled.feasible
    assert compiled.diagnostics == []
    [stat] = compiled.stats
    assert stat.index == 0 and stat.template_id == "east"
    assert stat.kind == "wall"  # a1 (40 m) is longer than a2 (24 m)
    assert stat.length_m == pytest.approx(64.0)
    assert stat.footprint_cells == compiled.footprint.sum() > 0
    assert compiled.element_lines[0].length == pytest.approx(64.0)

    # The raise is applied to each constituent's own crest.
    only_a1 = _cells(site, EAST[0]["geometry"].coords) - _cells(
        site, EAST[1]["geometry"].coords
    )
    only_a2 = _cells(site, EAST[1]["geometry"].coords) - _cells(
        site, EAST[0]["geometry"].coords
    )
    dem = compiled.dem.ravel()
    assert only_a1 and only_a2
    assert np.allclose(dem[list(only_a1)], 20.7)
    assert np.allclose(dem[list(only_a2)], 21.1)

    parts = compiled.template_parts[0]
    assert [(p.asset_id, p.kind, p.length_m) for p in parts] == [
        ("a1", "wall", pytest.approx(40.0)),
        ("a2", "demountable", pytest.approx(24.0)),
    ]
    assert [p.crest_m_aod for p in parts] == [pytest.approx(20.7), pytest.approx(21.1)]
    assert all(p.footprint_cells > 0 and p.mean_height_m > 0 for p in parts)


def test_constituents_use_own_kind_and_higher_crest_in_shared_cells(tiny) -> None:
    # a1 sorts first and is higher, so a later lower constituent must not overwrite it.
    # a2 is an embankment (buffered by dx) although the representative kind is wall.
    a1 = [(420, 200), (420, 164)]
    a2 = [(420, 164), (420, 136)]
    site = _site(
        tiny,
        [_asset("a1", "wall", 21.0, a1), _asset("a2", "embankment", 20.5, a2)],
    )
    compiled = compile_scheme(
        site,
        _scheme(templates=[TemplateElement(template_id="east", crest_raise_m=0.2)]),
    )
    cells_a1 = _cells(site, a1)
    cells_a2 = _cells(site, a2, "embankment")
    assert len(cells_a2) > len(_cells(site, a2))
    shared = cells_a1 & cells_a2
    assert shared

    ground = site.dem.ravel()
    expected = {c: 21.2 for c in cells_a1} | {c: 20.7 for c in cells_a2 - cells_a1}
    dem = compiled.dem.ravel()
    for cell, crest in expected.items():
        assert dem[cell] == pytest.approx(crest), cell
    assert set(np.flatnonzero(compiled.footprint.ravel()).tolist()) == set(expected)

    [stat] = compiled.stats
    assert stat.kind == "wall"  # a1 (36 m) is longer than a2 (28 m)
    heights = [max(0.0, crest - ground[c]) for c, crest in expected.items()]
    assert stat.mean_height_m == pytest.approx(np.mean(heights))
    assert stat.max_height_m == pytest.approx(max(heights))

    # Parts use their own crest over their own cells.
    part_a2 = compiled.template_parts[0][1]
    assert (part_a2.asset_id, part_a2.kind) == ("a2", "embankment")
    assert part_a2.footprint_cells == len(cells_a2)
    a2_heights = [max(0.0, 20.7 - ground[c]) for c in cells_a2]
    assert part_a2.mean_height_m == pytest.approx(np.mean(a2_heights))
    assert part_a2.max_height_m == pytest.approx(max(a2_heights))


def test_representative_kind_ties_break_by_ascending_asset_id_as_text(tiny) -> None:
    # Equal lengths; "10" sorts before "9" as text.
    site = _site(
        tiny,
        [
            _asset("9", "wall", 20.5, [(420, 200), (420, 168)]),
            _asset("10", "demountable", 20.5, [(420, 168), (420, 136)]),
        ],
    )
    line = template_catalogue(site)["east"]
    assert [a["asset_id"] for a in line.assets] == ["10", "9"]
    assert line.kind == "demountable"


def test_unknown_template_and_empty_catalogue_are_rejected(tiny) -> None:
    template = TemplateElement(template_id="east", crest_raise_m=0.0)
    with pytest.raises(ValueError, match="unknown template_id"):
        compile_scheme(tiny, _scheme(templates=[template]))  # no catalogue
    site = _site(tiny, EAST)
    with pytest.raises(ValueError, match="unknown template_id"):
        compile_scheme(
            site,
            _scheme(templates=[TemplateElement(template_id="west", crest_raise_m=0.0)]),
        )


def test_compiler_rechecks_raise_and_duplicates(tiny) -> None:
    site = _site(tiny, EAST)
    bad_raise = TemplateElement.model_construct(template_id="east", crest_raise_m=0.7)
    with pytest.raises(ValueError, match="crest_raise_m"):
        compile_scheme(
            site, _scheme().model_copy(update={"template_elements": [bad_raise]})
        )
    unhashable = TemplateElement.model_construct(
        template_id=["east"], crest_raise_m=0.0
    )
    with pytest.raises(ValueError, match="unknown template_id"):
        compile_scheme(
            site, _scheme().model_copy(update={"template_elements": [unhashable]})
        )
    ok = TemplateElement(template_id="east", crest_raise_m=0.1)
    with pytest.raises(ValueError, match="duplicate template_id"):
        compile_scheme(
            site, _scheme().model_copy(update={"template_elements": [ok, ok]})
        )


def _three_lines(tiny):
    return _site(
        tiny,
        [
            _asset("a1", "wall", 20.5, [(400, 200), (400, 160)], line_id="t1"),
            _asset("b1", "wall", 20.5, [(440, 200), (440, 160)], line_id="t2"),
            _asset("c1", "wall", 20.5, [(460, 200), (460, 160)], line_id="t3"),
        ],
    )


def _bank(from_ch: float) -> BankElement:
    return BankElement(
        kind="wall",
        bank="left",
        setback_m=16,
        from_ch_m=from_ch,
        to_ch_m=from_ch + 40,
        crest_m_aod=18.6,
    )


def test_templates_count_toward_the_six_element_limit(tiny) -> None:
    site = _three_lines(tiny)
    templates = [
        TemplateElement(template_id=t, crest_raise_m=0.0) for t in ("t1", "t2", "t3")
    ]
    over = compile_scheme(
        site, _scheme(bank=[_bank(40 * i) for i in range(1, 5)], templates=templates)
    )
    [diag] = [d for d in over.diagnostics if d.code == "too_many_elements"]
    assert diag.severity == "critical" and diag.value == 7
    assert not over.feasible

    at_limit = compile_scheme(
        site, _scheme(bank=[_bank(40 * i) for i in range(1, 4)], templates=templates)
    )
    assert "too_many_elements" not in {d.code for d in at_limit.diagnostics}

    # As-built EA polylines still do not count.
    ea = PolylineElement(
        kind="wall",
        coords=[(480, 200), (480, 160)],
        crest_m_aod=20.5,
        source="ea_asset",
    )
    with_ea = compile_scheme(
        site,
        _scheme(
            bank=[_bank(40 * i) for i in range(1, 4)], poly=[ea], templates=templates
        ),
    )
    assert "too_many_elements" not in {d.code for d in with_ea.diagnostics}


def test_indices_follow_bank_polyline_template_order(tiny) -> None:
    site = _site(tiny, EAST)
    poly = PolylineElement(
        kind="wall", coords=[(460, 200), (460, 160)], crest_m_aod=20.5, source="user"
    )
    compiled = compile_scheme(
        site,
        _scheme(
            bank=[_bank(40)],
            poly=[poly],
            templates=[TemplateElement(template_id="east", crest_raise_m=0.0)],
        ),
    )
    assert [s.index for s in compiled.stats] == [0, 1, 2]
    assert [s.template_id for s in compiled.stats] == [None, None, "east"]
    assert list(compiled.template_parts) == [2]


def test_as_built_checks_are_warnings_and_raise_replaces_height_check(tiny) -> None:
    # Through building 0 (rows 11-13, cols 39-41) and the channel (cols 27-32),
    # with a crest about 5 m above ground: as-built geometry stays feasible.
    site = _site(
        tiny,
        [
            _asset("x1", "demountable", 25.0, [(200, 220), (330, 220)]),
            _asset("x2", "wall", 17.0, [(330, 220), (360, 220)]),
        ],
    )
    compiled = compile_scheme(
        site,
        _scheme(templates=[TemplateElement(template_id="east", crest_raise_m=0.5)]),
    )
    codes = {d.code: d for d in compiled.diagnostics}
    assert {"crosses_building", "crosses_channel", "crest_too_low"} <= set(codes)
    assert "crest_too_high" not in codes
    assert all(
        d.severity == "warning" and d.element_index == 0 for d in compiled.diagnostics
    )
    assert "asset x2" in codes["crest_too_low"].message
    assert compiled.feasible
    # Channel cells are removed from the footprint.
    assert not (compiled.footprint & site.channel).any()
    for d in compiled.diagnostics:
        assert len(d.message) <= 140 and d.message.count(". ") == 0


def test_template_past_the_grid_edge_warns_and_keeps_full_length(tiny) -> None:
    site = _site(tiny, [_asset("e1", "wall", 20.5, [(420, 40), (420, -40)])])
    compiled = compile_scheme(
        site,
        _scheme(templates=[TemplateElement(template_id="east", crest_raise_m=0.0)]),
    )
    [diag] = [d for d in compiled.diagnostics if d.code == "outside_domain"]
    assert diag.severity == "warning"
    assert "ties in beyond the model boundary" in diag.message
    assert compiled.feasible
    assert compiled.stats[0].length_m == pytest.approx(80.0)
    assert compiled.template_parts[0][0].length_m == pytest.approx(80.0)
    assert 0 < compiled.stats[0].footprint_cells <= 6  # rows 35-39 only


def test_catalogue_rejects_invalid_packs_and_skips_unlabelled_features(tiny) -> None:
    disconnected = _site(
        tiny,
        [
            _asset("a1", "wall", 20.5, [(420, 200), (420, 160)]),
            _asset("a2", "wall", 20.5, [(420, 140), (420, 100)]),
        ],
    )
    with pytest.raises(ValueError, match="one connected line"):
        template_catalogue(disconnected)
    for bad in ("", " east", "east "):
        with pytest.raises(ValueError, match="invalid line_id"):
            template_catalogue(
                _site(
                    tiny,
                    [_asset("a1", "wall", 20.5, [(420, 200), (420, 160)], line_id=bad)],
                )
            )
    unlabelled = _site(
        tiny, [_asset("a1", "wall", 20.5, [(420, 200), (420, 160)], line_id=None)]
    )
    assert template_catalogue(unlabelled) == {}
