"""Offline tests for proposer parsing, normalisation and dedup (AI §4)."""

from __future__ import annotations

import asyncio
import json

import httpx2
import openai
import pytest
from pydantic import ValidationError

from breakline.ai import clients
from breakline.ai.clients import LlmResult, complete_json
from breakline.ai.prompts import TEMPERATURE, build_prompt, max_tokens_for, seed_for
from breakline.ai.proposer import (
    canonical_key,
    dedupe,
    duplicate_diagnostic,
    normalise_proposer_text,
    parse,
    parse_output,
)
from breakline.config import Settings, get_settings
from breakline.contracts import (
    BankElement,
    Brief,
    Diagnostic,
    LlmCall,
    ProposedElement,
    ProposedScheme,
    ProposerOutput,
    Scheme,
    SchemeOrigin,
)
from breakline.engine.solver import simulate
from breakline.impacts.metrics import baseline_state
from breakline.sites.sitepack import load


def element(**overrides) -> ProposedElement:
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


def scheme(
    label: str, elements: list[ProposedElement], rationale: str = ""
) -> ProposedScheme:
    return ProposedScheme(label=label, elements=elements, rationale=rationale)


def output(count: int, **element_overrides) -> ProposerOutput:
    return ProposerOutput(
        schemes=[
            scheme(f"Scheme {i}", [element(**element_overrides)]) for i in range(count)
        ]
    )


def llm_result(parsed, served_model: str = "served-model") -> LlmResult:
    call = LlmCall(
        provider="fireworks",
        model_requested="requested-model",
        model_served=served_model,
        latency_s=1.0,
        tokens_in=100,
        tokens_out=100,
        cost_usd=0.01,
        ok=parsed is not None,
    )
    return LlmResult(parsed=parsed, raw_text="", call=call)


def bank_scheme(scheme_id: str, elements: list[BankElement]) -> Scheme:
    return Scheme(
        scheme_id=scheme_id,
        label=scheme_id,
        bank_elements=elements,
        origin=SchemeOrigin(kind="ai"),
    )


def test_parse_ids_origin_and_parent_ids():
    site = load("tiny")
    output_doc = ProposerOutput(
        schemes=[
            scheme(
                "First",
                [element()],
                rationale="Builds on r02-s1-01 and r02-s1-0; ignores r99-s9-9.",
            ),
            scheme(
                "Second", [element()], rationale="Mentions r02-s1-0 twice: r02-s1-0."
            ),
            scheme("Third", [element()]),
            scheme("Fourth", [element()]),
        ]
    )
    schemes, errors = parse_output(
        output_doc,
        site=site,
        round_number=3,
        strategist=1,
        n=4,
        history_ids=["r02-s1-0", "r02-s1-01"],
        model="served-model",
    )
    assert errors == []
    assert [s.scheme_id for s in schemes] == [
        "r03-s1-0",
        "r03-s1-1",
        "r03-s1-2",
        "r03-s1-3",
    ]
    assert [s.label for s in schemes] == ["First", "Second", "Third", "Fourth"]
    assert all(s.polyline_elements == [] for s in schemes)
    assert schemes[0].origin.strategist == "setback"
    assert schemes[0].origin.kind == "ai"
    assert schemes[0].origin.model == "served-model"
    assert schemes[0].origin.round == 3
    assert schemes[0].origin.parent_ids == ["r02-s1-01", "r02-s1-0"]
    assert schemes[1].origin.parent_ids == ["r02-s1-0"]
    assert schemes[2].origin.parent_ids == []
    assert schemes[0].rationale.startswith("Builds on r02-s1-01")


