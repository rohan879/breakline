"""Tests for the LLM client layer (AI §2).

Offline tests use httpx mock transports. The live tests are marked ``llm`` and
make one small real call per provider; they are excluded by default.
"""

from __future__ import annotations

import asyncio
import itertools
import json
import threading
from collections.abc import Callable

import anthropic
import httpx2
import openai
import pytest
from pydantic import BaseModel, ConfigDict

from breakline.ai import budget, clients, pricing
from breakline.config import Settings

ULTRAFAST_1214 = "accounts/fireworks/routers/deepseek-v4p1-flash-1214-ultrafast"
ULTRAFAST_1017 = "accounts/fireworks/routers/deepseek-v4p1-flash-1017-ultrafast"
STANDARD_1214 = "accounts/fireworks/models/deepseek-v4p1-flash-1214"
CLAUDE_OPUS = "claude-opus-5-5"
JSON_ONLY = "Respond only with JSON matching the schema."


class Ping(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ok: bool


PING_JSON = '{"ok": true}'


def make_settings(tmp_path, **overrides) -> Settings:
    values = dict(
        fireworks_api_key="test-fireworks-key",
        anthropic_api_key="test-anthropic-key",
        nexus_api_key="test-nexus-key",
        data_dir=tmp_path,
        max_session_usd=1.50,
        daily_usd=15.0,
    )
    values.update(overrides)
    return Settings(_env_file=None, **values)


def patch_openai(monkeypatch, handler) -> None:
    def factory(api_key: str) -> openai.AsyncOpenAI:
        return openai.AsyncOpenAI(
            base_url=clients.FIREWORKS_BASE_URL,
            api_key=api_key,
            max_retries=0,
            http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(handler)),
        )

    monkeypatch.setattr(clients, "_make_openai_client", factory)


def patch_anthropic(monkeypatch, handler) -> None:
    def factory(api_key: str) -> anthropic.AsyncAnthropic:
        return anthropic.AsyncAnthropic(
            api_key=api_key,
            max_retries=0,
            http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(handler)),
        )

    monkeypatch.setattr(clients, "_make_anthropic_client", factory)


def openai_chunk(*, model="served", choices=None, usage=None) -> str:
    payload = {
        "id": "cmpl-test",
        "created": 0,
        "model": model,
        "choices": choices or [],
    }
    if usage is not None:
        payload["usage"] = usage
    return "data: " + json.dumps(payload) + "\n\n"


def openai_choice(delta=None, finish=None) -> dict:
    return {"index": 0, "delta": delta or {}, "finish_reason": finish}


