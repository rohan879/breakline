"""LLM client layer: Fireworks, Anthropic and Nexus JSON completions (AI §2)."""

from __future__ import annotations

import asyncio
import logging
import random
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any, Literal

import anthropic
import openai
from pydantic import BaseModel, ValidationError

from breakline.ai import budget, pricing
from breakline.config import Settings, get_settings
from breakline.contracts import LlmCall

logger = logging.getLogger(__name__)

FIREWORKS_BASE_URL = "https://api.fireworks.ai/inference/v1"
ANTHROPIC_MODEL = "claude-opus-5-5"
NEXUS_MODEL = "auto"
RETRY_BASE_S = 0.5
MAX_TRIES_PER_MODEL = 3
ANTHROPIC_THINKING_HEADROOM = 4000
ANTHROPIC_FALLBACK_BETA = "server-side-fallback-2026-07-01"

_now = time.perf_counter
_sleep = asyncio.sleep

Provider = Literal["fireworks", "anthropic", "nexus"]


class ConfigError(RuntimeError):
    """A required provider credential is missing."""


@dataclass
class LlmResult:
    parsed: BaseModel | None
    raw_text: str
    call: LlmCall


@dataclass
class _Attempt:
    raw_text: str = ""
    served_model: str = ""
    finish_reason: str | None = None
    refused: bool = False
    usage_reported: bool = False
    tokens_in: int = 0
    tokens_cached: int = 0
    tokens_out: int = 0
    ttft_s: float | None = None
    latency_s: float = 0.0
    http_status: int | None = None
    retry_after_s: float | None = None
    error: str | None = None


def _make_openai_client(api_key: str) -> openai.AsyncOpenAI:
    return openai.AsyncOpenAI(
        base_url=FIREWORKS_BASE_URL,
        api_key=api_key,
        max_retries=0,
        timeout=120,
    )


def _make_anthropic_client(api_key: str) -> anthropic.AsyncAnthropic:
    return anthropic.AsyncAnthropic(api_key=api_key, max_retries=0, timeout=120)


def require_provider_key(provider: Provider, settings: Settings) -> str:
    """Validate local configuration without contacting the provider."""
    env_name, value = {
        "fireworks": ("FIREWORKS_API_KEY", settings.fireworks_api_key),
        "anthropic": ("ANTHROPIC_API_KEY", settings.anthropic_api_key),
        "nexus": ("NEXUS_API_KEY", settings.nexus_api_key),
    }[provider]
    if not value or not value.strip():
        raise ConfigError(
            f"{env_name} is not set; add it to the environment or local .env"
        )
    return value


def _parse_retry_after(value: str | None) -> float | None:
    if not value:
        return None
    text = value.strip()
    try:
        return max(0.0, float(text))
    except ValueError:
        pass
    try:
        when = parsedate_to_datetime(text)
    except (TypeError, ValueError):
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return max(0.0, (when - datetime.now(timezone.utc)).total_seconds())


def _backoff_delay(try_index: int, retry_after_s: float | None) -> float:
    if retry_after_s is not None:
        return max(0.0, retry_after_s)
    base = RETRY_BASE_S * (2 ** (try_index - 1))
    return base * random.uniform(0.5, 1.0)


def _retry_after_from(exc: Exception) -> float | None:
    response = getattr(exc, "response", None)
    headers = getattr(response, "headers", None)
    if headers is None:
        return None
    return _parse_retry_after(headers.get("retry-after"))


def _has_usage(attempt: _Attempt) -> bool:
    return attempt.usage_reported and (attempt.tokens_in > 0 or attempt.tokens_out > 0)