def test_parse_normalisation_records_each_rule():
    site = load("tiny")
    output_doc = ProposerOutput(
        schemes=[
            scheme(
                "Normalise me",
                [
                    element(
                        setback_m=24,
                        from_ch_m=-10.0,
                        to_ch_m=400.0,
                        crest_m_aod=22.34,
                    ),
                    element(
                        setback_m=8, from_ch_m=0.0, to_ch_m=320.0, crest_m_aod=22.3
                    ),
                    element(
                        setback_m=16, from_ch_m=10.0, to_ch_m=20.0, crest_m_aod=22.3
                    ),
                ],
            )
        ]
    )
    schemes, errors = parse_output(
        output_doc, site=site, round_number=1, strategist=0, n=1, model="m"
    )
    assert len(schemes) == 1
    assert schemes[0].scheme_id == "r01-s0-0"
    elements = schemes[0].bank_elements
    assert elements[0] == BankElement(
        kind="wall",
        bank="left",
        setback_m=16,
        from_ch_m=0.0,
        to_ch_m=320.0,
        crest_m_aod=22.3,
    )
    assert elements[1].setback_m == 0  # tie 8 between 0 and 16 -> smaller
    assert elements[2].setback_m == 16
    assert len(errors) == 5
    assert any("setback_m 24 snapped to 16" in error for error in errors)
    assert any("setback_m 8 snapped to 0" in error for error in errors)
    assert any("from_ch_m -10 clipped to 0" in error for error in errors)
    assert any("to_ch_m 400 clipped to 320" in error for error in errors)
    assert any("crest_m_aod 22.34 rounded to 22.3" in error for error in errors)

    clean, clean_errors = parse_output(
        ProposerOutput(
            schemes=[scheme("Clean", [element(setback_m=16, crest_m_aod=22.3)])]
        ),
        site=site,
        round_number=1,
        strategist=0,
        n=1,
    )
    assert clean_errors == []
    assert clean[0].bank_elements[0].setback_m == 16


def test_normalise_proposer_text_trims_only_excess_elements():
    raw_elements = [
        element(from_ch_m=float(i), to_ch_m=float(i) + 10).model_dump()
        for i in range(7)
    ]
    raw = json.dumps(
        {
            "schemes": [
                {
                    "label": "Many",
                    "elements": raw_elements,
                    "rationale": "Seven elements.",
                },
                {"label": "One", "elements": raw_elements[:1], "rationale": ""},
            ]
        }
    )
    with pytest.raises(ValidationError):
        ProposerOutput.model_validate_json(raw)

    normalised = normalise_proposer_text(raw)
    parsed = ProposerOutput.model_validate_json(normalised)
    assert len(parsed.schemes) == 2
    assert len(parsed.schemes[0].elements) == 6
    assert len(parsed.schemes[1].elements) == 1
    assert parsed.schemes[0].label == "Many"
    assert normalise_proposer_text("not json") == "not json"
    assert normalise_proposer_text('{"schemes": []}') == '{"schemes": []}'


def test_requested_count_is_validated_without_changing_contract():
    site = load("tiny")
    fewer, fewer_errors = parse_output(
        output(2), site=site, round_number=1, strategist=0, n=4
    )
    assert [s.scheme_id for s in fewer] == ["r01-s0-0", "r01-s0-1"]
    assert fewer_errors == ["expected 4 schemes, got 2"]

    more, more_errors = parse_output(
        output(7), site=site, round_number=1, strategist=0, n=4
    )
    assert [s.scheme_id for s in more] == [
        "r01-s0-0",
        "r01-s0-1",
        "r01-s0-2",
        "r01-s0-3",
    ]
    assert more_errors == ["expected 4 schemes, got 7; dropped 3"]

    exact, exact_errors = parse_output(
        output(4), site=site, round_number=1, strategist=0, n=4
    )
    assert len(exact) == 4 and exact_errors == []

    # The shared contract still permits 1-8; the requested count is a parser check.
    assert len(output(1).schemes) == 1
    assert len(output(8).schemes) == 8
    with pytest.raises(ValidationError):
        ProposerOutput(schemes=[])
    with pytest.raises(ValidationError):
        output(9)