def openai_stream(
    text: str,
    *,
    finish: str | None = "stop",
    model: str = "served",
    usage: dict | None = None,
) -> str:
    parts = []
    if text:
        half = max(1, len(text) // 2)
        parts.append(
            openai_chunk(
                model=model,
                choices=[openai_choice({"role": "assistant", "content": ""})],
            )
        )
        parts.append(
            openai_chunk(model=model, choices=[openai_choice({"content": text[:half]})])
        )
        parts.append(
            openai_chunk(model=model, choices=[openai_choice({"content": text[half:]})])
        )
    parts.append(openai_chunk(model=model, choices=[openai_choice({}, finish)]))
    if usage is not None:
        # Usage arrives in the final chunk, with no choices and no model.
        parts.append(openai_chunk(model="", choices=[], usage=usage))
    parts.append("data: [DONE]\n\n")
    return "".join(parts)


def anthropic_stream(
    text: str,
    *,
    stop_reason: str = "end_turn",
    model: str = "claude-served",
    input_tokens: int = 100,
    cached_tokens: int = 0,
    output_tokens: int = 10,
) -> str:
    events = [
        {
            "type": "message_start",
            "message": {
                "id": "msg_test",
                "type": "message",
                "role": "assistant",
                "model": model,
                "content": [],
                "stop_reason": None,
                "stop_sequence": None,
                "usage": {
                    "input_tokens": input_tokens,
                    "cache_read_input_tokens": cached_tokens,
                    "output_tokens": 1 if output_tokens else 0,
                },
            },
        },
        {
            "type": "content_block_start",
            "index": 0,
            "content_block": {"type": "text", "text": ""},
        },
    ]
    if text:
        half = max(1, len(text) // 2)
        events.append(
            {
                "type": "content_block_delta",
                "index": 0,
                "delta": {"type": "text_delta", "text": text[:half]},
            }
        )
        events.append(
            {
                "type": "content_block_delta",
                "index": 0,
                "delta": {"type": "text_delta", "text": text[half:]},
            }
        )
    events.extend(
        [
            {"type": "content_block_stop", "index": 0},
            {
                "type": "message_delta",
                "delta": {"stop_reason": stop_reason, "stop_sequence": None},
                "usage": {"output_tokens": output_tokens},
            },
            {"type": "message_stop"},
        ]
    )
    return "".join(
        f"event: {event['type']}\ndata: {json.dumps(event)}\n\n" for event in events
    )


def fake_clock(values: list[float]) -> Callable[[], float]:
    return iter(values).__next__


def counting_clock() -> Callable[[], float]:
    counter = itertools.count(0.0, 1.0)
    return lambda: next(counter)


@pytest.mark.asyncio
async def test_fireworks_request_and_stream_measurements(tmp_path, monkeypatch) -> None:
    settings = make_settings(tmp_path)
    monkeypatch.setattr(clients, "get_settings", lambda: settings)
    seen: dict = {}

    def handler(request):
        body = json.loads(request.content)
        seen["headers"] = request.headers
        seen["body"] = body
        return httpx2.Response(
            200,
            headers={"content-type": "text/event-stream"},
            text=openai_stream(
                PING_JSON,
                model="served-1214",
                usage={
                    "prompt_tokens": 100,
                    "completion_tokens": 10,
                    "prompt_tokens_details": {"cached_tokens": 40},
                },
            ),
        )

    patch_openai(monkeypatch, handler)
    monkeypatch.setattr(clients, "_now", fake_clock([10.0, 10.25, 11.25]))

    result = await clients.complete_json(
        "fireworks",
        ULTRAFAST_1214,
        JSON_ONLY + " system",
        JSON_ONLY + " user",
        Ping,
        max_tokens=3000,
        temperature=0.8,
        session_id="sess-1",
    )

    body = seen["body"]
    assert body["model"] == ULTRAFAST_1214
    assert body["messages"] == [
        {"role": "system", "content": JSON_ONLY + " system"},
        {"role": "user", "content": JSON_ONLY + " user"},
    ]
    assert body["max_tokens"] == 3000
    assert body["temperature"] == 0.8
    assert "seed" not in body
    assert body["stream"] is True
    assert body["stream_options"] == {"include_usage": True}
    assert body["reasoning_effort"] == "none"
    schema = body["response_format"]["json_schema"]
    assert body["response_format"]["type"] == "json_schema"
    assert schema["name"] == "Ping"
    assert schema["strict"] is True
    assert schema["schema"] == Ping.model_json_schema()
    assert seen["headers"]["x-session-affinity"] == "sess-1"

    assert isinstance(result.parsed, Ping)
    assert result.parsed.ok is True
    assert result.raw_text == PING_JSON
    call = result.call
    assert call.provider == "fireworks"
    assert call.model_requested == ULTRAFAST_1214
    assert call.model_served == "served-1214"
    assert call.ok is True
    assert call.error is None
    assert call.ttft_s == pytest.approx(0.25)
    assert call.latency_s == pytest.approx(1.25)
    assert call.tokens_in == 100
    assert call.tokens_cached == 40
    assert call.tokens_out == 10
    # (60 uncached x 0.375 + 40 cached x 0.0075 + 10 out x 1.50) / 1M
    assert call.cost_usd == pytest.approx(0.0000378)


@pytest.mark.asyncio
async def test_fireworks_passes_seed_when_given(tmp_path, monkeypatch) -> None:
    settings = make_settings(tmp_path)
    monkeypatch.setattr(clients, "get_settings", lambda: settings)
    bodies: list[dict] = []

    def handler(request):
        bodies.append(json.loads(request.content))
        return httpx2.Response(
            200,
            headers={"content-type": "text/event-stream"},
            text=openai_stream(PING_JSON),
        )

    patch_openai(monkeypatch, handler)
    monkeypatch.setattr(clients, "_now", counting_clock())

    await clients.complete_json(
        "fireworks", ULTRAFAST_1214, JSON_ONLY, JSON_ONLY, Ping, seed=7
    )
    assert bodies[0]["seed"] == 7


@pytest.mark.asyncio
async def test_fireworks_validation_failure_retries_once_with_error_appended(
    tmp_path, monkeypatch
) -> None:
    settings = make_settings(tmp_path)
    monkeypatch.setattr(clients, "get_settings", lambda: settings)
    bodies: list[dict] = []

    def handler(request):
        body = json.loads(request.content)
        bodies.append(body)
        text = "not json" if len(bodies) == 1 else PING_JSON
        return httpx2.Response(
            200,
            headers={"content-type": "text/event-stream"},
            text=openai_stream(
                text, usage={"prompt_tokens": 10, "completion_tokens": 5}
            ),
        )

    patch_openai(monkeypatch, handler)
    monkeypatch.setattr(clients, "_now", counting_clock())

    result = await clients.complete_json(
        "fireworks", ULTRAFAST_1214, JSON_ONLY, "original user", Ping
    )

    assert len(bodies) == 2
    assert bodies[1]["model"] == ULTRAFAST_1214
    retry_user = bodies[1]["messages"][1]["content"]
    assert retry_user.startswith("original user")
    assert "Your previous output failed validation:" in retry_user
    assert result.parsed == Ping(ok=True)
    assert result.call.ok is True


@pytest.mark.asyncio
async def test_fireworks_length_finish_retries_then_falls_back(
    tmp_path, monkeypatch
) -> None:
    settings = make_settings(
        tmp_path,
        proposer_model=ULTRAFAST_1214,
        proposer_fallbacks=f"{ULTRAFAST_1017},{STANDARD_1214}",
    )
    monkeypatch.setattr(clients, "get_settings", lambda: settings)
    models: list[str] = []

    def handler(request):
        body = json.loads(request.content)
        models.append(body["model"])
        if body["model"] == ULTRAFAST_1214:
            return httpx2.Response(
                200,
                headers={"content-type": "text/event-stream"},
                text=openai_stream(
                    '{"ok":',
                    finish="length",
                    usage={"prompt_tokens": 10, "completion_tokens": 5},
                ),
            )
        return httpx2.Response(
            200,
            headers={"content-type": "text/event-stream"},
            text=openai_stream(
                PING_JSON,
                usage={"prompt_tokens": 10, "completion_tokens": 5},
            ),
        )

    patch_openai(monkeypatch, handler)
    monkeypatch.setattr(clients, "_now", counting_clock())

    result = await clients.complete_json(
        "fireworks", ULTRAFAST_1214, JSON_ONLY, JSON_ONLY, Ping
    )

    assert models == [ULTRAFAST_1214, ULTRAFAST_1214, ULTRAFAST_1017]
    assert result.parsed == Ping(ok=True)
    assert result.call.model_requested == ULTRAFAST_1017
    assert result.call.ok is True


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [404, 503])
async def test_fireworks_404_or_503_moves_to_next_model(
    tmp_path, monkeypatch, status
) -> None:
    settings = make_settings(
        tmp_path,
        proposer_model=ULTRAFAST_1214,
        proposer_fallbacks=f"{ULTRAFAST_1017},{STANDARD_1214}",
    )
    monkeypatch.setattr(clients, "get_settings", lambda: settings)
    models: list[str] = []

    def handler(request):
        body = json.loads(request.content)
        models.append(body["model"])
        if len(models) == 1:
            return httpx2.Response(status, json={"error": {"message": "nope"}})
        return httpx2.Response(
            200,
            headers={"content-type": "text/event-stream"},
            text=openai_stream(
                PING_JSON,
                usage={"prompt_tokens": 10, "completion_tokens": 5},
            ),
        )

    patch_openai(monkeypatch, handler)
    monkeypatch.setattr(clients, "_now", counting_clock())

    result = await clients.complete_json(
        "fireworks", ULTRAFAST_1214, JSON_ONLY, JSON_ONLY, Ping
    )

    assert models == [ULTRAFAST_1214, ULTRAFAST_1017]
    assert result.call.ok is True
    assert result.call.model_requested == ULTRAFAST_1017


@pytest.mark.asyncio
async def test_fireworks_429_honours_retry_after(tmp_path, monkeypatch) -> None:
    settings = make_settings(tmp_path)
    monkeypatch.setattr(clients, "get_settings", lambda: settings)
    sleeps: list[float] = []
    models: list[str] = []

    async def fake_sleep(delay: float) -> None:
        sleeps.append(delay)

    def handler(request):
        body = json.loads(request.content)
        models.append(body["model"])
        if len(models) == 1:
            return httpx2.Response(
                429,
                headers={"retry-after": "1.5"},
                json={"error": {"message": "slow down"}},
            )
        return httpx2.Response(
            200,
            headers={"content-type": "text/event-stream"},
            text=openai_stream(
                PING_JSON,
                usage={"prompt_tokens": 10, "completion_tokens": 5},
            ),
        )

    patch_openai(monkeypatch, handler)
    monkeypatch.setattr(clients, "_sleep", fake_sleep)
    monkeypatch.setattr(clients, "_now", counting_clock())

    result = await clients.complete_json(
        "fireworks", ULTRAFAST_1214, JSON_ONLY, JSON_ONLY, Ping
    )

    assert sleeps == [1.5]
    assert models == [ULTRAFAST_1214, ULTRAFAST_1214]
    assert result.call.ok is True


@pytest.mark.asyncio
async def test_fireworks_429_backoff_then_next_model(tmp_path, monkeypatch) -> None:
    settings = make_settings(
        tmp_path,
        proposer_model=ULTRAFAST_1214,
        proposer_fallbacks=f"{ULTRAFAST_1017}",
    )
    monkeypatch.setattr(clients, "get_settings", lambda: settings)
    sleeps: list[float] = []
    models: list[str] = []

    async def fake_sleep(delay: float) -> None:
        sleeps.append(delay)

    def handler(request):
        body = json.loads(request.content)
        models.append(body["model"])
        if body["model"] == ULTRAFAST_1214:
            return httpx2.Response(429, json={"error": {"message": "slow down"}})
        return httpx2.Response(
            200,
            headers={"content-type": "text/event-stream"},
            text=openai_stream(
                PING_JSON,
                usage={"prompt_tokens": 10, "completion_tokens": 5},
            ),
        )

    patch_openai(monkeypatch, handler)
    monkeypatch.setattr(clients, "_sleep", fake_sleep)
    monkeypatch.setattr(clients.random, "uniform", lambda _a, _b: 1.0)
    monkeypatch.setattr(clients, "_now", counting_clock())

    result = await clients.complete_json(
        "fireworks", ULTRAFAST_1214, JSON_ONLY, JSON_ONLY, Ping
    )

    # At most 3 tries on the first model; base 0.5 s, doubling.
    assert models == [ULTRAFAST_1214, ULTRAFAST_1214, ULTRAFAST_1214, ULTRAFAST_1017]
    assert sleeps == [pytest.approx(0.5), pytest.approx(1.0)]
    assert result.call.ok is True


@pytest.mark.asyncio
async def test_fireworks_all_models_fail_returns_failed_call(
    tmp_path, monkeypatch
) -> None:
    settings = make_settings(
        tmp_path,
        proposer_model=ULTRAFAST_1214,
        proposer_fallbacks=f"{ULTRAFAST_1017}",
    )
    monkeypatch.setattr(clients, "get_settings", lambda: settings)
    models: list[str] = []

    def handler(request):
        models.append(json.loads(request.content)["model"])
        return httpx2.Response(404, json={"error": {"message": "missing"}})

    patch_openai(monkeypatch, handler)
    monkeypatch.setattr(clients, "_now", counting_clock())

    result = await clients.complete_json(
        "fireworks", ULTRAFAST_1214, JSON_ONLY, JSON_ONLY, Ping
    )

    assert models == [ULTRAFAST_1214, ULTRAFAST_1017]
    assert result.parsed is None
    assert result.raw_text == ""
    assert result.call.ok is False
    assert "404" in (result.call.error or "")
    assert result.call.tokens_in == 0
    assert result.call.tokens_out == 0
    assert result.call.cost_usd == 0.0


@pytest.mark.asyncio
async def test_fireworks_standard_model_has_no_proposer_fallbacks(
    tmp_path, monkeypatch
) -> None:
    settings = make_settings(
        tmp_path,
        proposer_model=ULTRAFAST_1214,
        proposer_fallbacks=f"{ULTRAFAST_1017}",
    )
    monkeypatch.setattr(clients, "get_settings", lambda: settings)
    models: list[str] = []

    def handler(request):
        models.append(json.loads(request.content)["model"])
        return httpx2.Response(404, json={"error": {"message": "missing"}})

    patch_openai(monkeypatch, handler)
    monkeypatch.setattr(clients, "_now", counting_clock())

    result = await clients.complete_json(
        "fireworks", STANDARD_1214, JSON_ONLY, JSON_ONLY, Ping
    )

    assert models == [STANDARD_1214]
    assert result.call.ok is False


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("provider", "env_name", "factory_name"),
    [
        ("fireworks", "FIREWORKS_API_KEY", "_make_openai_client"),
        ("anthropic", "ANTHROPIC_API_KEY", "_make_anthropic_client"),
        ("nexus", "NEXUS_API_KEY", "_make_openai_client"),
    ],
)
async def test_missing_key_raises_config_error(
    tmp_path, monkeypatch, provider, env_name, factory_name
) -> None:
    monkeypatch.delenv(env_name, raising=False)
    overrides = {env_name.lower(): None}
    settings = make_settings(tmp_path, **overrides)
    monkeypatch.setattr(clients, "get_settings", lambda: settings)
    monkeypatch.setattr(
        clients,
        factory_name,
        lambda _key: pytest.fail("client must not be opened without a key"),
    )

    with pytest.raises(clients.ConfigError, match=env_name):
        await clients.complete_json(
            provider,
            "auto" if provider == "nexus" else ULTRAFAST_1214,
            JSON_ONLY,
            JSON_ONLY,
            Ping,
        )