def _validate_output(
    schema: type[BaseModel],
    attempt: _Attempt,
    *,
    require_usage: bool,
    normalise: Callable[[str], str] | None = None,
) -> tuple[BaseModel | None, str | None, str]:
    """Return (parsed, error, kind) where kind is ``ok``, ``retry`` or ``terminal``.

    For paid providers, missing usage metadata is terminal even when combined
    with truncation or refusal: it must never trigger another paid attempt.
    """
    if require_usage and not _has_usage(attempt):
        return None, "missing usage metadata", "terminal"
    if attempt.refused or attempt.finish_reason in {"refusal", "content_filter"}:
        return None, "provider refusal", "retry"
    if attempt.finish_reason in {"length", "max_tokens"}:
        return None, "output truncated (finish_reason=length)", "retry"
    if not attempt.served_model:
        return None, "missing served model", "terminal"
    if attempt.finish_reason is None:
        return None, "missing finish_reason", "retry"
    if attempt.finish_reason not in {"stop", "end_turn"}:
        return None, f"unexpected finish_reason {attempt.finish_reason}", "retry"
    if not attempt.raw_text.strip():
        return None, "empty response", "retry"
    text = normalise(attempt.raw_text) if normalise is not None else attempt.raw_text
    try:
        return schema.model_validate_json(text), None, "ok"
    except ValidationError as exc:
        return None, str(exc), "retry"


def _attempt_cost(provider: str, model: str, attempt: _Attempt) -> float:
    if provider == "nexus":
        return 0.0
    if not _has_usage(attempt):
        return 0.0
    return pricing.call_cost_usd(
        provider,
        model,
        tokens_in=attempt.tokens_in,
        tokens_cached=attempt.tokens_cached,
        tokens_out=attempt.tokens_out,
        served_model=attempt.served_model or None,
    )


def _attempt_accounting(
    provider: str,
    model: str,
    attempt: _Attempt,
    reservation: budget.BudgetReservation,
) -> tuple[float, float | None, bool]:
    """Return (call_cost, actual_usd, charge_estimate) for reconciliation.

    A paid provider response that arrives without usage metadata is never
    treated as free: its reservation estimate is kept as the recorded spend.
    """
    if provider == "nexus":
        return 0.0, None, False
    if _has_usage(attempt):
        cost = _attempt_cost(provider, model, attempt)
        return cost, cost, False
    if attempt.http_status is None and attempt.error is None:
        return reservation.estimated_usd, None, True
    return 0.0, None, False


def _result(
    *,
    provider: Provider,
    model_requested: str,
    attempt: _Attempt,
    parsed: BaseModel | None,
    error: str | None,
    cost_usd: float,
) -> LlmResult:
    ok = parsed is not None and error is None
    call = LlmCall(
        provider=provider,
        model_requested=model_requested,
        model_served=attempt.served_model,
        latency_s=attempt.latency_s,
        ttft_s=attempt.ttft_s,
        tokens_in=attempt.tokens_in,
        tokens_cached=attempt.tokens_cached,
        tokens_out=attempt.tokens_out,
        cost_usd=cost_usd,
        ok=ok,
        error=error,
    )
    return LlmResult(parsed=parsed, raw_text=attempt.raw_text, call=call)


async def _stream_openai_attempt(
    client: openai.AsyncOpenAI,
    *,
    kwargs: dict[str, Any],
    headers: dict[str, str],
) -> _Attempt:
    started = _now()
    attempt = _Attempt()
    parts: list[str] = []
    usage = None
    request_kwargs = dict(kwargs)
    if headers:
        request_kwargs["extra_headers"] = headers
    try:
        async with await client.chat.completions.create(**request_kwargs) as stream:
            async for chunk in stream:
                if chunk.model:
                    attempt.served_model = chunk.model
                if chunk.usage is not None:
                    usage = chunk.usage
                for choice in chunk.choices:
                    if choice.finish_reason:
                        attempt.finish_reason = choice.finish_reason
                    if getattr(choice.delta, "refusal", None):
                        attempt.refused = True
                    content = choice.delta.content
                    if content:
                        if attempt.ttft_s is None:
                            attempt.ttft_s = _now() - started
                        parts.append(content)
    except openai.APIStatusError as exc:
        attempt.http_status = exc.status_code
        attempt.retry_after_s = _retry_after_from(exc)
        attempt.error = f"HTTP {exc.status_code}"
    except openai.APITimeoutError:
        attempt.error = "timeout"
    except openai.APIConnectionError:
        attempt.error = "connection_error"
    except (openai.APIError, ValueError):
        attempt.error = "stream_error"
    attempt.latency_s = _now() - started
    attempt.raw_text = "".join(parts)
    if usage is not None:
        attempt.usage_reported = True
        attempt.tokens_in = int(getattr(usage, "prompt_tokens", 0) or 0)
        attempt.tokens_out = int(getattr(usage, "completion_tokens", 0) or 0)
        details = getattr(usage, "prompt_tokens_details", None)
        if details is not None:
            attempt.tokens_cached = int(getattr(details, "cached_tokens", 0) or 0)
    return attempt