def test_parse_handles_missing_or_wrong_parsed_output():
    site = load("tiny")
    assert parse(llm_result(None), site=site, round_number=1, strategist=0, n=4) == (
        [],
        [],
    )
    failed_call = LlmCall(
        provider="fireworks",
        model_requested="requested-model",
        model_served="served-model",
        latency_s=1.0,
        tokens_in=0,
        tokens_out=0,
        cost_usd=0.0,
        ok=False,
        error="missing usage metadata",
    )
    failed_with_parsed = LlmResult(parsed=output(4), raw_text="", call=failed_call)
    assert parse(failed_with_parsed, site=site, round_number=1, strategist=0, n=4) == (
        [],
        [],
    )
    schemes, errors = parse(
        llm_result(Brief(site_id="tiny", event_id="synth", budget_gbp=1)),
        site=site,
        round_number=1,
        strategist=0,
        n=4,
    )
    assert schemes == [] and errors == ["expected ProposerOutput, got Brief"]

    parsed, parse_errors = parse(
        llm_result(output(4)),
        site=site,
        round_number=2,
        strategist=3,
        n=4,
    )
    assert len(parsed) == 4 and parse_errors == []
    assert parsed[0].origin.model == "served-model"
    assert parsed[0].scheme_id == "r02-s3-0"


def test_canonical_key_and_dedupe():
    first = BankElement(
        kind="wall",
        bank="left",
        setback_m=0,
        from_ch_m=0.0,
        to_ch_m=100.0,
        crest_m_aod=20.0,
    )
    second = BankElement(
        kind="embankment",
        bank="right",
        setback_m=16,
        from_ch_m=100.0,
        to_ch_m=200.0,
        crest_m_aod=21.0,
    )
    a = bank_scheme("r01-s0-0", [first, second])
    b = bank_scheme("r01-s0-1", [second, first])
    assert canonical_key(a) == canonical_key(b)
    key_doc = json.loads(canonical_key(a))
    assert isinstance(key_doc, list) and all(isinstance(item, dict) for item in key_doc)
    assert [item["kind"] for item in key_doc] == ["wall", "embankment"]
    changed = bank_scheme(
        "r01-s0-2", [first, second.model_copy(update={"crest_m_aod": 21.1})]
    )
    assert canonical_key(changed) != canonical_key(a)

    key = canonical_key(a)
    unique, duplicates = dedupe(
        [b, changed, bank_scheme("r01-s0-3", [first, second])],
        evaluated={key: "r00-s0-0"},
    )
    assert [s.scheme_id for s in unique] == ["r01-s0-2"]
    assert [(d.scheme.scheme_id, d.original_id) for d in duplicates] == [
        ("r01-s0-1", "r00-s0-0"),
        ("r01-s0-3", "r00-s0-0"),
    ]

    unique_batch, duplicates_batch = dedupe([a, b])
    assert [s.scheme_id for s in unique_batch] == ["r01-s0-0"]
    assert [(d.scheme.scheme_id, d.original_id) for d in duplicates_batch] == [
        ("r01-s0-1", "r01-s0-0")
    ]
    assert duplicate_diagnostic("r00-s0-0") == Diagnostic(
        code="duplicate",
        severity="info",
        source="session",
        message="Duplicate of r00-s0-0",
    )


def _chunk(
    choices: list[dict], *, model: str = "served-model", usage: dict | None = None
) -> dict:
    body = {
        "id": "test",
        "created": 0,
        "model": model,
        "choices": choices,
    }
    if usage is not None:
        body["usage"] = usage
    return body


def _sse_chunks(chunks: list[dict]) -> str:
    return (
        "".join("data: " + json.dumps(chunk) + "\n\n" for chunk in chunks)
        + "data: [DONE]\n\n"
    )