@pytest.mark.asyncio
async def test_budget_exceeded_blocks_the_http_call(tmp_path, monkeypatch) -> None:
    settings = make_settings(tmp_path, max_session_usd=0.000001)
    monkeypatch.setattr(clients, "get_settings", lambda: settings)
    patch_openai(monkeypatch, lambda _request: pytest.fail("paid call attempted"))
    monkeypatch.setattr(clients, "_now", counting_clock())

    with pytest.raises(budget.BudgetExceeded):
        await clients.complete_json(
            "fireworks",
            ULTRAFAST_1214,
            JSON_ONLY,
            JSON_ONLY,
            Ping,
            max_tokens=3000,
            session_id="sess-budget",
        )


@pytest.mark.asyncio
async def test_nexus_prompt_only_and_zero_cost(tmp_path, monkeypatch) -> None:
    settings = make_settings(tmp_path)
    monkeypatch.setattr(clients, "get_settings", lambda: settings)
    seen: dict = {}

    def handler(request):
        seen["headers"] = request.headers
        seen["body"] = json.loads(request.content)
        return httpx2.Response(
            200,
            headers={"content-type": "text/event-stream"},
            text=openai_stream(
                PING_JSON,
                model="deepseek-v4p1-flash-1214-ultrafast",
                usage={"prompt_tokens": 50, "completion_tokens": 5},
            ),
        )

    patch_openai(monkeypatch, handler)
    monkeypatch.setattr(clients, "_now", counting_clock())

    result = await clients.complete_json(
        "nexus",
        "auto",
        JSON_ONLY,
        JSON_ONLY,
        Ping,
        extra_headers={"x-anthropic-api-key": "test-anthropic-key"},
    )

    body = seen["body"]
    assert body["model"] == "auto"
    assert "response_format" not in body
    assert "reasoning_effort" not in body
    assert seen["headers"]["x-anthropic-api-key"] == "test-anthropic-key"
    assert result.parsed == Ping(ok=True)
    assert result.call.provider == "nexus"
    assert result.call.cost_usd == 0.0
    assert result.call.ok is True


