"""Structured feedback history regression tests (AI §3–4)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import TypeAdapter

from breakline.ai.prompts import HISTORY_TOKEN_CAP, build_prompt
from breakline.ai.prompts.history import history_block
from breakline.ai.proposer import canonical_key, parse_output
from breakline.contracts import (
    BankElement,
    Brief,
    Diagnostic,
    ProposedElement,
    PolylineElement,
    ProposedScheme,
    ProposerOutput,
    RunMetrics,
    RunRecord,
    Scheme,
    SchemeOrigin,
    SessionEvent,
    TemplateElement,
)
from breakline.engine.solver import simulate
from breakline.impacts.metrics import baseline_state
from breakline.sites.sitepack import load

TINY_BRIEF = Brief.model_validate_json(
    (
        Path(__file__).resolve().parents[2] / "bench" / "briefs" / "dev_tiny.json"
    ).read_bytes()
)


def _metrics(
    score: float,
    *,
    feasible: bool = True,
    protected: int = 10,
    newly_flooded: int = 0,
    cost_gbp: float = 100_000.0,
) -> RunMetrics:
    return RunMetrics(
        properties_affected=0,
        properties_flooded=0,
        properties_protected=protected,
        priority_protected=0,
        properties_newly_flooded=newly_flooded,
        newly_wet_area_m2=0.0,
        deeper_area_m2=0.0,
        downstream_stage_change_m=0.0,
        cost_gbp=cost_gbp,
        damage_gbp=0.0,
        damage_avoided_gbp=0.0,
        benefit_cost_ratio=None,
        within_budget=True,
        feasible=feasible,
        score=score,
        mass_error_pct=0.0,
    )


def _diag(
    code: str,
    severity: str,
    message: str,
    element_index: int | None = None,
    *,
    source: str = "impacts",
) -> Diagnostic:
    return Diagnostic(
        code=code,
        severity=severity,
        source=source,
        element_index=element_index,
        message=message,
    )


def _record(
    run_id: str,
    score: float,
    *,
    label: str | None = None,
    banks=(),
    polylines=(),
    templates=(),
    diagnostics=(),
    simulated: bool = True,
    metrics: RunMetrics | None = None,
) -> RunRecord:
    if metrics is None and simulated:
        metrics = _metrics(score)
    return RunRecord(
        run_id=run_id,
        scheme=Scheme(
            scheme_id=run_id,
            label=label or run_id,
            bank_elements=list(banks),
            polyline_elements=list(polylines),
            template_elements=list(templates),
            origin=SchemeOrigin(kind="ai"),
        ),
        event_id="synth",
        window="screen",
        simulated=simulated,
        metrics=metrics,
        diagnostics=list(diagnostics),
    )


def _bank(
    *,
    kind: str = "wall",
    bank: str = "left",
    setback: int = 0,
    from_ch: float = 0.0,
    to_ch: float = 100.0,
    crest: float = 20.0,
) -> BankElement:
    return BankElement(
        kind=kind,
        bank=bank,
        setback_m=setback,
        from_ch_m=from_ch,
        to_ch_m=to_ch,
        crest_m_aod=crest,
    )


def _json_lines(text: str) -> list[dict]:
    return [json.loads(line) for line in text.splitlines() if line.startswith("{")]


def _by_id(text: str) -> dict[str, dict]:
    return {line["id"]: line for line in _json_lines(text)}


def _representative_history() -> tuple[list[RunRecord], list[RunRecord]]:
    """Six top mixed schemes and four previous-round mixed schemes."""
    top = [
        _record(
            f"r02-s{i}-0",
            12.0 - i,
            label=f"Top mixed scheme {i}",
            banks=[
                _bank(
                    kind="wall" if i % 2 == 0 else "demountable",
                    bank="left" if i % 2 == 0 else "right",
                    setback=0 if i % 2 == 0 else 16,
                    from_ch=80.0 + 10 * i,
                    to_ch=160.0 + 10 * i,
                    crest=20.0 + 0.1 * i,
                )
            ],
            templates=[
                TemplateElement(template_id="t1", crest_raise_m=0.0),
                TemplateElement(
                    template_id="t2",
                    crest_raise_m=(0.0, 0.1, 0.2, 0.3, 0.4)[i % 5],
                ),
            ],
        )
        for i in range(6)
    ]
    last = [
        _record(
            f"r01-s{i}-0",
            5.0 - i,
            label=f"Previous mixed scheme {i} with a descriptive label",
            banks=[
                _bank(
                    kind="wall",
                    bank="left",
                    setback=0,
                    from_ch=40.0 + 20 * i,
                    to_ch=120.0 + 20 * i,
                    crest=19.5 + i,
                ),
                _bank(
                    kind="embankment",
                    bank="right",
                    setback=16,
                    from_ch=200.0 + 20 * i,
                    to_ch=260.0 + 20 * i,
                    crest=20.5 + i,
                ),
            ],
            templates=[
                TemplateElement(template_id="t1", crest_raise_m=0.0),
                TemplateElement(template_id="t2", crest_raise_m=0.2),
            ],
            diagnostics=[
                _diag(
                    "overtopped",
                    "critical",
                    f"Overtopped by 0.3 m at chainage {100 + 20 * i} m",
                    1,
                ),
                _diag(
                    "crosses_building",
                    "warning",
                    f"Crosses 1 building (2 cells) at chainage {120 + 20 * i} m (template line)",
                    2,
                ),
                _diag(
                    "no_benefit",
                    "warning",
                    "Protects no properties in this event",
                    None,
                ),
            ],
        )
        for i in range(4)
    ]
    return top, last


@pytest.fixture(scope="module")
def tiny_prompt_context():
    site = load("tiny")
    event = site.events["synth"]
    base = baseline_state(site, simulate(site, event, "screen"))
    return site, event, base


def test_history_includes_compact_element_summaries_and_field_legend():
    template_only = [
        TemplateElement(template_id="t1", crest_raise_m=0.2),
        TemplateElement(template_id="t2", crest_raise_m=0.0),
    ]
    bank_only = [
        _bank(kind="wall", bank="left", setback=0, from_ch=0.0, to_ch=100.0, crest=20.0)
    ]
    mixed_banks = [
        _bank(
            kind="demountable",
            bank="right",
            setback=16,
            from_ch=40.0,
            to_ch=120.0,
            crest=21.5,
        )
    ]
    mixed_templates = [
        TemplateElement(template_id="t1", crest_raise_m=-0.0),
        TemplateElement(template_id="t2", crest_raise_m=0.1),
    ]
    top = [
        _record("top-t", 5.0, templates=template_only),
        _record("top-b", 4.0, banks=bank_only),
        _record("top-m", 3.0, banks=mixed_banks, templates=mixed_templates),
    ]
    last = [
        _record("last-t", 0.0, templates=template_only),
        _record("last-b", 0.0, banks=bank_only),
        _record("last-m", 0.0, banks=mixed_banks, templates=mixed_templates),
    ]
    text = history_block(top=top, last_round=last)
    assert "-0.0" not in text
    assert "templates=[[template_id,crest_raise_m],...]" in text
    assert "banks=[[kind,bank,setback_m,from_ch_m,to_ch_m,crest_m_aod],...]" in text
    assert "polylines=<count>" in text
    assert "zero-based" in text
    assert "bank → polyline → template" in text
    assert "element_index" in text
    assert "coords" not in text and "rationale" not in text

    lines = _by_id(text)
    assert lines["top-t"]["templates"] == [["t1", 0.2], ["t2", 0.0]]
    assert "banks" not in lines["top-t"]
    assert lines["top-b"]["banks"] == [["wall", "left", 0, 0.0, 100.0, 20.0]]
    assert "templates" not in lines["top-b"]
    assert lines["top-m"]["banks"] == [["demountable", "right", 16, 40.0, 120.0, 21.5]]
    assert lines["top-m"]["templates"] == [["t1", 0.0], ["t2", 0.1]]

    for run_id in ("last-t", "last-b", "last-m"):
        line = lines[run_id]
        assert {"id", "label", "metrics", "diagnostics"} <= set(line)
    assert lines["last-t"]["templates"] == [["t1", 0.2], ["t2", 0.0]]
    assert "banks" not in lines["last-t"]
    assert lines["last-b"]["banks"] == [["wall", "left", 0, 0.0, 100.0, 20.0]]
    assert "templates" not in lines["last-b"]
    assert lines["last-m"]["templates"] == [["t1", 0.0], ["t2", 0.1]]

    for run_id in ("top-t", "top-b", "top-m"):
        assert {
            "id",
            "score",
            "protected",
            "newly_flooded",
            "cost_gbp",
        } <= set(lines[run_id])


def test_history_distinguishes_template_raises_and_normalises_signed_zero():
    zero_neg = _record(
        "r-neg",
        0.0,
        templates=[TemplateElement(template_id="t1", crest_raise_m=-0.0)],
    )
    zero_pos = _record(
        "r-pos",
        0.0,
        templates=[TemplateElement(template_id="t1", crest_raise_m=0.0)],
    )
    higher = _record(
        "r-hi",
        0.0,
        templates=[TemplateElement(template_id="t1", crest_raise_m=0.1)],
    )
    bank_neg = _record(
        "r-bank-neg",
        0.0,
        banks=[
            _bank(from_ch=-0.0, to_ch=100.0, crest=-0.0),
        ],
    )
    text = history_block(last_round=[zero_neg, zero_pos, higher, bank_neg])
    assert "-0.0" not in text
    lines = _by_id(text)
    assert lines["r-neg"]["templates"] == [["t1", 0.0]]
    assert lines["r-pos"]["templates"] == [["t1", 0.0]]
    assert lines["r-hi"]["templates"] == [["t1", 0.1]]
    assert lines["r-bank-neg"]["banks"] == [["wall", "left", 0, 0.0, 100.0, 0.0]]
    assert canonical_key(zero_neg.scheme) == canonical_key(zero_pos.scheme)
    assert canonical_key(higher.scheme) != canonical_key(zero_neg.scheme)


def test_history_diagnostic_element_indices_match_displayed_element_order():
    banks = [
        _bank(
            kind="wall",
            bank="right",
            setback=16,
            from_ch=40.0,
            to_ch=120.0,
            crest=21.5,
        ),
        _bank(
            kind="embankment",
            bank="left",
            setback=0,
            from_ch=0.0,
            to_ch=100.0,
            crest=20.0,
        ),
    ]
    templates = [
        TemplateElement(template_id="west", crest_raise_m=0.3),
        TemplateElement(template_id="east", crest_raise_m=0.0),
    ]
    diagnostics = [
        _diag("overtopped", "critical", "crit 0", 0),
        _diag("outflanked", "warning", "warn 1", 1),
        _diag("crest_too_low", "critical", "crit 2", 2),
        _diag("no_benefit", "info", "info global", None),
        _diag("crosses_building", "critical", "crit 3", 3),
    ]
    record = _record(
        "r-mixed",
        1.0,
        banks=banks,
        templates=templates,
        diagnostics=diagnostics,
    )
    reordered = _record(
        "r-reordered",
        1.0,
        banks=list(reversed(banks)),
        templates=list(reversed(templates)),
        diagnostics=diagnostics,
    )
    assert canonical_key(record.scheme) == canonical_key(reordered.scheme)

    lines = _by_id(history_block(last_round=[record, reordered]))
    first = lines["r-mixed"]
    assert first["banks"] == [
        ["wall", "right", 16, 40.0, 120.0, 21.5],
        ["embankment", "left", 0, 0.0, 100.0, 20.0],
    ]
    assert first["templates"] == [["west", 0.3], ["east", 0.0]]
    assert first["diagnostics"] == [
        {
            "severity": "critical",
            "code": "overtopped",
            "message": "crit 0",
            "element_index": 0,
        },
        {
            "severity": "critical",
            "code": "crest_too_low",
            "message": "crit 2",
            "element_index": 2,
        },
        {
            "severity": "critical",
            "code": "crosses_building",
            "message": "crit 3",
            "element_index": 3,
        },
    ]
    second = lines["r-reordered"]
    assert second["banks"] == list(reversed(first["banks"]))
    assert second["templates"] == list(reversed(first["templates"]))
    assert [d["element_index"] for d in second["diagnostics"]] == [0, 2, 3]

    global_record = _record(
        "r-global",
        0.0,
        diagnostics=[_diag("no_benefit", "info", "global", None)],
    )
    global_line = _by_id(history_block(last_round=[global_record]))["r-global"]
    assert global_line["diagnostics"] == [
        {"severity": "info", "code": "no_benefit", "message": "global"}
    ]


def test_history_polyline_count_keeps_zero_based_bank_polyline_template_indices():
    banks = [
        _bank(
            kind="wall",
            bank="left",
            setback=0,
            from_ch=0.0,
            to_ch=100.0,
            crest=20.0,
        )
    ]
    polylines = [
        PolylineElement(
            kind="demountable",
            coords=[(11.25, 22.5), (33.75, 44.5)],
            crest_m_aod=21.0,
            source="user",
        )
    ]
    templates = [TemplateElement(template_id="t1", crest_raise_m=0.2)]
    diagnostics = [
        _diag("overtopped", "critical", "bank diag", 0),
        _diag("outflanked", "warning", "polyline diag", 1),
        _diag("crest_too_low", "critical", "template diag", 2),
    ]
    top_record = _record(
        "top-mixed-poly",
        2.0,
        banks=banks,
        polylines=polylines,
        templates=templates,
    )
    last_record = _record(
        "last-mixed-poly",
        0.0,
        banks=banks,
        polylines=polylines,
        templates=templates,
        diagnostics=diagnostics,
    )
    text = history_block(top=[top_record], last_round=[last_record])
    assert "coords" not in text
    assert "11.25" not in text and "22.5" not in text
    assert "zero-based" in text
    assert "bank → polyline → template" in text

    lines = _by_id(text)
    top_line = lines["top-mixed-poly"]
    assert top_line["banks"] == [["wall", "left", 0, 0.0, 100.0, 20.0]]
    assert top_line["polylines"] == 1
    assert top_line["templates"] == [["t1", 0.2]]

    last_line = lines["last-mixed-poly"]
    assert last_line["banks"] == [["wall", "left", 0, 0.0, 100.0, 20.0]]
    assert last_line["polylines"] == 1
    assert last_line["templates"] == [["t1", 0.2]]
    assert last_line["diagnostics"] == [
        {
            "severity": "critical",
            "code": "overtopped",
            "message": "bank diag",
            "element_index": 0,
        },
        {
            "severity": "critical",
            "code": "crest_too_low",
            "message": "template diag",
            "element_index": 2,
        },
        {
            "severity": "warning",
            "code": "outflanked",
            "message": "polyline diag",
            "element_index": 1,
        },
    ]


def test_representative_history_fits_cap_without_truncating_json():
    top, last = _representative_history()
    assert len(top) == 6 and len(last) == 4
    assert all(
        record.scheme.bank_elements and record.scheme.template_elements
        for record in [*top, *last]
    )
    text = history_block(top=top, last_round=last)
    assert (len(text) + 3) // 4 <= HISTORY_TOKEN_CAP
    lines = _json_lines(text)
    assert len(lines) == 10
    by_id = {line["id"]: line for line in lines}
    for record in [*top, *last]:
        line = by_id[record.run_id]
        assert len(line["banks"]) == len(record.scheme.bank_elements)
        assert len(line["templates"]) == len(record.scheme.template_elements)
        assert all(len(bank) == 6 for bank in line["banks"])
        assert all(len(template) == 2 for template in line["templates"])
        if record in last:
            assert line["diagnostics"]


def test_history_trimming_is_deterministic_complete_and_preserves_parent_ids(
    tiny_prompt_context,
):
    site, event, base = tiny_prompt_context
    top, last = _representative_history()
    two_top_cap = (len(history_block(top=top[:2])) + 3) // 4
    trimmed = history_block(top=top, last_round=last, token_cap=two_top_cap)
    again = history_block(top=top, last_round=last, token_cap=two_top_cap)
    assert trimmed == again
    assert (len(trimmed) + 3) // 4 <= two_top_cap
    lines = _json_lines(trimmed)
    assert 0 < len(lines) < 10
    ids = {line["id"] for line in lines}
    assert top[0].run_id in ids and top[1].run_id in ids
    assert top[-1].run_id not in ids
    assert all(record.run_id not in ids for record in last)
    for line in lines:
        assert all(len(bank) == 6 for bank in line.get("banks", []))
        assert all(len(template) == 2 for template in line.get("templates", []))

    prompt = build_prompt(
        site=site,
        event=event,
        base=base,
        brief=TINY_BRIEF,
        round_number=2,
        strategist=0,
        n=1,
        feedback=True,
        top=top,
        last_round=last,
        history_token_cap=two_top_cap,
    )
    assert set(prompt.history_ids) == ids
    assert "Element summaries:" in prompt.user
    assert prompt.user.startswith(prompt.prefix)

    proposed = ProposerOutput(
        schemes=[
            ProposedScheme(
                label="Next",
                elements=[
                    ProposedElement(
                        kind="wall",
                        bank="left",
                        setback_m=0,
                        from_ch_m=0.0,
                        to_ch_m=100.0,
                        crest_m_aod=20.0,
                    )
                ],
                rationale=(
                    f"Builds on {top[0].run_id} and {top[-1].run_id} "
                    f"but not {last[0].run_id}."
                ),
            )
        ]
    )
    schemes, errors = parse_output(
        proposed,
        site=site,
        round_number=2,
        strategist=0,
        n=1,
        history_ids=prompt.history_ids,
    )
    assert errors == []
    assert schemes[0].origin.parent_ids == [top[0].run_id]


def test_history_feedback_disabled_and_first_round(tiny_prompt_context):
    site, event, base = tiny_prompt_context
    top, last = _representative_history()
    kwargs = dict(
        site=site,
        event=event,
        base=base,
        brief=TINY_BRIEF,
        strategist=0,
        n=4,
        top=top,
        last_round=last,
    )
    first = build_prompt(round_number=1, feedback=True, **kwargs)
    oneshot = build_prompt(round_number=2, feedback=False, **kwargs)
    second = build_prompt(round_number=2, feedback=True, **kwargs)
    for prompt in (first, oneshot):
        assert "HISTORY" not in prompt.user
        assert "Element summaries:" not in prompt.user
        assert prompt.history_ids == ()
    assert "HISTORY" in second.user
    assert "Element summaries:" in second.user
    assert '"templates":[[' in second.user
    assert '"banks":[[' in second.user
    assert second.user.startswith(second.prefix)
    assert first.prefix == oneshot.prefix == second.prefix


def test_history_legacy_records_without_template_fields():
    legacy_bank = RunRecord(
        run_id="legacy-bank",
        scheme=Scheme.model_validate(
            {
                "scheme_id": "legacy-bank",
                "label": "Legacy bank",
                "bank_elements": [
                    {
                        "kind": "wall",
                        "bank": "left",
                        "setback_m": 0,
                        "from_ch_m": 0.0,
                        "to_ch_m": 100.0,
                        "crest_m_aod": 20.0,
                    }
                ],
                "polyline_elements": [],
                "rationale": "",
                "origin": {"kind": "ai"},
            }
        ),
        event_id="synth",
        window="screen",
        simulated=True,
        metrics=_metrics(1.0),
        diagnostics=[
            _diag("overtopped", "warning", "legacy warn", 0),
            _diag("no_benefit", "info", "legacy global", None),
        ],
    )
    legacy_polyline = RunRecord(
        run_id="legacy-polyline",
        scheme=Scheme.model_validate(
            {
                "scheme_id": "legacy-polyline",
                "label": "Legacy polyline",
                "bank_elements": [],
                "polyline_elements": [
                    {
                        "kind": "wall",
                        "coords": [[0.0, 0.0], [10.0, 0.0]],
                        "crest_m_aod": 20.0,
                        "source": "baseline",
                    }
                ],
                "rationale": "",
                "origin": {"kind": "reference"},
            }
        ),
        event_id="synth",
        window="screen",
        simulated=False,
        metrics=None,
        diagnostics=[_diag("outside_domain", "critical", "outside", 0)],
    )
    text = history_block(last_round=[legacy_bank, legacy_polyline])
    assert "coords" not in text
    lines = _by_id(text)
    assert lines["legacy-bank"]["banks"] == [["wall", "left", 0, 0.0, 100.0, 20.0]]
    assert "templates" not in lines["legacy-bank"]
    assert lines["legacy-bank"]["diagnostics"] == [
        {
            "severity": "warning",
            "code": "overtopped",
            "message": "legacy warn",
            "element_index": 0,
        },
        {"severity": "info", "code": "no_benefit", "message": "legacy global"},
    ]
    assert "banks" not in lines["legacy-polyline"]
    assert lines["legacy-polyline"]["polylines"] == 1
    assert "templates" not in lines["legacy-polyline"]
    assert lines["legacy-polyline"]["metrics"] is None
    assert lines["legacy-polyline"]["diagnostics"] == [
        {
            "severity": "critical",
            "code": "outside_domain",
            "message": "outside",
            "element_index": 0,
        }
    ]

    fixture = (
        Path(__file__).resolve().parents[1] / "fixtures" / "sessions" / "tiny-fixture"
    )
    adapter = TypeAdapter(SessionEvent)
    events = [
        adapter.validate_json(line)
        for line in (fixture / "events.jsonl").read_bytes().splitlines()
        if line.strip()
    ]
    records = [event.record for event in events if event.type == "run.completed"]
    legacy_text = history_block(top=records, last_round=records[:4])
    assert "coords" not in legacy_text
    records_by_id = {record.run_id: record for record in records}
    legacy_lines = _json_lines(legacy_text)
    assert legacy_lines
    for line in legacy_lines:
        record = records_by_id[line["id"]]
        if record.scheme.polyline_elements:
            assert line["polylines"] == len(record.scheme.polyline_elements)
        else:
            assert "polylines" not in line
        assert "templates" not in line
