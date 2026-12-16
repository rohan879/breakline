"""Offline checks for the P0-D2 request and measurement contracts."""

import json
from contextlib import nullcontext
from types import SimpleNamespace as NS

import httpx
import openai
import pytest

from breakline.config import Settings
from scripts import smoke_llm as smoke


def proposal_json(count=4):
    element = {
        "kind": "wall",
        "bank": "left",
        "setback_m": 2,
        "from_ch_m": 0,
        "to_ch_m": 10,
        "crest_m_aod": 5,
    }
    return json.dumps(
        {
            "schemes": [
                {"label": f"Test {i}", "elements": [element], "rationale": "test"}
                for i in range(count)
            ]
        }
    )


def fireworks_client(key, handler):
    return openai.OpenAI(
        base_url="https://api.fireworks.ai/inference/v1",
        api_key=key,
        max_retries=0,
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )


def chunk(choices, *, model="actually-served", usage=None):
    return (
        "data: "
        + json.dumps(
            {
                "id": "test",
                "created": 0,
                "model": model,
                "choices": choices,
                "usage": usage,
            }
        )
        + "\n\n"
    )


def choice(delta, reason=None):
    return {"index": 0, "delta": delta, "finish_reason": reason}


def test_fireworks_schema_wire_request_and_measurements():
    def handler(request):
        body = json.loads(request.content)
        assert body["model"] == "requested"
        assert body["reasoning_effort"] == "none"
        assert body["stream"] is True
        assert body["stream_options"] == {"include_usage": True}
        schema = body["response_format"]["json_schema"]
        assert body["response_format"]["type"] == "json_schema"
        assert schema["name"] == "ProposerOutput"
        assert schema["strict"] is True
        assert schema["schema"]["properties"]["schemes"]["maxItems"] == 8
        for message in body["messages"]:
            assert "Respond only with JSON matching the schema" in message["content"]
        user = body["messages"][1]["content"]
        brief = '{"site_id": "tiny", "event_id": "synth", "budget_gbp": 2000000, "priority_areas": ["east"]}'
        assert brief in user
        assert "exactly 4" in user
        assert "unverified" in user
        data = proposal_json()
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            text=(
                chunk([choice({"role": "assistant", "content": ""})])
                + chunk([choice({"content": data[:40]})])
                + chunk([choice({"content": data[40:]})])
                + chunk([choice({}, "stop")])
                + chunk([], model="", usage={"completion_tokens": 201})
                + "data: [DONE]\n\n"
            ),
        )

    with fireworks_client("test-key", handler) as client:
        result = smoke.call_openai(
            client,
            "requested",
            structured=True,
            no_reasoning=True,
            clock=iter([10.0, 10.25, 11.25]).__next__,
        )
    assert result.ok
    assert result.scheme_count == 4
    assert result.served_model == "actually-served"
    assert result.finish_reason == "stop"
    assert result.ttft_s == 0.25
    assert result.latency_s == 1.25
    assert result.output_tokens == 201
    assert result.tokens_per_s == 200.0


@pytest.mark.parametrize(
    ("contents", "finish", "expected"),
    [
        ("not JSON", "stop", "invalid_json_or_schema"),
        (proposal_json(3), "stop", "wrong_scheme_count"),
        (proposal_json(), "length", "incomplete"),
        ("", None, "missing_finish_reason"),
        ("", "stop", "no_text"),
    ],
)
def test_rejected_streams_do_not_invent_usage(contents, finish, expected):
    def handler(_request):
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            text=chunk([choice({"content": contents}, finish)]) + "data: [DONE]\n\n",
        )

    with fireworks_client("test-key", handler) as client:
        result = smoke.call_openai(
            client, "requested", structured=False, no_reasoning=False
        )
    assert not result.ok
    assert result.parse_status == expected
    assert result.output_tokens is None
    assert result.tokens_per_s is None
    if not contents:
        assert result.ttft_s is None


def test_nexus_runs_all_three_calls_when_schema_is_rejected(monkeypatch, capsys):
    requests = []
    key = "test-nexus-secret"

    def handler(request):
        assert request.headers["authorization"] == f"Bearer {key}"
        body = json.loads(request.content)
        requests.append(body)
        assert "reasoning_effort" not in body
        if len(requests) != 1:
            return httpx.Response(400 if len(requests) == 2 else 403, text=key)
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            text=chunk([choice({"content": proposal_json()}, "stop")])
            + "data: [DONE]\n\n",
        )

    monkeypatch.setattr(
        smoke, "openai_client", lambda token: fireworks_client(token, handler)
    )
    assert (
        smoke.main(["nexus"], settings=Settings(_env_file=None, nexus_api_key=key)) == 1
    )
    assert [body["model"] for body in requests] == [
        "auto",
        "auto",
        "accounts/fireworks/models/deepseek-v4p1-flash-1214",
    ]
    assert ["response_format" in body for body in requests] == [False, True, False]
    assert requests[0]["messages"] == requests[1]["messages"]
    out = capsys.readouterr().out
    assert "HTTP 400" in out and "HTTP 403" in out
    assert key not in out