@pytest.mark.asyncio
async def test_nexus_invalid_json_is_a_failure_without_paid_fallback(
    tmp_path, monkeypatch
) -> None:
    settings = make_settings(
        tmp_path,
        proposer_model=ULTRAFAST_1214,
        proposer_fallbacks=f"{ULTRAFAST_1017}",
    )
    monkeypatch.setattr(clients, "get_settings", lambda: settings)
    requests: list[dict] = []

    def handler(request):
        requests.append(json.loads(request.content))
        return httpx2.Response(
            200,
            headers={"content-type": "text/event-stream"},
            text=openai_stream(
                "not json", usage={"prompt_tokens": 5, "completion_tokens": 2}
            ),
        )

    patch_openai(monkeypatch, handler)
    monkeypatch.setattr(clients, "_now", counting_clock())

    result = await clients.complete_json("nexus", "auto", JSON_ONLY, JSON_ONLY, Ping)

    assert len(requests) == 1
    assert requests[0]["model"] == "auto"
    assert result.parsed is None
    assert result.call.ok is False
    assert result.call.cost_usd == 0.0


@pytest.mark.asyncio
async def test_anthropic_request_and_stream(tmp_path, monkeypatch) -> None:
    settings = make_settings(tmp_path)
    monkeypatch.setattr(clients, "get_settings", lambda: settings)
    seen: dict = {}

    def handler(request):
        seen["headers"] = request.headers
        seen["body"] = json.loads(request.content)
        return httpx2.Response(
            200,
            headers={"content-type": "text/event-stream"},
            text=anthropic_stream(
                PING_JSON,
                model="claude-served",
                input_tokens=100,
                cached_tokens=20,
                output_tokens=10,
            ),
        )

    patch_anthropic(monkeypatch, handler)
    monkeypatch.setattr(clients, "_now", fake_clock([0.0, 1.5, 2.0]))

    result = await clients.complete_json(
        "anthropic",
        CLAUDE_OPUS,
        JSON_ONLY + " system",
        JSON_ONLY + " user",
        Ping,
        max_tokens=3000,
        temperature=0.8,
        seed=3,
    )

    body = seen["body"]
    assert body["model"] == CLAUDE_OPUS
    assert body["system"] == JSON_ONLY + " system"
    assert body["messages"] == [{"role": "user", "content": JSON_ONLY + " user"}]
    assert body["max_tokens"] == 7000
    assert body["stream"] is True
    assert body["output_config"]["effort"] == "low"
    assert body["output_config"]["format"] == {
        "type": "json_schema",
        "schema": anthropic.transform_schema(Ping),
    }
    assert body["fallbacks"] == "default"
    assert not ({"temperature", "top_p", "seed"} & body.keys())
    assert "server-side-fallback-2026-07-01" in seen["headers"]["anthropic-beta"]

    assert result.parsed == Ping(ok=True)
    assert result.raw_text == PING_JSON
    call = result.call
    assert call.provider == "anthropic"
    assert call.model_requested == CLAUDE_OPUS
    assert call.model_served == "claude-served"
    assert call.ok is True
    assert call.ttft_s == pytest.approx(1.5)
    assert call.latency_s == pytest.approx(2.0)
    assert call.tokens_in == 120
    assert call.tokens_cached == 20
    assert call.tokens_out == 10
    # (100 uncached x $4 + 20 cached x $0.20 + 10 out x $20) / 1M
    assert call.cost_usd == pytest.approx(0.000604)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("stop_reason", "expected_error"),
    [("refusal", "refusal"), ("max_tokens", "truncated")],
)
async def test_anthropic_refusal_and_truncation_are_failures(
    tmp_path, monkeypatch, stop_reason, expected_error
) -> None:
    settings = make_settings(tmp_path)
    monkeypatch.setattr(clients, "get_settings", lambda: settings)
    requests: list[dict] = []

    def handler(request):
        requests.append(json.loads(request.content))
        return httpx2.Response(
            200,
            headers={"content-type": "text/event-stream"},
            text=anthropic_stream(PING_JSON, stop_reason=stop_reason),
        )

    patch_anthropic(monkeypatch, handler)
    monkeypatch.setattr(clients, "_now", counting_clock())

    result = await clients.complete_json(
        "anthropic", CLAUDE_OPUS, JSON_ONLY, JSON_ONLY, Ping
    )

    assert len(requests) == 1
    assert result.parsed is None
    assert result.call.ok is False
    assert expected_error in (result.call.error or "")