async def _complete_fireworks(
    settings: Settings,
    guard: budget.BudgetGuard,
    model: str,
    system: str,
    user: str,
    schema: type[BaseModel],
    *,
    max_tokens: int,
    temperature: float,
    seed: int | None,
    session_id: str | None,
    extra_headers: dict | None,
    normalise: Callable[[str], str] | None = None,
) -> LlmResult:
    api_key = require_provider_key("fireworks", settings)
    # Fallbacks belong to the configured proposer model only: explicit models
    # (for example the standard speed-control arm) must never silently change.
    candidates = [model]
    if model == settings.proposer_model:
        for fallback in settings.proposer_fallback_models:
            if fallback not in candidates:
                candidates.append(fallback)
    headers = dict(extra_headers or {})
    if session_id:
        headers["x-session-affinity"] = session_id
    response_format = {
        "type": "json_schema",
        "json_schema": {
            "name": schema.__name__,
            "schema": schema.model_json_schema(),
            "strict": True,
        },
    }
    last_attempt = _Attempt()
    last_model = model
    last_error = "no attempt made"

    async with _make_openai_client(api_key) as client:
        for candidate in candidates:
            messages = [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ]
            validation_retried = False
            for try_index in range(1, MAX_TRIES_PER_MODEL + 1):
                reservation = guard.reserve(
                    "fireworks",
                    candidate,
                    system=system,
                    user=messages[1]["content"],
                    max_tokens=max_tokens,
                    session_id=session_id,
                )
                charge: float | None = None
                charge_estimate = False
                try:
                    kwargs: dict[str, Any] = {
                        "model": candidate,
                        "messages": messages,
                        "max_tokens": max_tokens,
                        "temperature": temperature,
                        "response_format": response_format,
                        "extra_body": {"reasoning_effort": "none"},
                        "stream": True,
                        "stream_options": {"include_usage": True},
                    }
                    if seed is not None:
                        kwargs["seed"] = seed
                    attempt = await _stream_openai_attempt(
                        client, kwargs=kwargs, headers=headers
                    )
                    last_attempt, last_model = attempt, candidate
                    cost, charge, charge_estimate = _attempt_accounting(
                        "fireworks", candidate, attempt, reservation
                    )
                    if attempt.http_status == 429:
                        if try_index < MAX_TRIES_PER_MODEL:
                            await _sleep(
                                _backoff_delay(try_index, attempt.retry_after_s)
                            )
                            continue
                        last_error = attempt.error or "HTTP 429"
                        break
                    if attempt.http_status in (404, 503):
                        last_error = attempt.error or f"HTTP {attempt.http_status}"
                        break
                    if attempt.http_status is not None:
                        return _result(
                            provider="fireworks",
                            model_requested=candidate,
                            attempt=attempt,
                            parsed=None,
                            error=attempt.error or f"HTTP {attempt.http_status}",
                            cost_usd=cost,
                        )
                    if attempt.error is not None:
                        # Transport or stream failure: move to the next model.
                        last_error = attempt.error
                        break

                    parsed, error, kind = _validate_output(
                        schema,
                        attempt,
                        require_usage=True,
                        normalise=normalise,
                    )
                    if kind == "ok":
                        return _result(
                            provider="fireworks",
                            model_requested=candidate,
                            attempt=attempt,
                            parsed=parsed,
                            error=None,
                            cost_usd=cost,
                        )
                    last_error = error or "invalid response"
                    if kind == "terminal":
                        return _result(
                            provider="fireworks",
                            model_requested=candidate,
                            attempt=attempt,
                            parsed=None,
                            error=last_error,
                            cost_usd=cost,
                        )
                    if not validation_retried:
                        validation_retried = True
                        messages = [
                            {"role": "system", "content": system},
                            {
                                "role": "user",
                                "content": (
                                    f"{user}\n\nYour previous output failed "
                                    f"validation: {last_error}"
                                ),
                            },
                        ]
                        continue
                    break
                finally:
                    guard.reconcile(
                        reservation,
                        actual_usd=charge,
                        charge_estimate=charge_estimate,
                    )

    return _result(
        provider="fireworks",
        model_requested=last_model,
        attempt=last_attempt,
        parsed=None,
        error=last_error,
        cost_usd=_attempt_cost("fireworks", last_model, last_attempt),
    )


