"""EA defence-line templates in proposer schema, parser, dedup and prompts."""

from __future__ import annotations

import json
import math
from dataclasses import replace
from pathlib import Path

import pytest
from pydantic import ValidationError
import numpy as np
from shapely.geometry import LineString

from breakline.ai.clients import LlmResult
from breakline.ai.prompts import build_prompt
from breakline.ai.prompts.site_context import site_context
from breakline.ai.prompts.system import system_prompt
from breakline.ai.proposer import (
    canonical_bank_order,
    canonical_index_order,
    canonical_key,
    canonical_scheme,
    canonical_template_order,
    dedupe,
    normalise_proposer_text,
    parse,
    parse_output,
)
from breakline.contracts import (
    BankElement,
    Brief,
    ElementStats,
    LlmCall,
    PolylineElement,
    ProposedElement,
    ProposedScheme,
    ProposerOutput,
    Scheme,
    SchemeOrigin,
    TemplateElement,
)
from breakline.engine.solver import simulate
from breakline.impacts.metrics import baseline_state
from breakline.schemes.compiler import compile_scheme
from breakline.sites.sitepack import load

TINY_BRIEF = Brief.model_validate_json(
    (
        Path(__file__).resolve().parents[2] / "bench" / "briefs" / "dev_tiny.json"
    ).read_bytes()
)


def _asset(asset_id, kind, crest, coords, line_id):
    return {
        "asset_id": asset_id,
        "kind": kind,
        "crest_m_aod": crest,
        "crest_source": "actual",
        "built": "2025",
        "line_id": line_id,
        "geometry": LineString(coords),
    }


EAST = [
    _asset("a1", "wall", 20.5, [(420, 200), (420, 160)], "east"),
    _asset("a2", "demountable", 20.9, [(420, 160), (420, 136)], "east"),
]
WEST = [_asset("b1", "embankment", 19.5, [(460, 200), (460, 160)], "west")]


@pytest.fixture(scope="module")
def tiny():
    return load("tiny")


@pytest.fixture(scope="module")
def template_site(tiny):
    return replace(tiny, defences_ea=[*EAST, *WEST])


@pytest.fixture(scope="module")
def multi_template_site(tiny):
    assets = [
        _asset("a1", "wall", 20.5, [(400, 200), (400, 160)], "t1"),
        _asset("a2", "wall", 20.5, [(420, 200), (420, 160)], "t2"),
        _asset("a3", "wall", 20.5, [(440, 200), (440, 160)], "t3"),
        _asset("a4", "wall", 20.5, [(460, 200), (460, 160)], "t4"),
    ]
    return replace(tiny, defences_ea=assets)


def _proposed_bank(**overrides) -> ProposedElement:
    payload = {
        "kind": "wall",
        "bank": "left",
        "setback_m": 0,
        "from_ch_m": 0.0,
        "to_ch_m": 100.0,
        "crest_m_aod": 20.0,
    }
    payload.update(overrides)
    return ProposedElement(**payload)


def _llm_result(parsed, raw_text: str = "", *, ok: bool = True) -> LlmResult:
    return LlmResult(
        parsed=parsed,
        raw_text=raw_text,
        call=LlmCall(
            provider="fireworks",
            model_requested="requested-model",
            model_served="served-model",
            latency_s=0.1,
            tokens_in=100,
            tokens_out=100,
            cost_usd=0.01,
            ok=ok,
        ),
    )