@pytest.mark.asyncio
async def test_anthropic_invalid_json_is_a_failure(tmp_path, monkeypatch) -> None:
    settings = make_settings(tmp_path)
    monkeypatch.setattr(clients, "get_settings", lambda: settings)

    def handler(_request):
        return httpx2.Response(
            200,
            headers={"content-type": "text/event-stream"},
            text=anthropic_stream("not json"),
        )

    patch_anthropic(monkeypatch, handler)
    monkeypatch.setattr(clients, "_now", counting_clock())

    result = await clients.complete_json(
        "anthropic", CLAUDE_OPUS, JSON_ONLY, JSON_ONLY, Ping
    )

    assert result.parsed is None
    assert result.call.ok is False


@pytest.mark.asyncio
async def test_anthropic_http_error_is_a_failed_call(tmp_path, monkeypatch) -> None:
    settings = make_settings(tmp_path)
    monkeypatch.setattr(clients, "get_settings", lambda: settings)

    def handler(_request):
        return httpx2.Response(503, json={"error": {"message": "unavailable"}})

    patch_anthropic(monkeypatch, handler)
    monkeypatch.setattr(clients, "_now", counting_clock())

    result = await clients.complete_json(
        "anthropic", CLAUDE_OPUS, JSON_ONLY, JSON_ONLY, Ping
    )

    assert result.parsed is None
    assert result.call.ok is False
    assert "503" in (result.call.error or "")


@pytest.fixture(autouse=True)
def _reset_guard_cache():
    budget.reset_guards()
    yield
    budget.reset_guards()


@pytest.mark.asyncio
async def test_concurrent_fireworks_requests_cannot_exceed_session_cap(
    tmp_path, monkeypatch
) -> None:
    settings = make_settings(tmp_path, max_session_usd=0.002, daily_usd=0.002)
    monkeypatch.setattr(clients, "get_settings", lambda: settings)
    requests: list[str] = []

    async def handler(request):
        requests.append(json.loads(request.content)["model"])
        await asyncio.sleep(0.05)
        return httpx2.Response(
            200,
            headers={"content-type": "text/event-stream"},
            text=openai_stream(
                PING_JSON,
                model="served-1214",
                usage={"prompt_tokens": 100, "completion_tokens": 900},
            ),
        )

    patch_openai(monkeypatch, handler)
    monkeypatch.setattr(clients, "_now", counting_clock())

    results = await asyncio.gather(
        clients.complete_json(
            "fireworks",
            ULTRAFAST_1214,
            JSON_ONLY,
            JSON_ONLY,
            Ping,
            max_tokens=1000,
            session_id="s1",
        ),
        clients.complete_json(
            "fireworks",
            ULTRAFAST_1214,
            JSON_ONLY,
            JSON_ONLY,
            Ping,
            max_tokens=1000,
            session_id="s1",
        ),
        return_exceptions=True,
    )

    succeeded = [r for r in results if isinstance(r, clients.LlmResult)]
    exceeded = [r for r in results if isinstance(r, budget.BudgetExceeded)]
    assert len(succeeded) == 1
    assert len(exceeded) == 1
    assert len(requests) == 1

    actual = (100 * 0.375 + 900 * 1.50) / 1_000_000
    assert succeeded[0].call.cost_usd == pytest.approx(actual)
    guard = budget.guard_for(settings)
    assert guard.session_spend("s1") == pytest.approx(actual)
    assert guard.session_reserved("s1") == 0.0
    ledger = json.loads((tmp_path / "spend.json").read_text(encoding="utf-8"))
    assert ledger[budget.utc_today()]["fireworks"] == pytest.approx(actual)


@pytest.mark.asyncio
async def test_concurrent_fireworks_requests_cannot_exceed_daily_cap(
    tmp_path, monkeypatch
) -> None:
    settings = make_settings(tmp_path, max_session_usd=1.0, daily_usd=0.002)
    monkeypatch.setattr(clients, "get_settings", lambda: settings)
    requests: list[str] = []

    async def handler(request):
        requests.append(json.loads(request.content)["model"])
        await asyncio.sleep(0.05)
        return httpx2.Response(
            200,
            headers={"content-type": "text/event-stream"},
            text=openai_stream(
                PING_JSON,
                model="served-1214",
                usage={"prompt_tokens": 100, "completion_tokens": 900},
            ),
        )

    patch_openai(monkeypatch, handler)
    monkeypatch.setattr(clients, "_now", counting_clock())

    results = await asyncio.gather(
        clients.complete_json(
            "fireworks", ULTRAFAST_1214, JSON_ONLY, JSON_ONLY, Ping, max_tokens=1000
        ),
        clients.complete_json(
            "fireworks", ULTRAFAST_1214, JSON_ONLY, JSON_ONLY, Ping, max_tokens=1000
        ),
        return_exceptions=True,
    )

    succeeded = [r for r in results if isinstance(r, clients.LlmResult)]
    exceeded = [r for r in results if isinstance(r, budget.BudgetExceeded)]
    assert len(succeeded) == 1
    assert len(exceeded) == 1
    assert len(requests) == 1
    actual = (100 * 0.375 + 900 * 1.50) / 1_000_000
    ledger = json.loads((tmp_path / "spend.json").read_text(encoding="utf-8"))
    assert ledger[budget.utc_today()]["fireworks"] == pytest.approx(actual)