async def _complete_nexus(
    settings: Settings,
    guard: budget.BudgetGuard,
    model: str,
    system: str,
    user: str,
    schema: type[BaseModel],
    *,
    max_tokens: int,
    session_id: str | None,
    extra_headers: dict | None,
    normalise: Callable[[str], str] | None = None,
) -> LlmResult:
    api_key = require_provider_key("nexus", settings)
    reservation = guard.reserve(
        "nexus",
        model,
        system=system,
        user=user,
        max_tokens=max_tokens,
        session_id=session_id,
    )
    try:
        async with _make_openai_client(api_key) as client:
            attempt = await _stream_openai_attempt(
                client,
                kwargs={
                    "model": model,
                    "messages": [
                        {"role": "system", "content": system},
                        {"role": "user", "content": user},
                    ],
                    "max_tokens": max_tokens,
                    "stream": True,
                    "stream_options": {"include_usage": True},
                },
                headers=dict(extra_headers or {}),
            )
        if attempt.http_status is not None or attempt.error is not None:
            return _result(
                provider="nexus",
                model_requested=model,
                attempt=attempt,
                parsed=None,
                error=attempt.error or f"HTTP {attempt.http_status}",
                cost_usd=0.0,
            )
        parsed, error, _kind = _validate_output(
            schema, attempt, require_usage=False, normalise=normalise
        )
        logger.info("Nexus included usage")
        return _result(
            provider="nexus",
            model_requested=model,
            attempt=attempt,
            parsed=parsed,
            error=error,
            cost_usd=0.0,
        )
    finally:
        guard.reconcile(reservation)