def _sse(payload: dict, *, model: str = "served-model") -> str:
    content = json.dumps(payload, separators=(",", ":"))
    return _sse_chunks(
        [
            _chunk(
                [
                    {
                        "index": 0,
                        "delta": {"role": "assistant", "content": content},
                        "finish_reason": None,
                    }
                ],
                model=model,
            ),
            _chunk([{"index": 0, "delta": {}, "finish_reason": "stop"}], model=model),
            _chunk(
                [],
                model="",
                usage={"prompt_tokens": 100, "completion_tokens": 50},
            ),
        ]
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("provider", ["nexus", "fireworks"])
async def test_complete_json_and_parser_handle_seven_elements_end_to_end(
    tmp_path, monkeypatch, provider
):
    settings = Settings(
        _env_file=None,
        fireworks_api_key="test-fireworks-key",
        nexus_api_key="test-nexus-key",
        data_dir=tmp_path,
        max_session_usd=1.50,
        daily_usd=15.0,
    )
    monkeypatch.setattr(clients, "get_settings", lambda: settings)
    model = settings.standard_model if provider == "fireworks" else "auto"

    element_dict = element().model_dump()
    payload = {
        "schemes": [
            {
                "label": "Seven elements",
                "elements": [element_dict] * 7,
                "rationale": "Seven elements should be trimmed to six.",
            },
            *[
                {
                    "label": f"Scheme {i}",
                    "elements": [element_dict],
                    "rationale": "",
                }
                for i in range(1, 4)
            ],
        ]
    }
    requests: list[dict] = []

    def handler(request):
        requests.append(json.loads(request.content))
        return httpx2.Response(
            200,
            headers={"content-type": "text/event-stream"},
            text=_sse(payload),
        )

    def factory(api_key: str) -> openai.AsyncOpenAI:
        return openai.AsyncOpenAI(
            base_url=clients.FIREWORKS_BASE_URL,
            api_key=api_key,
            max_retries=0,
            http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(handler)),
        )

    monkeypatch.setattr(clients, "_make_openai_client", factory)
    site = load("tiny")

    # Strict validation is preserved: without the narrow normaliser the raw
    # seven-element response is not accepted, and parse never recovers it.
    strict = await complete_json(
        provider, model, "system", "user", ProposerOutput, session_id="p1-d3-strict"
    )
    assert strict.parsed is None and not strict.call.ok
    assert "too_long" in (strict.call.error or "")
    assert parse(strict, site=site, round_number=1, strategist=0, n=4) == ([], [])

    # Through the real validation path, the narrow normaliser runs before strict
    # ProposerOutput validation and the call succeeds with 4 parsed schemes.
    result = await complete_json(
        provider,
        model,
        "system",
        "user",
        ProposerOutput,
        session_id="p1-d3-normalised",
        normalise=normalise_proposer_text,
    )
    assert result.call.ok and isinstance(result.parsed, ProposerOutput)
    assert len(result.parsed.schemes) == 4
    assert len(result.parsed.schemes[0].elements) == 6
    assert len(json.loads(result.raw_text)["schemes"][0]["elements"]) == 7
    schemes, errors = parse(result, site=site, round_number=1, strategist=0, n=4)
    assert len(schemes) == 4
    assert len(schemes[0].bank_elements) == 6
    assert errors == ["r01-s0-0: dropped 1 elements beyond 6"]
    if provider == "nexus":
        assert all("response_format" not in body for body in requests)
    else:
        assert requests[0]["response_format"]["type"] == "json_schema"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("case", "provider", "expected_error"),
    [
        ("nexus_refusal", "nexus", "provider refusal"),
        ("nexus_length", "nexus", "output truncated (finish_reason=length)"),
        ("nexus_missing_model", "nexus", "missing served model"),
        ("fireworks_missing_usage", "fireworks", "missing usage metadata"),
    ],
)
async def test_failed_calls_never_recover_schemes(
    tmp_path, monkeypatch, case, provider, expected_error
):
    settings = Settings(
        _env_file=None,
        fireworks_api_key="test-fireworks-key",
        nexus_api_key="test-nexus-key",
        data_dir=tmp_path,
        max_session_usd=1.50,
        daily_usd=15.0,
    )
    monkeypatch.setattr(clients, "get_settings", lambda: settings)
    model = settings.standard_model if provider == "fireworks" else "auto"

    element_dict = element().model_dump()
    payload = {
        "schemes": [
            {
                "label": f"Scheme {i}",
                "elements": [element_dict],
                "rationale": "",
            }
            for i in range(4)
        ]
    }
    content = json.dumps(payload, separators=(",", ":"))
    if case == "nexus_refusal":
        chunks = [
            _chunk(
                [
                    {
                        "index": 0,
                        "delta": {
                            "role": "assistant",
                            "content": content,
                            "refusal": "blocked",
                        },
                        "finish_reason": None,
                    }
                ]
            ),
            _chunk([{"index": 0, "delta": {}, "finish_reason": "refusal"}]),
        ]
    elif case == "nexus_length":
        chunks = [
            _chunk(
                [
                    {
                        "index": 0,
                        "delta": {"role": "assistant", "content": content},
                        "finish_reason": None,
                    }
                ]
            ),
            _chunk([{"index": 0, "delta": {}, "finish_reason": "length"}]),
        ]
    elif case == "nexus_missing_model":
        chunks = [
            _chunk(
                [
                    {
                        "index": 0,
                        "delta": {"role": "assistant", "content": content},
                        "finish_reason": None,
                    }
                ],
                model="",
            ),
            _chunk([{"index": 0, "delta": {}, "finish_reason": "stop"}], model=""),
        ]
    else:  # fireworks_missing_usage
        chunks = [
            _chunk(
                [
                    {
                        "index": 0,
                        "delta": {"role": "assistant", "content": content},
                        "finish_reason": None,
                    }
                ]
            ),
            _chunk([{"index": 0, "delta": {}, "finish_reason": "stop"}]),
        ]

    def handler(_request):
        return httpx2.Response(
            200,
            headers={"content-type": "text/event-stream"},
            text=_sse_chunks(chunks),
        )

    def factory(api_key: str) -> openai.AsyncOpenAI:
        return openai.AsyncOpenAI(
            base_url=clients.FIREWORKS_BASE_URL,
            api_key=api_key,
            max_retries=0,
            http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(handler)),
        )

    monkeypatch.setattr(clients, "_make_openai_client", factory)
    result = await complete_json(
        provider,
        model,
        "system",
        "user",
        ProposerOutput,
        session_id=f"p1-d3-{case}",
        normalise=normalise_proposer_text,
    )
    assert not result.call.ok
    assert result.parsed is None
    assert result.call.error is not None and expected_error in result.call.error
    assert parse(result, site=load("tiny"), round_number=1, strategist=0, n=4) == (
        [],
        [],
    )