def test_proposer_schema_supports_bank_template_and_mixed_schemes():
    bank = _proposed_bank()
    template = TemplateElement(template_id="east", crest_raise_m=0.2)
    bank_only = ProposedScheme(label="Bank", elements=[bank], rationale="")
    template_only = ProposedScheme(
        label="Template", elements=[], template_elements=[template], rationale=""
    )
    implicit_template_only = ProposedScheme(
        label="Implicit template", template_elements=[template], rationale=""
    )
    assert implicit_template_only.elements == []
    mixed = ProposedScheme(
        label="Mixed", elements=[bank], template_elements=[template], rationale=""
    )
    doc = ProposerOutput(schemes=[bank_only, template_only, mixed])
    roundtrip = ProposerOutput.model_validate_json(doc.model_dump_json())
    assert len(roundtrip.schemes) == 3
    assert roundtrip.schemes[1].elements == []
    assert roundtrip.schemes[1].template_elements == [template]
    assert roundtrip.schemes[2].elements == [bank]
    assert roundtrip.schemes[2].template_elements == [template]

    # Existing bank-only JSON without template_elements remains valid.
    legacy = {
        "schemes": [
            {
                "label": "Old",
                "elements": [bank.model_dump()],
                "rationale": "",
            }
        ]
    }
    old = ProposerOutput.model_validate_json(json.dumps(legacy))
    assert old.schemes[0].template_elements == []

    with pytest.raises(ValidationError):
        ProposedScheme(label="Empty", elements=[], rationale="")
    with pytest.raises(ValidationError):
        ProposedScheme(
            label="Too many",
            elements=[bank] * 4,
            template_elements=[template] * 4,
            rationale="",
        )
    at_limit = ProposedScheme(
        label="Six",
        elements=[bank] * 4,
        template_elements=[template] * 2,
        rationale="",
    )
    assert len(at_limit.elements) + len(at_limit.template_elements) == 6

    schema = ProposerOutput.model_json_schema()
    assert "TemplateElement" in schema["$defs"]
    scheme_schema = schema["$defs"]["ProposedScheme"]
    assert "elements" in scheme_schema["required"]
    assert "template_elements" in scheme_schema["required"]
    assert (
        scheme_schema["properties"]["template_elements"]["items"]["$ref"]
        == "#/$defs/TemplateElement"
    )
    template_schema = schema["$defs"]["TemplateElement"]
    assert set(template_schema["properties"]) == {"template_id", "crest_raise_m"}
    assert "coords" not in template_schema["properties"]
    raise_schema = template_schema["properties"]["crest_raise_m"]
    assert (raise_schema["minimum"], raise_schema["maximum"]) == (0.0, 0.5)
    assert raise_schema["multipleOf"] == 0.1


def test_parse_template_only_and_mixed_schemes(template_site):
    template_east = TemplateElement(template_id="east", crest_raise_m=0.2)
    template_west = TemplateElement(template_id="west", crest_raise_m=0.0)
    doc = ProposerOutput(
        schemes=[
            ProposedScheme(
                label="Template only",
                elements=[],
                template_elements=[template_east],
                rationale="Raise east",
            ),
            ProposedScheme(
                label="Mixed",
                elements=[_proposed_bank()],
                template_elements=[template_west],
                rationale="Bank plus west",
            ),
        ]
    )
    schemes, errors = parse_output(
        doc, site=template_site, round_number=2, strategist=1, n=2, model="m"
    )
    assert errors == []
    assert [s.scheme_id for s in schemes] == ["r02-s1-0", "r02-s1-1"]
    assert schemes[0].bank_elements == [] and schemes[0].polyline_elements == []
    assert schemes[0].template_elements == [template_east]
    assert schemes[1].bank_elements == [
        BankElement(
            kind="wall",
            bank="left",
            setback_m=0,
            from_ch_m=0.0,
            to_ch_m=100.0,
            crest_m_aod=20.0,
        )
    ]
    assert schemes[1].template_elements == [template_west]
    assert set(schemes[0].template_elements[0].model_dump()) == {
        "template_id",
        "crest_raise_m",
    }


def test_parser_rejects_unknown_template_and_missing_catalogue(template_site, tiny):
    unknown = ProposedScheme(
        label="Unknown",
        elements=[_proposed_bank()],
        template_elements=[TemplateElement(template_id="missing", crest_raise_m=0.0)],
        rationale="",
    )
    schemes, errors = parse_output(
        ProposerOutput(schemes=[unknown]),
        site=template_site,
        round_number=1,
        strategist=0,
        n=1,
    )
    assert schemes == []
    assert any("unknown template_id 'missing'" in error for error in errors)

    no_catalogue = ProposedScheme(
        label="No catalogue",
        elements=[],
        template_elements=[TemplateElement(template_id="east", crest_raise_m=0.0)],
        rationale="",
    )
    schemes, errors = parse_output(
        ProposerOutput(schemes=[no_catalogue]),
        site=tiny,
        round_number=1,
        strategist=0,
        n=1,
    )
    assert schemes == []
    assert any("unknown template_id 'east'" in error for error in errors)


def test_parser_rejects_duplicate_template_ids(template_site):
    first = TemplateElement(template_id="east", crest_raise_m=0.0)
    second = TemplateElement(template_id="east", crest_raise_m=0.2)
    duplicate = ProposedScheme(
        label="Duplicate",
        elements=[_proposed_bank()],
        template_elements=[first, second],
        rationale="",
    )
    good = ProposedScheme(
        label="Good",
        elements=[],
        template_elements=[TemplateElement(template_id="west", crest_raise_m=0.0)],
        rationale="",
    )
    schemes, errors = parse_output(
        ProposerOutput(schemes=[duplicate, good]),
        site=template_site,
        round_number=1,
        strategist=0,
        n=2,
    )
    assert [s.label for s in schemes] == ["Good"]
    assert any("duplicate template_id 'east'" in error for error in errors)