@pytest.mark.asyncio
async def test_budget_file_lock_is_not_held_during_network_request(
    tmp_path, monkeypatch
) -> None:
    settings = make_settings(tmp_path, max_session_usd=1.0, daily_usd=1.0)
    monkeypatch.setattr(clients, "get_settings", lambda: settings)
    guard = budget.guard_for(settings)
    other_done = threading.Event()
    other: dict = {}

    def handler(_request):
        def worker() -> None:
            other["reservation"] = guard.reserve(
                "fireworks",
                ULTRAFAST_1214,
                system="s",
                user="u",
                max_tokens=10,
                session_id="other",
            )
            other_done.set()

        thread = threading.Thread(target=worker, daemon=True)
        thread.start()
        assert other_done.wait(timeout=2.0), "file lock held during network request"
        return httpx2.Response(
            200,
            headers={"content-type": "text/event-stream"},
            text=openai_stream(
                PING_JSON,
                usage={"prompt_tokens": 10, "completion_tokens": 5},
            ),
        )

    patch_openai(monkeypatch, handler)
    monkeypatch.setattr(clients, "_now", counting_clock())

    result = await clients.complete_json(
        "fireworks", ULTRAFAST_1214, JSON_ONLY, JSON_ONLY, Ping, session_id="s1"
    )

    assert result.call.ok is True
    guard.reconcile(other["reservation"])


@pytest.mark.asyncio
async def test_cancelled_request_releases_reservation(tmp_path, monkeypatch) -> None:
    settings = make_settings(tmp_path, max_session_usd=0.002, daily_usd=0.002)
    monkeypatch.setattr(clients, "get_settings", lambda: settings)
    guard = budget.guard_for(settings)
    entered = asyncio.Event()

    async def handler(_request):
        entered.set()
        await asyncio.Event().wait()
        return httpx2.Response(200, text="")

    patch_openai(monkeypatch, handler)
    monkeypatch.setattr(clients, "_now", counting_clock())

    task = asyncio.create_task(
        clients.complete_json(
            "fireworks",
            ULTRAFAST_1214,
            JSON_ONLY,
            JSON_ONLY,
            Ping,
            max_tokens=1000,
            session_id="s1",
        )
    )
    await asyncio.wait_for(entered.wait(), timeout=2.0)
    assert guard.session_reserved("s1") > 0

    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert guard.session_reserved("s1") == 0.0
    assert guard.session_spend("s1") == 0.0
    ledger = json.loads((tmp_path / "spend.json").read_text(encoding="utf-8"))
    assert ledger[budget.utc_today()]["fireworks"] == pytest.approx(0.0)


@pytest.mark.asyncio
async def test_validation_retry_reconciles_each_attempt(tmp_path, monkeypatch) -> None:
    settings = make_settings(tmp_path)
    monkeypatch.setattr(clients, "get_settings", lambda: settings)
    calls: list[int] = []

    def handler(_request):
        calls.append(1)
        text = "not json" if len(calls) == 1 else PING_JSON
        return httpx2.Response(
            200,
            headers={"content-type": "text/event-stream"},
            text=openai_stream(
                text,
                model="served",
                usage={"prompt_tokens": 100, "completion_tokens": 10 * len(calls)},
            ),
        )

    patch_openai(monkeypatch, handler)
    monkeypatch.setattr(clients, "_now", counting_clock())

    result = await clients.complete_json(
        "fireworks",
        ULTRAFAST_1214,
        JSON_ONLY,
        JSON_ONLY,
        Ping,
        session_id="s1",
    )

    assert result.call.ok is True
    first = (100 * 0.375 + 10 * 1.50) / 1_000_000
    second = (100 * 0.375 + 20 * 1.50) / 1_000_000
    guard = budget.guard_for(settings)
    assert guard.session_spend("s1") == pytest.approx(first + second)
    assert guard.session_reserved("s1") == 0.0
    ledger = json.loads((tmp_path / "spend.json").read_text(encoding="utf-8"))
    assert ledger[budget.utc_today()]["fireworks"] == pytest.approx(first + second)


@pytest.mark.asyncio
async def test_fallback_releases_failed_model_reservation(
    tmp_path, monkeypatch
) -> None:
    settings = make_settings(
        tmp_path,
        proposer_model=ULTRAFAST_1214,
        proposer_fallbacks=ULTRAFAST_1017,
    )
    monkeypatch.setattr(clients, "get_settings", lambda: settings)
    models: list[str] = []

    def handler(request):
        model = json.loads(request.content)["model"]
        models.append(model)
        if model == ULTRAFAST_1214:
            return httpx2.Response(404, json={"error": {"message": "missing"}})
        return httpx2.Response(
            200,
            headers={"content-type": "text/event-stream"},
            text=openai_stream(
                PING_JSON,
                model="served-1017",
                usage={"prompt_tokens": 100, "completion_tokens": 10},
            ),
        )

    patch_openai(monkeypatch, handler)
    monkeypatch.setattr(clients, "_now", counting_clock())

    result = await clients.complete_json(
        "fireworks",
        ULTRAFAST_1214,
        JSON_ONLY,
        JSON_ONLY,
        Ping,
        session_id="s1",
    )

    assert result.call.ok is True
    assert models == [ULTRAFAST_1214, ULTRAFAST_1017]
    actual = (100 * 1.20 + 10 * 4.80) / 1_000_000
    guard = budget.guard_for(settings)
    assert guard.session_spend("s1") == pytest.approx(actual)
    assert guard.session_reserved("s1") == 0.0
    ledger = json.loads((tmp_path / "spend.json").read_text(encoding="utf-8"))
    assert ledger[budget.utc_today()]["fireworks"] == pytest.approx(actual)