def test_bench_default_count_and_reports_failed_sample(monkeypatch, capsys):
    calls = []

    def handler(request):
        body = json.loads(request.content)
        calls.append(body)
        assert body["model"] == "benchmark-model"
        assert "exactly 6 elements" in body["messages"][1]["content"]
        if len(calls) == 3:
            return httpx.Response(429, text="not shown")
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            text=chunk([choice({"content": proposal_json()}, "stop")])
            + chunk([], usage={"completion_tokens": 2000})
            + "data: [DONE]\n\n",
        )

    monkeypatch.setattr(
        smoke, "openai_client", lambda token: fireworks_client(token, handler)
    )
    assert (
        smoke.main(
            ["bench", "benchmark-model"],
            settings=Settings(_env_file=None, fireworks_api_key="test-key"),
        )
        == 1
    )
    assert len(calls) == 10
    out = capsys.readouterr().out
    assert "9/10 valid" in out and "HTTP 429" in out and "2000" in out


def test_anthropic_request_and_first_text_delta():
    def stream(**kwargs):
        assert kwargs["model"] == "claude-opus-5-5"
        assert kwargs["output_config"]["effort"] == "low"
        assert kwargs["output_config"]["format"]["type"] == "json_schema"
        assert kwargs["max_tokens"] == 7000
        assert kwargs["betas"] == ["server-side-fallback-2026-07-01"]
        assert kwargs["fallbacks"] == "default"
        assert not ({"temperature", "top_p", "seed", "thinking"} & kwargs.keys())
        return nullcontext(response)

    class Response:
        def __iter__(self):
            yield NS(type="content_block_delta", delta=NS(type="thinking_delta"))
            yield NS(
                type="content_block_delta",
                delta=NS(type="text_delta", text=proposal_json()),
            )

        def get_final_message(self):
            return NS(
                model="served-claude",
                stop_reason="end_turn",
                usage=NS(output_tokens=101),
            )

    response = Response()
    client = NS(beta=NS(messages=NS(stream=stream)))
    result = smoke.call_anthropic(client, clock=iter([0.0, 1.5, 2.0]).__next__)
    assert result.ok
    assert result.finish_reason == "end_turn"
    assert result.served_model == "served-claude"
    assert result.ttft_s == 1.5
    assert result.tokens_per_s == 200.0


def test_missing_key_never_opens_client(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("NEXUS_API_KEY", raising=False)
    monkeypatch.setattr(
        smoke, "openai_client", lambda _key: pytest.fail("opened client")
    )
    assert smoke.main(["nexus"]) == 2
    assert "NEXUS_API_KEY" in capsys.readouterr().err


def test_schema_loads_dotenv_and_redacts_provider_metadata(
    tmp_path, monkeypatch, capsys
):
    key = "private-test-value"
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("FIREWORKS_API_KEY", raising=False)
    (tmp_path / ".env").write_text(f"FIREWORKS_API_KEY={key}\n", encoding="utf-8")

    def handler(request):
        assert request.headers["authorization"] == f"Bearer {key}"
        assert json.loads(request.content)["model"] == "router-name"
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            text=chunk([choice({"content": proposal_json()}, "stop")], model=key)
            + "data: [DONE]\n\n",
        )

    monkeypatch.setattr(
        smoke, "openai_client", lambda token: fireworks_client(token, handler)
    )
    assert smoke.main(["schema", "router-name"]) == 0
    out = capsys.readouterr().out
    assert "parse=valid; schemes=4; served_model=[redacted]" in out
    assert key not in out


def test_timeout_during_stream_does_not_treat_partial_json_as_success():
    class InterruptedBody(httpx.SyncByteStream):
        def __iter__(self):
            yield chunk([choice({"content": proposal_json()})]).encode()
            raise httpx.ReadTimeout("unprinted provider detail")

    def handler(_request):
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            stream=InterruptedBody(),
        )

    with fireworks_client("test-key", handler) as client:
        result = smoke.call_openai(
            client, "requested", structured=False, no_reasoning=False
        )
    assert not result.ok
    assert result.parse_status == "timeout"
    assert result.ttft_s is not None
    assert result.output_tokens is None


def test_bench_prompt_only_does_not_retry_and_honours_n(monkeypatch, capsys):
    requests = []

    def handler(request):
        requests.append(json.loads(request.content))
        return httpx.Response(404, text="not reported")

    monkeypatch.setattr(
        smoke, "openai_client", lambda token: fireworks_client(token, handler)
    )
    assert (
        smoke.main(
            ["bench", "missing-model", "--n", "2", "--prompt-only"],
            settings=Settings(_env_file=None, fireworks_api_key="test-key"),
        )
        == 1
    )
    assert len(requests) == 2
    assert all("response_format" not in body for body in requests)
    assert all(body["reasoning_effort"] == "none" for body in requests)
    assert "0/2 valid" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("stop_reason", "expected"), [("refusal", "refused"), ("max_tokens", "incomplete")]
)
def test_anthropic_refusal_and_truncation_override_valid_json(stop_reason, expected):
    class Response:
        def __iter__(self):
            yield NS(
                type="content_block_delta",
                delta=NS(type="text_delta", text=proposal_json()),
            )

        def get_final_message(self):
            return NS(
                model="served-claude",
                stop_reason=stop_reason,
                usage=NS(output_tokens=90),
            )

    client = NS(beta=NS(messages=NS(stream=lambda **kwargs: nullcontext(Response()))))
    assert smoke.call_anthropic(client).parse_status == expected