@pytest.mark.parametrize("raise_m", [0.0, 0.1, 0.2, 0.3, 0.4, 0.5])
def test_allowed_raises_validate(raise_m):
    assert (
        TemplateElement(template_id="east", crest_raise_m=raise_m).crest_raise_m
        == raise_m
    )


@pytest.mark.parametrize("raise_m", [0.05, 0.25, 0.55, -0.1, 1.0])
def test_invalid_raises_are_rejected_by_schema_and_parser(template_site, raise_m):
    with pytest.raises(ValidationError):
        TemplateElement(template_id="east", crest_raise_m=raise_m)
    bad = TemplateElement.model_construct(template_id="east", crest_raise_m=raise_m)
    scheme = ProposedScheme.model_construct(
        label="Bad", elements=[], template_elements=[bad], rationale=""
    )
    schemes, errors = parse_output(
        ProposerOutput.model_construct(schemes=[scheme]),
        site=template_site,
        round_number=1,
        strategist=0,
        n=1,
    )
    assert schemes == []
    assert errors and any("template" in error for error in errors)


def test_combined_six_element_limit_is_enforced_and_trimmed(multi_template_site):
    bank = _proposed_bank().model_dump()
    templates = [
        TemplateElement(template_id=template_id, crest_raise_m=0.0).model_dump()
        for template_id in ("t1", "t2", "t3", "t4")
    ]
    raw = json.dumps(
        {
            "schemes": [
                {
                    "label": "Eight",
                    "elements": [bank] * 4,
                    "template_elements": templates,
                    "rationale": "",
                }
            ]
        }
    )
    with pytest.raises(ValidationError):
        ProposerOutput.model_validate_json(raw)
    normalised = normalise_proposer_text(raw)
    parsed = ProposerOutput.model_validate_json(normalised)
    assert len(parsed.schemes[0].elements) == 4
    assert [t.template_id for t in parsed.schemes[0].template_elements] == ["t1", "t2"]

    schemes, errors = parse(
        _llm_result(parsed, raw),
        site=multi_template_site,
        round_number=1,
        strategist=0,
        n=1,
    )
    assert len(schemes) == 1
    assert len(schemes[0].bank_elements) == 4
    assert [t.template_id for t in schemes[0].template_elements] == ["t1", "t2"]
    assert errors == ["r01-s0-0: dropped 2 elements beyond 6"]

    # The parser also enforces the combined limit if given an unvalidated object.
    constructed = ProposerOutput.model_construct(
        schemes=[
            ProposedScheme.model_construct(
                label="Eight",
                elements=[_proposed_bank()] * 4,
                template_elements=[
                    TemplateElement(template_id=template_id, crest_raise_m=0.0)
                    for template_id in ("t1", "t2", "t3", "t4")
                ],
                rationale="",
            )
        ]
    )
    schemes, errors = parse_output(
        constructed,
        site=multi_template_site,
        round_number=1,
        strategist=0,
        n=1,
    )
    assert [t.template_id for t in schemes[0].template_elements] == ["t1", "t2"]
    assert errors == ["r01-s0-0: dropped 2 elements beyond 6"]


def test_template_only_raw_json_may_omit_elements_and_still_trims(
    multi_template_site,
):
    templates = [
        TemplateElement(template_id=template_id, crest_raise_m=0.0).model_dump()
        for template_id in ("t1", "t2")
    ]
    raw = json.dumps(
        {
            "schemes": [
                {
                    "label": "Template only",
                    "template_elements": templates,
                    "rationale": "",
                }
            ]
        }
    )
    parsed = ProposerOutput.model_validate_json(raw)
    assert parsed.schemes[0].elements == []
    schemes, errors = parse_output(
        parsed,
        site=multi_template_site,
        round_number=1,
        strategist=0,
        n=1,
    )
    assert errors == []
    assert [t.template_id for t in schemes[0].template_elements] == ["t1", "t2"]

    seven = [
        TemplateElement(template_id=template_id, crest_raise_m=0.0).model_dump()
        for template_id in ("t1", "t2", "t3", "t4", "t1", "t2", "t3")
    ]
    raw_seven = json.dumps(
        {"schemes": [{"label": "Seven", "template_elements": seven, "rationale": ""}]}
    )
    with pytest.raises(ValidationError):
        ProposerOutput.model_validate_json(raw_seven)
    normalised = ProposerOutput.model_validate_json(normalise_proposer_text(raw_seven))
    assert len(normalised.schemes[0].template_elements) == 6


