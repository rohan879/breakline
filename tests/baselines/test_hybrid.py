"""Tests for the hybrid baseline (IMPACTS §6)."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from pydantic import TypeAdapter
from typer.testing import CliRunner

from breakline.baselines import hybrid, nsga
from breakline.baselines.random_search import _median_ground
from breakline.cli import app
from breakline.config import get_settings
from breakline.contracts import (
    BankElement,
    Brief,
    PolylineElement,
    Scheme,
    SchemeOrigin,
    SessionEvent,
    SessionInfo,
    TemplateElement,
)
from breakline.schemes.compiler import MAX_HEIGHT_M
from breakline.sites.sitepack import load
from breakline.validation.verify import verify_session

EVENT = TypeAdapter(SessionEvent)
ROOT = Path(__file__).resolve().parents[2]
TINY_BRIEF = Brief.model_validate_json(
    (ROOT / "bench" / "briefs" / "dev_tiny.json").read_bytes()
)


def _read(path: Path) -> tuple[list[SessionEvent], SessionInfo]:
    events = [
        EVENT.validate_json(line)
        for line in (path / "events.jsonl").read_bytes().splitlines()
    ]
    info = SessionInfo.model_validate_json((path / "session.json").read_bytes())
    return events, info


def _scheme(
    *,
    bank: list[BankElement] | None = None,
    template: list[TemplateElement] | None = None,
    polyline: list[PolylineElement] | None = None,
) -> Scheme:
    return Scheme(
        scheme_id="s",
        label="s",
        bank_elements=bank or [],
        polyline_elements=polyline or [],
        template_elements=template or [],
        origin=SchemeOrigin(kind="ai", strategist="targeted", round=1),
    )


def _same_elements(left: Scheme, right: Scheme) -> bool:
    if len(left.bank_elements) != len(right.bank_elements):
        return False
    for a, b in zip(left.bank_elements, right.bank_elements, strict=True):
        if (a.kind, a.bank, a.setback_m) != (b.kind, b.bank, b.setback_m):
            return False
        for field in ("from_ch_m", "to_ch_m", "crest_m_aod"):
            if abs(getattr(a, field) - getattr(b, field)) > 1e-6:
                return False
    if len(left.template_elements) != len(right.template_elements):
        return False
    for a, b in zip(left.template_elements, right.template_elements, strict=True):
        if (a.template_id, a.crest_raise_m) != (b.template_id, b.crest_raise_m):
            return False
    return not left.polyline_elements and not right.polyline_elements


def test_encode_scheme_round_trips_through_decode() -> None:
    site = load("bewdley")
    scheme = _scheme(
        bank=[
            BankElement(
                kind="embankment",
                bank="left",
                setback_m=16,
                from_ch_m=1456.0,
                to_ch_m=1520.0,
                crest_m_aod=23.6,
            ),
            BankElement(
                kind="wall",
                bank="right",
                setback_m=32,
                from_ch_m=1408.0,
                to_ch_m=1456.0,
                crest_m_aod=23.8,
            ),
        ],
        template=[
            TemplateElement(template_id="severnside_south", crest_raise_m=0.4),
            TemplateElement(template_id="beales_corner_north", crest_raise_m=0.0),
        ],
    )
    row = hybrid.encode_scheme(site, scheme)
    assert row is not None
    assert row.shape == (nsga.N_GENES,)
    assert row.min() >= 0.0 and row.max() <= 1.0
    decoded = nsga.decode_scheme(site, row, 0, 1)
    assert _same_elements(decoded, scheme)
    assert hybrid.classify_scheme(site, scheme) == "exact"
    # Encoding is deterministic.
    assert np.array_equal(hybrid.encode_scheme(site, scheme), row)


def test_encode_scheme_rejects_unencodable_schemes() -> None:
    site = load("bewdley")
    wall = BankElement(
        kind="wall",
        bank="left",
        setback_m=16,
        from_ch_m=1456.0,
        to_ch_m=1520.0,
        crest_m_aod=23.6,
    )
    unencodable = [
        _scheme(
            polyline=[
                PolylineElement(
                    kind="wall",
                    coords=[[0.0, 0.0], [10.0, 0.0]],
                    crest_m_aod=23.0,
                    source="user",
                )
            ]
        ),
        _scheme(bank=[wall] * 5),  # more than four slots
        _scheme(template=[TemplateElement(template_id="unknown", crest_raise_m=0.1)]),
    ]
    for scheme in unencodable:
        assert hybrid.encode_scheme(site, scheme) is None
        assert hybrid.classify_scheme(site, scheme) == "unencodable"


def test_encode_scheme_projects_values_outside_the_gene_space() -> None:
    site = load("bewdley")
    # Setback 40 snaps to 32, the 24 m wall clamps to 48 m, the centre 1172 m
    # snaps into the right-bank range (1183.292 m), and the 40 m crest clamps
    # to ground + MAX_HEIGHT_M.
    scheme = _scheme(
        bank=[
            BankElement(
                kind="wall",
                bank="right",
                setback_m=40,
                from_ch_m=1160.0,
                to_ch_m=1184.0,
                crest_m_aod=40.0,
            )
        ]
    )
    row = hybrid.encode_scheme(site, scheme)
    assert row is not None
    assert row.min() >= 0.0 and row.max() <= 1.0
    assert hybrid.classify_scheme(site, scheme) == "projected"
    decoded = nsga.decode_scheme(site, row, 0, 1)
    (element,) = decoded.bank_elements
    assert element.kind == "wall" and element.bank == "right"
    assert element.setback_m == 32
    assert element.to_ch_m - element.from_ch_m == pytest.approx(48.0)
    centre = (element.from_ch_m + element.to_ch_m) / 2.0
    assert centre == pytest.approx(1183.292, abs=1e-3)
    ground = _median_ground(site, "right", 32, element.from_ch_m, element.to_ch_m)
    assert element.crest_m_aod == pytest.approx(
        round(ground + MAX_HEIGHT_M["wall"], 1), abs=1e-6
    )


def test_empty_scheme_encodes_to_inactive_row() -> None:
    site = load("bewdley")
    row = hybrid.encode_scheme(site, _scheme())
    assert row is not None
    assert np.array_equal(row, np.full(nsga.N_GENES, 0.5))


def test_hybrid_seeds_round_one_from_source_session(tmp_path: Path) -> None:
    site = load("tiny")
    event = site.events["synth"]
    source = nsga.run_nsga(
        site, TINY_BRIEF, event, tmp_path / "source", sims=16, seed=0
    )
    source_events, _ = _read(source)
    (source_proposals,) = [
        e for e in source_events if e.type == "proposals.received" and e.round == 1
    ]

    path = hybrid.run_hybrid(
        site, TINY_BRIEF, event, tmp_path / "hybrid", source, sims=32, seed=0
    )
    events, info = _read(path)
    assert info.session_id.startswith("tiny-hybrid-")
    assert info.status == "completed"
    assert info.arm.arm_id == "hybrid"
    assert info.arm.provider == "none"
    assert info.arm.rounds == 2
    assert info.arm.schemes_per_call == 16
    assert info.arm.verify_top == 4
    assert info.arm.seed == 0

    proposals = [e for e in events if e.type == "proposals.received"]
    assert len(proposals) == 2
    first = proposals[0]
    assert first.round == 1 and first.strategist == "hybrid" and first.call is None
    assert len(first.schemes) == 16
    assert [s.scheme_id for s in first.schemes] == [f"x{i:04}" for i in range(16)]
    assert all(
        s.origin.kind == "nsga"
        and s.origin.strategist == "hybrid"
        and s.origin.round == 1
        for s in first.schemes
    )
    # The seeded round 1 is the source session's round 1, in proposal order.
    for seeded, original in zip(first.schemes, source_proposals.schemes, strict=True):
        assert _same_elements(seeded, original)

    # Deterministic for a seed; a different seed (with its own source session)
    # changes the population.
    again = hybrid.run_hybrid(
        site, TINY_BRIEF, event, tmp_path / "again", source, sims=32, seed=0
    )
    source1 = nsga.run_nsga(
        site, TINY_BRIEF, event, tmp_path / "source1", sims=16, seed=1
    )
    other = hybrid.run_hybrid(
        site, TINY_BRIEF, event, tmp_path / "other", source1, sims=32, seed=1
    )

    def proposed(path_: Path) -> list:
        events_, _ = _read(path_)
        return [s for e in events_ if e.type == "proposals.received" for s in e.schemes]

    assert proposed(path) == proposed(again)
    assert proposed(path) != proposed(other)

    report = verify_session(path)
    assert report["ok"] and report["mismatches"] == 0


def test_hybrid_requires_same_brief_and_seed(tmp_path: Path) -> None:
    site = load("tiny")
    event = site.events["synth"]
    source = nsga.run_nsga(
        site, TINY_BRIEF, event, tmp_path / "source", sims=16, seed=0
    )
    other_brief = TINY_BRIEF.model_copy(
        update={"budget_gbp": TINY_BRIEF.budget_gbp + 1}
    )
    with pytest.raises(ValueError, match="brief"):
        hybrid.run_hybrid(
            site, other_brief, event, tmp_path / "a", source, sims=16, seed=0
        )
    with pytest.raises(ValueError, match="seed"):
        hybrid.run_hybrid(
            site, TINY_BRIEF, event, tmp_path / "b", source, sims=16, seed=1
        )
    with pytest.raises(FileNotFoundError):
        hybrid.run_hybrid(
            site,
            TINY_BRIEF,
            event,
            tmp_path / "c",
            tmp_path / "missing",
            sims=16,
            seed=0,
        )


def test_baseline_cli_hybrid_writes_session(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("BREAKLINE_DATA_DIR", str(tmp_path))
    get_settings.cache_clear()
    try:
        runner = CliRunner()
        brief = str(ROOT / "bench" / "briefs" / "dev_tiny.json")
        first = runner.invoke(
            app, ["baseline", "nsga", "--brief", brief, "--sims", "16", "--seed", "0"]
        )
        assert first.exit_code == 0, first.output
        (source,) = list((tmp_path / "sessions").iterdir())
        result = runner.invoke(
            app,
            [
                "baseline",
                "hybrid",
                "--brief",
                brief,
                "--sims",
                "16",
                "--seed",
                "0",
                "--from-session",
                str(source),
            ],
        )
    finally:
        get_settings.cache_clear()
    assert result.exit_code == 0, result.output
    assert "hybrid:" in result.output
    hybrid_dirs = [
        path
        for path in (tmp_path / "sessions").iterdir()
        if path.name.startswith("tiny-hybrid-")
    ]
    assert len(hybrid_dirs) == 1
    info = SessionInfo.model_validate_json(
        (hybrid_dirs[0] / "session.json").read_bytes()
    )
    assert info.arm.arm_id == "hybrid" and info.arm.seed == 0


def test_baseline_cli_hybrid_rejects_missing_from_session(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("BREAKLINE_DATA_DIR", str(tmp_path))
    get_settings.cache_clear()
    try:
        result = CliRunner().invoke(
            app,
            [
                "baseline",
                "hybrid",
                "--brief",
                str(ROOT / "bench" / "briefs" / "dev_tiny.json"),
                "--sims",
                "16",
            ],
        )
        bad_sims = CliRunner().invoke(
            app,
            [
                "baseline",
                "hybrid",
                "--brief",
                str(ROOT / "bench" / "briefs" / "dev_tiny.json"),
                "--sims",
                "10",
                "--from-session",
                str(tmp_path),
            ],
        )
    finally:
        get_settings.cache_clear()
    assert result.exit_code == 2
    assert "from-session" in result.output
    assert bad_sims.exit_code == 2
    assert "multiple of 16" in bad_sims.output