@pytest.mark.llm
def test_live_bewdley_call_returns_four_parsed_schemes():
    """One real proposer call on Bewdley (run with -m llm and a provider key)."""
    import os

    if os.environ.get("NEXUS_API_KEY"):
        provider, model = "nexus", "auto"
    elif os.environ.get("FIREWORKS_API_KEY"):
        provider, model = "fireworks", get_settings().proposer_model
    else:
        pytest.skip("no NEXUS_API_KEY or FIREWORKS_API_KEY")

    site = load("bewdley")
    event = site.events["oct1998"]
    base = baseline_state(site, simulate(site, event, "screen"))
    brief = Brief(
        site_id="bewdley",
        event_id="oct1998",
        budget_gbp=15_000_000,
        priority_areas=["beales_corner", "severnside_north", "severnside_south"],
    )
    prompt = build_prompt(
        site=site,
        event=event,
        base=base,
        brief=brief,
        round_number=1,
        strategist=0,
        n=4,
    )
    result = asyncio.run(
        complete_json(
            provider,
            model,
            prompt.system,
            prompt.user,
            ProposerOutput,
            max_tokens=max_tokens_for(4),
            temperature=TEMPERATURE,
            seed=seed_for(0, 1, 0),
            session_id="p1-d3-live",
            normalise=normalise_proposer_text,
        )
    )
    assert result.call.ok and result.parsed is not None
    assert isinstance(result.parsed, ProposerOutput)
    assert len(result.parsed.schemes) == 4
    schemes, errors = parse(
        result,
        site=site,
        round_number=1,
        strategist=0,
        n=4,
    )
    assert len(schemes) == 4
    assert not any("expected 4 schemes" in error for error in errors)
    assert all(scheme.origin.model == result.call.model_served for scheme in schemes)
    print(f"live prompt tokens_in={result.call.tokens_in}")