def test_bank_only_seven_elements_trimming_is_preserved():
    raw = json.dumps(
        {
            "schemes": [
                {
                    "label": "Seven",
                    "elements": [_proposed_bank().model_dump()] * 7,
                    "rationale": "",
                }
            ]
        }
    )
    with pytest.raises(ValidationError):
        ProposerOutput.model_validate_json(raw)
    parsed = ProposerOutput.model_validate_json(normalise_proposer_text(raw))
    assert len(parsed.schemes[0].elements) == 6
    assert parsed.schemes[0].template_elements == []


def test_template_coordinates_are_never_accepted_or_generated(template_site):
    raw = json.dumps(
        {
            "schemes": [
                {
                    "label": "Coords",
                    "elements": [],
                    "rationale": "",
                    "template_elements": [
                        {
                            "template_id": "east",
                            "crest_raise_m": 0.0,
                            "coords": [[420.0, 200.0], [420.0, 160.0]],
                        }
                    ],
                }
            ]
        }
    )
    with pytest.raises(ValidationError):
        ProposerOutput.model_validate_json(raw)
    assert normalise_proposer_text(raw) == raw

    schemes, errors = parse_output(
        ProposerOutput(
            schemes=[
                ProposedScheme(
                    label="T",
                    elements=[],
                    template_elements=[
                        TemplateElement(template_id="east", crest_raise_m=0.0)
                    ],
                    rationale="",
                )
            ]
        ),
        site=template_site,
        round_number=1,
        strategist=0,
        n=1,
    )
    assert errors == []
    assert schemes[0].template_elements[0].model_dump() == {
        "template_id": "east",
        "crest_raise_m": 0.0,
    }


def test_f2_scheme_count_handling_with_templates(template_site):
    template = TemplateElement(template_id="east", crest_raise_m=0.0)

    def scheme(index: int) -> ProposedScheme:
        return ProposedScheme(
            label=f"S{index}", elements=[], template_elements=[template], rationale=""
        )

    fewer, fewer_errors = parse_output(
        ProposerOutput(schemes=[scheme(0), scheme(1)]),
        site=template_site,
        round_number=1,
        strategist=0,
        n=4,
    )
    assert [s.scheme_id for s in fewer] == ["r01-s0-0", "r01-s0-1"]
    assert fewer_errors == ["expected 4 schemes, got 2"]

    more, more_errors = parse_output(
        ProposerOutput(schemes=[scheme(index) for index in range(7)]),
        site=template_site,
        round_number=1,
        strategist=0,
        n=4,
    )
    assert [s.scheme_id for s in more] == [
        "r01-s0-0",
        "r01-s0-1",
        "r01-s0-2",
        "r01-s0-3",
    ]
    assert more_errors == ["expected 4 schemes, got 7; dropped 3"]