@pytest.mark.asyncio
async def test_fireworks_missing_usage_is_failure_and_charges_estimate(
    tmp_path, monkeypatch
) -> None:
    settings = make_settings(
        tmp_path,
        proposer_model=ULTRAFAST_1214,
        proposer_fallbacks=ULTRAFAST_1017,
    )
    monkeypatch.setattr(clients, "get_settings", lambda: settings)
    requests: list[str] = []

    def handler(request):
        requests.append(json.loads(request.content)["model"])
        return httpx2.Response(
            200,
            headers={"content-type": "text/event-stream"},
            text=openai_stream(PING_JSON, model="served-1214", usage=None),
        )

    patch_openai(monkeypatch, handler)
    monkeypatch.setattr(clients, "_now", counting_clock())

    result = await clients.complete_json(
        "fireworks",
        ULTRAFAST_1214,
        JSON_ONLY,
        JSON_ONLY,
        Ping,
        max_tokens=1000,
        session_id="s1",
    )

    expected_estimate = pricing.estimate_cost_usd(
        "fireworks",
        ULTRAFAST_1214,
        prompt_tokens=budget.estimate_prompt_tokens(JSON_ONLY, JSON_ONLY),
        max_tokens=1000,
    )
    assert requests == [ULTRAFAST_1214]  # no retry and no fallback
    assert result.parsed is None
    assert result.call.ok is False
    assert "usage" in (result.call.error or "")
    assert result.call.model_served == "served-1214"
    assert result.call.cost_usd == pytest.approx(expected_estimate)
    guard = budget.guard_for(settings)
    assert guard.session_spend("s1") == pytest.approx(expected_estimate)
    assert guard.session_reserved("s1") == 0.0
    ledger = json.loads((tmp_path / "spend.json").read_text(encoding="utf-8"))
    assert ledger[budget.utc_today()]["fireworks"] == pytest.approx(expected_estimate)


@pytest.mark.asyncio
async def test_fireworks_missing_model_is_failure_and_not_fabricated(
    tmp_path, monkeypatch
) -> None:
    settings = make_settings(tmp_path)
    monkeypatch.setattr(clients, "get_settings", lambda: settings)

    def handler(_request):
        return httpx2.Response(
            200,
            headers={"content-type": "text/event-stream"},
            text=openai_stream(
                PING_JSON,
                model="",
                usage={"prompt_tokens": 100, "completion_tokens": 10},
            ),
        )

    patch_openai(monkeypatch, handler)
    monkeypatch.setattr(clients, "_now", counting_clock())

    result = await clients.complete_json(
        "fireworks", ULTRAFAST_1214, JSON_ONLY, JSON_ONLY, Ping, session_id="s1"
    )

    actual = (100 * 0.375 + 10 * 1.50) / 1_000_000
    assert result.parsed is None
    assert result.call.ok is False
    assert result.call.model_served == ""
    assert "model" in (result.call.error or "")
    assert result.call.cost_usd == pytest.approx(actual)


@pytest.mark.asyncio
async def test_anthropic_missing_usage_is_failure_and_charges_estimate(
    tmp_path, monkeypatch
) -> None:
    settings = make_settings(tmp_path)
    monkeypatch.setattr(clients, "get_settings", lambda: settings)

    def handler(_request):
        return httpx2.Response(
            200,
            headers={"content-type": "text/event-stream"},
            text=anthropic_stream(
                PING_JSON,
                model="claude-served",
                input_tokens=0,
                cached_tokens=0,
                output_tokens=0,
            ),
        )

    patch_anthropic(monkeypatch, handler)
    monkeypatch.setattr(clients, "_now", counting_clock())

    result = await clients.complete_json(
        "anthropic", CLAUDE_OPUS, JSON_ONLY, JSON_ONLY, Ping, session_id="s1"
    )

    expected_estimate = pricing.estimate_cost_usd(
        "anthropic",
        CLAUDE_OPUS,
        prompt_tokens=budget.estimate_prompt_tokens(JSON_ONLY, JSON_ONLY),
        max_tokens=3000 + 4000,
    )
    assert result.parsed is None
    assert result.call.ok is False
    assert "usage" in (result.call.error or "")
    assert result.call.model_served == "claude-served"
    assert result.call.cost_usd == pytest.approx(expected_estimate)
    guard = budget.guard_for(settings)
    assert guard.session_spend("s1") == pytest.approx(expected_estimate)
    assert guard.session_reserved("s1") == 0.0


@pytest.mark.asyncio
async def test_nexus_missing_usage_keeps_zero_cost(tmp_path, monkeypatch) -> None:
    settings = make_settings(tmp_path)
    monkeypatch.setattr(clients, "get_settings", lambda: settings)

    def handler(_request):
        return httpx2.Response(
            200,
            headers={"content-type": "text/event-stream"},
            text=openai_stream(PING_JSON, model="deepseek-served", usage=None),
        )

    patch_openai(monkeypatch, handler)
    monkeypatch.setattr(clients, "_now", counting_clock())

    result = await clients.complete_json(
        "nexus", "auto", JSON_ONLY, JSON_ONLY, Ping, session_id="s1"
    )

    assert result.parsed == Ping(ok=True)
    assert result.call.ok is True
    assert result.call.model_served == "deepseek-served"
    assert result.call.cost_usd == 0.0
    guard = budget.guard_for(settings)
    assert guard.session_spend("s1") == 0.0
    assert not (tmp_path / "spend.json").exists()


@pytest.mark.asyncio
async def test_nexus_missing_model_is_not_fabricated(tmp_path, monkeypatch) -> None:
    settings = make_settings(tmp_path)
    monkeypatch.setattr(clients, "get_settings", lambda: settings)

    def handler(_request):
        return httpx2.Response(
            200,
            headers={"content-type": "text/event-stream"},
            text=openai_stream(PING_JSON, model="", usage=None),
        )

    patch_openai(monkeypatch, handler)
    monkeypatch.setattr(clients, "_now", counting_clock())

    result = await clients.complete_json(
        "nexus", "auto", JSON_ONLY, JSON_ONLY, Ping, session_id="s1"
    )

    assert result.parsed is None
    assert result.call.ok is False
    assert result.call.model_served == ""
    assert "model" in (result.call.error or "")
    assert result.call.cost_usd == 0.0