async def _complete_anthropic(
    settings: Settings,
    guard: budget.BudgetGuard,
    model: str,
    system: str,
    user: str,
    schema: type[BaseModel],
    *,
    max_tokens: int,
    session_id: str | None,
    extra_headers: dict | None,
    normalise: Callable[[str], str] | None = None,
) -> LlmResult:
    api_key = require_provider_key("anthropic", settings)
    # Thinking tokens count toward max_tokens: 700*n + 200 + 4000 for n schemes.
    # Callers pass 700*n + 200 as max_tokens, so add the 4000 headroom here.
    anthropic_max_tokens = max_tokens + ANTHROPIC_THINKING_HEADROOM
    # Prepare everything that can raise before reserving budget, so a schema
    # transformation error cannot leave an unreleased reservation.
    output_config = {
        "format": {
            "type": "json_schema",
            "schema": anthropic.transform_schema(schema),
        },
        "effort": "low",
    }
    stream_kwargs: dict[str, Any] = {
        "model": model,
        "system": system,
        "messages": [{"role": "user", "content": user}],
        "max_tokens": anthropic_max_tokens,
        "output_config": output_config,
        "betas": [ANTHROPIC_FALLBACK_BETA],
        "fallbacks": "default",
    }
    if extra_headers:
        stream_kwargs["extra_headers"] = extra_headers
    reservation = guard.reserve(
        "anthropic",
        model,
        system=system,
        user=user,
        max_tokens=anthropic_max_tokens,
        session_id=session_id,
    )
    charge: float | None = None
    charge_estimate = False
    try:
        started = _now()
        attempt = _Attempt()
        parts: list[str] = []
        final = None
        try:
            async with _make_anthropic_client(api_key) as client:
                async with client.beta.messages.stream(**stream_kwargs) as stream:
                    async for event in stream:
                        if (
                            event.type == "content_block_delta"
                            and event.delta.type == "text_delta"
                        ):
                            text = event.delta.text
                            if text:
                                if attempt.ttft_s is None:
                                    attempt.ttft_s = _now() - started
                                parts.append(text)
                    try:
                        final = await stream.get_final_message()
                    except AssertionError:
                        final = None
        except anthropic.APIStatusError as exc:
            attempt.http_status = exc.status_code
            attempt.retry_after_s = _retry_after_from(exc)
            attempt.error = f"HTTP {exc.status_code}"
        except anthropic.APITimeoutError:
            attempt.error = "timeout"
        except anthropic.APIConnectionError:
            attempt.error = "connection_error"
        except (anthropic.APIError, ValueError, RuntimeError):
            attempt.error = "stream_error"
        attempt.latency_s = _now() - started
        attempt.raw_text = "".join(parts)
        if final is not None:
            attempt.served_model = final.model or ""
            attempt.finish_reason = final.stop_reason
            usage = getattr(final, "usage", None)
            if usage is not None:
                attempt.usage_reported = True
                cached = getattr(usage, "cache_read_input_tokens", 0) or 0
                created = getattr(usage, "cache_creation_input_tokens", 0) or 0
                attempt.tokens_cached = int(cached)
                attempt.tokens_in = (
                    int(getattr(usage, "input_tokens", 0) or 0)
                    + int(cached)
                    + int(created)
                )
                attempt.tokens_out = int(getattr(usage, "output_tokens", 0) or 0)
        elif attempt.error is None:
            attempt.error = "missing finish_reason"

        cost, charge, charge_estimate = _attempt_accounting(
            "anthropic", model, attempt, reservation
        )
        if attempt.http_status is not None or attempt.error is not None:
            return _result(
                provider="anthropic",
                model_requested=model,
                attempt=attempt,
                parsed=None,
                error=attempt.error or f"HTTP {attempt.http_status}",
                cost_usd=cost,
            )
        parsed, error, _kind = _validate_output(
            schema, attempt, require_usage=True, normalise=normalise
        )
        return _result(
            provider="anthropic",
            model_requested=model,
            attempt=attempt,
            parsed=parsed,
            error=error,
            cost_usd=cost,
        )
    finally:
        guard.reconcile(reservation, actual_usd=charge, charge_estimate=charge_estimate)


async def complete_json(
    provider: Provider,
    model: str,
    system: str,
    user: str,
    schema: type[BaseModel],
    *,
    max_tokens: int = 3000,
    temperature: float = 0.8,
    seed: int | None = None,
    session_id: str | None = None,
    extra_headers: dict | None = None,
    normalise: Callable[[str], str] | None = None,
) -> LlmResult:
    """Call a provider and return the validated JSON object with its call record.

    The caller's system and user prompts must both ask the model to respond only
    with JSON matching the schema (AI §2, §3). Paid-provider budget caps are
    reserved atomically before every HTTP attempt and reconciled with actual
    usage afterwards; Nexus calls are included usage.
    """
    if provider not in ("fireworks", "anthropic", "nexus"):
        raise ValueError(f"unknown provider {provider!r}")
    settings = get_settings()
    guard = budget.guard_for(settings)
    if provider == "fireworks":
        return await _complete_fireworks(
            settings,
            guard,
            model,
            system,
            user,
            schema,
            max_tokens=max_tokens,
            temperature=temperature,
            seed=seed,
            session_id=session_id,
            extra_headers=extra_headers,
            normalise=normalise,
        )
    if provider == "anthropic":
        return await _complete_anthropic(
            settings,
            guard,
            model,
            system,
            user,
            schema,
            max_tokens=max_tokens,
            session_id=session_id,
            extra_headers=extra_headers,
            normalise=normalise,
        )
    return await _complete_nexus(
        settings,
        guard,
        model,
        system,
        user,
        schema,
        max_tokens=max_tokens,
        session_id=session_id,
        extra_headers=extra_headers,
        normalise=normalise,
    )