def test_canonical_key_and_order_include_templates_and_raises():
    b1 = BankElement(
        kind="wall",
        bank="left",
        setback_m=0,
        from_ch_m=0.0,
        to_ch_m=100.0,
        crest_m_aod=20.0,
    )
    b2 = BankElement(
        kind="embankment",
        bank="right",
        setback_m=16,
        from_ch_m=100.0,
        to_ch_m=200.0,
        crest_m_aod=21.0,
    )
    west = TemplateElement(template_id="west", crest_raise_m=0.3)
    east = TemplateElement(template_id="east", crest_raise_m=0.0)

    def make(scheme_id: str, banks, templates) -> Scheme:
        return Scheme(
            scheme_id=scheme_id,
            label=scheme_id,
            bank_elements=list(banks),
            template_elements=list(templates),
            origin=SchemeOrigin(kind="ai"),
        )

    a = make("a", [b1, b2], [west, east])
    b = make("b", [b2, b1], [east, west])
    assert canonical_key(a) == canonical_key(b)
    key_doc = json.loads(canonical_key(a))
    assert {"template_id": "west", "crest_raise_m": 0.3} in key_doc
    assert {"template_id": "east", "crest_raise_m": 0.0} in key_doc

    different_raise = make(
        "c", [b1, b2], [west, TemplateElement(template_id="east", crest_raise_m=0.1)]
    )
    assert canonical_key(different_raise) != canonical_key(a)
    different_id = make(
        "d", [b1, b2], [west, TemplateElement(template_id="other", crest_raise_m=0.0)]
    )
    assert canonical_key(different_id) != canonical_key(a)

    unique, duplicates = dedupe([a, b, different_raise])
    assert [scheme.scheme_id for scheme in unique] == ["a", "c"]
    assert [(dup.scheme.scheme_id, dup.original_id) for dup in duplicates] == [
        ("b", "a")
    ]

    poly = PolylineElement(
        kind="wall",
        coords=[(1.0, 2.0), (3.0, 4.0)],
        crest_m_aod=20.0,
        source="user",
    )
    owner = Scheme(
        scheme_id="owner",
        label="owner",
        bank_elements=[b2, b1],
        polyline_elements=[poly],
        template_elements=[west, east],
        origin=SchemeOrigin(kind="ai"),
    )
    ordered = canonical_scheme(owner)
    owner_flat = [
        *owner.bank_elements,
        *owner.polyline_elements,
        *owner.template_elements,
    ]
    canonical_flat = [
        *ordered.bank_elements,
        *ordered.polyline_elements,
        *ordered.template_elements,
    ]
    assert [
        owner_flat[index] for index in canonical_index_order(owner)
    ] == canonical_flat
    assert canonical_bank_order(owner) == [1, 0]
    # Sorted by canonical JSON: east 0.0 sorts before west 0.3.
    assert canonical_template_order(owner) == [1, 0]


def test_template_site_context_and_shared_prefix(template_site, tiny):
    event = template_site.events["synth"]
    base = baseline_state(template_site, simulate(template_site, event, "screen"))
    system = system_prompt(template_site)
    assert "Template element" in system
    assert "0.0-0.5" in system and "0.1 m" in system
    assert "full construction cost" in system
    assert "counts as one element" in system
    assert "template coordinates" in system
    schema_line = next(
        line for line in system.splitlines() if line.startswith("Schema: ")
    )
    schema = json.loads(schema_line.removeprefix("Schema: "))
    assert "TemplateElement" in schema["$defs"]

    context = site_context(template_site, event, base, TINY_BRIEF)
    assert "EA defence-line templates" in context
    assert (
        "east | left ch 120–184 | wall 20.5 m (40 m); demountable 20.9 m (24 m) | 64"
        in context
    )
    assert "west | left ch 120–160 | embankment 19.5 m (40 m) | 40" in context
    assert "0.0–0.5 m in 0.1 m increments" in context
    assert "full construction cost" in context and "including at 0.0 m raise" in context
    assert "counts as one element" in context
    assert "never provide template coordinates" in context
    assert "Sampled building-free main-line chainage pairs" in context
    assert "six-asset" not in context.lower() and "benchmark" not in context.lower()

    prompts = [
        build_prompt(
            site=template_site,
            event=event,
            base=base,
            brief=TINY_BRIEF,
            round_number=1,
            strategist=index,
            n=4,
        )
        for index in range(4)
    ]
    assert all(prompt.system == prompts[0].system for prompt in prompts)
    assert all(prompt.prefix == prompts[0].prefix for prompt in prompts)
    assert all(prompt.user.startswith(prompts[0].prefix) for prompt in prompts)
    assert prompts[0].prefix.index("EA defence-line templates") > prompts[
        0
    ].prefix.index("Existing EA defences")

    tiny_event = tiny.events["synth"]
    tiny_base = baseline_state(tiny, simulate(tiny, tiny_event, "screen"))
    assert "EA defence-line templates: none." in site_context(
        tiny, tiny_event, tiny_base, TINY_BRIEF
    )