@pytest.mark.asyncio
@pytest.mark.parametrize("finish", ["length", "refusal"])
async def test_fireworks_missing_usage_with_truncation_or_refusal_is_terminal(
    tmp_path, monkeypatch, finish
) -> None:
    settings = make_settings(
        tmp_path,
        proposer_model=ULTRAFAST_1214,
        proposer_fallbacks=f"{ULTRAFAST_1017},{STANDARD_1214}",
    )
    monkeypatch.setattr(clients, "get_settings", lambda: settings)
    requests: list[str] = []

    def handler(request):
        requests.append(json.loads(request.content)["model"])
        return httpx2.Response(
            200,
            headers={"content-type": "text/event-stream"},
            text=openai_stream(
                '{"ok":',
                finish=finish,
                model="served-1214",
                usage=None,
            ),
        )

    patch_openai(monkeypatch, handler)
    monkeypatch.setattr(clients, "_now", counting_clock())

    result = await clients.complete_json(
        "fireworks",
        ULTRAFAST_1214,
        JSON_ONLY,
        JSON_ONLY,
        Ping,
        max_tokens=1000,
        session_id="s1",
    )

    estimate = pricing.estimate_cost_usd(
        "fireworks",
        ULTRAFAST_1214,
        prompt_tokens=budget.estimate_prompt_tokens(JSON_ONLY, JSON_ONLY),
        max_tokens=1000,
    )
    assert requests == [ULTRAFAST_1214]  # no retry and no fallback
    assert result.parsed is None
    assert result.call.ok is False
    assert "usage" in (result.call.error or "")
    assert result.call.cost_usd == pytest.approx(estimate)
    guard = budget.guard_for(settings)
    assert guard.session_spend("s1") == pytest.approx(estimate)
    assert guard.session_reserved("s1") == 0.0
    ledger = json.loads((tmp_path / "spend.json").read_text(encoding="utf-8"))
    assert ledger[budget.utc_today()]["fireworks"] == pytest.approx(estimate)


@pytest.mark.asyncio
async def test_anthropic_schema_error_does_not_leak_a_reservation(
    tmp_path, monkeypatch
) -> None:
    settings = make_settings(tmp_path, max_session_usd=1.0, daily_usd=1.0)
    monkeypatch.setattr(clients, "get_settings", lambda: settings)
    guard = budget.guard_for(settings)
    patch_anthropic(monkeypatch, lambda _request: pytest.fail("HTTP request made"))
    original_transform = anthropic.transform_schema

    def reject(_schema):
        raise ValueError("schema rejected")

    monkeypatch.setattr(clients.anthropic, "transform_schema", reject)
    monkeypatch.setattr(clients, "_now", counting_clock())

    with pytest.raises(ValueError, match="schema rejected"):
        await clients.complete_json(
            "anthropic",
            CLAUDE_OPUS,
            JSON_ONLY,
            JSON_ONLY,
            Ping,
            session_id="s1",
        )

    assert guard.session_reserved("s1") == 0.0
    assert guard.session_spend("s1") == 0.0
    ledger_path = tmp_path / "spend.json"
    if ledger_path.exists():
        ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
        assert ledger.get(budget.utc_today(), {}).get(
            "anthropic", 0.0
        ) == pytest.approx(0.0)

    # The full session cap is still available afterwards.
    patch_anthropic(
        monkeypatch,
        lambda _request: httpx2.Response(
            200,
            headers={"content-type": "text/event-stream"},
            text=anthropic_stream(PING_JSON),
        ),
    )
    monkeypatch.setattr(clients.anthropic, "transform_schema", original_transform)
    result = await clients.complete_json(
        "anthropic",
        CLAUDE_OPUS,
        JSON_ONLY,
        JSON_ONLY,
        Ping,
        session_id="s1",
    )
    assert result.call.ok is True


# ---------------------------------------------------------------------------
# Live tests (one small real call per provider). Excluded unless -m llm.
# ---------------------------------------------------------------------------


def _live_settings() -> Settings:
    settings = Settings()
    return settings


@pytest.mark.llm
@pytest.mark.asyncio
async def test_live_fireworks(tmp_path, monkeypatch) -> None:
    settings = _live_settings()
    if not settings.fireworks_api_key:
        pytest.skip("FIREWORKS_API_KEY is not set")
    settings = make_settings(
        tmp_path,
        fireworks_api_key=settings.fireworks_api_key,
        proposer_model=settings.proposer_model,
    )
    monkeypatch.setattr(clients, "get_settings", lambda: settings)

    result = await clients.complete_json(
        "fireworks",
        settings.proposer_model,
        JSON_ONLY + ' Reply with {"ok": true}.',
        JSON_ONLY + ' Reply with {"ok": true}.',
        Ping,
        max_tokens=200,
    )

    assert result.call.ok is True
    assert result.parsed == Ping(ok=True)
    assert result.call.model_served
    assert result.call.tokens_out > 0
    assert result.call.cost_usd > 0


@pytest.mark.llm
@pytest.mark.asyncio
async def test_live_anthropic(tmp_path, monkeypatch) -> None:
    settings = _live_settings()
    if not settings.anthropic_api_key:
        pytest.skip("ANTHROPIC_API_KEY is not set")
    settings = make_settings(
        tmp_path,
        anthropic_api_key=settings.anthropic_api_key,
    )
    monkeypatch.setattr(clients, "get_settings", lambda: settings)

    result = await clients.complete_json(
        "anthropic",
        CLAUDE_OPUS,
        JSON_ONLY + ' Reply with {"ok": true}.',
        JSON_ONLY + ' Reply with {"ok": true}.',
        Ping,
        max_tokens=200,
    )

    assert result.call.ok is True
    assert result.parsed == Ping(ok=True)
    assert result.call.model_served
    assert result.call.tokens_out > 0
    assert result.call.cost_usd > 0


@pytest.mark.llm
@pytest.mark.asyncio
async def test_live_nexus(tmp_path, monkeypatch) -> None:
    settings = _live_settings()
    if not settings.nexus_api_key:
        pytest.skip("NEXUS_API_KEY is not set")
    settings = make_settings(tmp_path, nexus_api_key=settings.nexus_api_key)
    monkeypatch.setattr(clients, "get_settings", lambda: settings)

    result = await clients.complete_json(
        "nexus",
        "auto",
        JSON_ONLY + ' Reply with {"ok": true}.',
        JSON_ONLY + ' Reply with {"ok": true}.',
        Ping,
        max_tokens=200,
    )

    assert result.call.ok is True
    assert result.parsed == Ping(ok=True)
    assert result.call.model_served
    assert result.call.cost_usd == 0.0