def test_canonical_key_and_order_normalise_signed_zero_template_raises(
    template_site,
):
    # The shared contract accepts both signs and the compiler produces identical
    # terrain; canonical ordering and deduplication must therefore agree.
    t1_neg = TemplateElement(template_id="east", crest_raise_m=-0.0)
    t1_pos = TemplateElement(template_id="east", crest_raise_m=0.0)
    assert t1_neg.crest_raise_m == t1_pos.crest_raise_m == 0.0
    origin = SchemeOrigin(kind="ai")
    compiled_neg = compile_scheme(
        template_site,
        Scheme(
            scheme_id="neg",
            label="neg",
            template_elements=[t1_neg],
            origin=origin,
        ),
    )
    compiled_pos = compile_scheme(
        template_site,
        Scheme(
            scheme_id="pos",
            label="pos",
            template_elements=[t1_pos],
            origin=origin,
        ),
    )
    assert np.array_equal(compiled_neg.dem, compiled_pos.dem)
    assert np.array_equal(compiled_neg.footprint, compiled_pos.footprint)

    b1 = BankElement(
        kind="wall",
        bank="left",
        setback_m=0,
        from_ch_m=0.0,
        to_ch_m=100.0,
        crest_m_aod=20.0,
    )
    b2 = BankElement(
        kind="embankment",
        bank="right",
        setback_m=16,
        from_ch_m=100.0,
        to_ch_m=200.0,
        crest_m_aod=21.0,
    )
    t2_pos = TemplateElement(template_id="west", crest_raise_m=0.0)

    def make(scheme_id, banks, templates):
        return Scheme(
            scheme_id=scheme_id,
            label=scheme_id,
            bank_elements=list(banks),
            template_elements=list(templates),
            origin=origin,
        )

    neg = make("neg", [b1, b2], [t1_neg, t2_pos])
    reordered = make(
        "reordered",
        [b2, b1],
        [
            TemplateElement(template_id="west", crest_raise_m=-0.0),
            TemplateElement(template_id="east", crest_raise_m=0.0),
        ],
    )
    assert canonical_key(neg) == canonical_key(reordered)
    assert "-0.0" not in canonical_key(neg)
    key_doc = json.loads(canonical_key(neg))
    for item in key_doc:
        if "crest_raise_m" in item:
            assert math.copysign(1.0, item["crest_raise_m"]) > 0

    assert [
        neg.template_elements[i].template_id for i in canonical_template_order(neg)
    ] == ["east", "west"]
    assert [
        reordered.template_elements[i].template_id
        for i in canonical_template_order(reordered)
    ] == ["east", "west"]
    neg_flat = [*neg.bank_elements, *neg.template_elements]
    reordered_flat = [*reordered.bank_elements, *reordered.template_elements]
    assert [neg_flat[i] for i in canonical_index_order(neg)] == [
        reordered_flat[i] for i in canonical_index_order(reordered)
    ]
    canonical_neg = canonical_scheme(neg)
    canonical_reordered = canonical_scheme(reordered)
    assert canonical_neg.bank_elements == canonical_reordered.bank_elements
    assert canonical_neg.template_elements == canonical_reordered.template_elements
    assert "-0.0" not in json.dumps(canonical_neg.model_dump())

    other_raise = make(
        "other_raise",
        [b1, b2],
        [TemplateElement(template_id="east", crest_raise_m=0.1), t2_pos],
    )
    other_id = make(
        "other_id",
        [b1, b2],
        [
            TemplateElement(template_id="east", crest_raise_m=0.0),
            TemplateElement(template_id="other", crest_raise_m=0.0),
        ],
    )
    assert canonical_key(neg) != canonical_key(other_raise)
    assert canonical_key(neg) != canonical_key(other_id)
    unique, duplicates = dedupe([neg, reordered, other_raise, other_id])
    assert [scheme.scheme_id for scheme in unique] == [
        "neg",
        "other_raise",
        "other_id",
    ]
    assert [(dup.scheme.scheme_id, dup.original_id) for dup in duplicates] == [
        ("reordered", "neg")
    ]

    # Signed zero in bank fields is canonicalised the same way.
    b_neg = BankElement(
        kind="wall",
        bank="left",
        setback_m=0,
        from_ch_m=-0.0,
        to_ch_m=100.0,
        crest_m_aod=20.0,
    )
    b_pos = BankElement(
        kind="wall",
        bank="left",
        setback_m=0,
        from_ch_m=0.0,
        to_ch_m=100.0,
        crest_m_aod=20.0,
    )
    assert canonical_key(make("bneg", [b_neg], [])) == canonical_key(
        make("bpos", [b_pos], [])
    )


def test_legacy_scheme_and_stats_defaults():
    scheme = Scheme.model_validate(
        {
            "scheme_id": "legacy",
            "label": "Legacy",
            "bank_elements": [],
            "polyline_elements": [],
            "rationale": "",
            "origin": {"kind": "ai"},
        }
    )
    assert scheme.template_elements == []
    stat = ElementStats.model_validate(
        {
            "index": 0,
            "kind": "wall",
            "length_m": 10.0,
            "mean_height_m": 1.0,
            "max_height_m": 1.0,
            "footprint_cells": 2,
            "line": [],
        }
    )
    assert stat.template_id is None
