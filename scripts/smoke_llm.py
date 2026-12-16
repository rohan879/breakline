#!/usr/bin/env python3
"""Explicit, single-attempt API probes. Run from the repo root with uv run.

TTFT is measured to the first nonempty text delta. Latency ends after the
stream, including its usage trailer. Rate is (reported output tokens - 1) /
(latency - TTFT); provider output usage can include reasoning tokens. Missing
measurements are shown as n/a, not inferred from text length.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from collections.abc import Callable
from dataclasses import dataclass
from statistics import median
from time import perf_counter

import anthropic
import httpx
import httpx2
import openai
from pydantic import ValidationError

from breakline.config import Settings
from breakline.contracts import ProposerOutput

BASE_URL = "https://api.fireworks.ai/inference/v1"
NAMED_NEXUS_MODEL = "accounts/fireworks/models/deepseek-v4p1-flash-1214"
ANTHROPIC_MODEL = "claude-opus-5-5"
SCHEME_COUNT = 4
OUTPUT_LIMIT = 700 * SCHEME_COUNT + 200
# The documented dev_tiny brief. This probe does not validate siting or results.
TINY_BRIEF = {
    "site_id": "tiny",
    "event_id": "synth",
    "budget_gbp": 2000000,
    "priority_areas": ["east"],
}
JSON_ONLY = "Respond only with JSON matching the schema."
SYSTEM = f"{JSON_ONLY} This is an API smoke test, not a site feasibility assessment."


def prompt(*, benchmark: bool = False) -> str:
    extra = (
        " Use exactly 6 elements per scheme and aim for a rationale near the schema's length limit."
        if benchmark
        else ""
    )
    return (
        f"{JSON_ONLY} Return exactly {SCHEME_COUNT} candidate flood-defence schemes "
        f"for this development brief: {json.dumps(TINY_BRIEF)}. "
        "Only the brief is supplied. Treat proposed parameters as unverified candidates, "
        "not observations about site geometry. Do not claim baseline or simulated outcomes."
        f"{extra}\nSchema: {json.dumps(ProposerOutput.model_json_schema(), separators=(',', ':'))}"
    )


@dataclass(frozen=True)
class Result:
    parse_status: str
    served_model: str | None
    finish_reason: str | None
    ttft_s: float | None
    latency_s: float
    output_tokens: int | None
    scheme_count: int | None = None
    http_status: int | None = None

    @property
    def ok(self) -> bool:
        return self.parse_status == "valid"

    @property
    def tokens_per_s(self) -> float | None:
        if self.ttft_s is None or self.output_tokens is None or self.output_tokens < 1:
            return None
        generation_s = self.latency_s - self.ttft_s
        return (self.output_tokens - 1) / generation_s if generation_s > 0 else None


def parse_response(
    text: str, finish: str | None, refused: bool
) -> tuple[str, int | None]:
    if refused or finish in {"refusal", "content_filter"}:
        return "refused", None
    if finish in {"length", "max_tokens"}:
        return "incomplete", None
    if finish is None:
        return "missing_finish_reason", None
    if finish not in {"stop", "end_turn"}:
        return "unexpected_finish_reason", None
    if not text:
        return "no_text", None
    try:
        parsed = ProposerOutput.model_validate_json(text)
    except ValidationError:
        return "invalid_json_or_schema", None
    count = len(parsed.schemes)
    return ("valid" if count == SCHEME_COUNT else "wrong_scheme_count"), count


def openai_client(key: str) -> openai.OpenAI:
    # One attempt per sample: retries or another model would obscure the result.
    return openai.OpenAI(base_url=BASE_URL, api_key=key, max_retries=0, timeout=120)


def call_openai(
    client: openai.OpenAI,
    model: str,
    *,
    structured: bool,
    no_reasoning: bool,
    benchmark: bool = False,
    clock: Callable[[], float] = perf_counter,
) -> Result:
    kwargs = {}
    if structured:
        kwargs["response_format"] = {
            "type": "json_schema",
            "json_schema": {
                "name": ProposerOutput.__name__,
                "schema": ProposerOutput.model_json_schema(),
                "strict": True,
            },
        }
    if no_reasoning:
        kwargs["extra_body"] = {"reasoning_effort": "none"}
    messages = [
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": prompt(benchmark=benchmark)},
    ]

    started = clock()
    first = served = finish = tokens = None
    parts: list[str] = []
    refused = False
    error = None
    http_status = None
    try:
        with client.chat.completions.create(
            model=model,
            messages=messages,
            max_tokens=OUTPUT_LIMIT,
            stream=True,
            stream_options={"include_usage": True},
            **kwargs,
        ) as stream:
            for chunk in stream:
                served = chunk.model or served
                if chunk.usage is not None:
                    tokens = chunk.usage.completion_tokens
                for choice in chunk.choices:
                    finish = choice.finish_reason or finish
                    refused |= bool(choice.delta.refusal)
                    if choice.delta.content:
                        if first is None:
                            first = clock() - started
                        parts.append(choice.delta.content)
    except openai.APIStatusError as exc:
        http_status = exc.status_code
        error = "http_error"
    except (openai.APITimeoutError, httpx.TimeoutException, httpx2.TimeoutException):
        error = "timeout"
    except (openai.APIConnectionError, httpx.RequestError, httpx2.RequestError):
        error = "connection_error"
    except (openai.APIError, ValueError):
        error = "stream_error"
    latency = clock() - started
    status, count = (
        (error, None) if error else parse_response("".join(parts), finish, refused)
    )
    return Result(status, served, finish, first, latency, tokens, count, http_status)


def call_anthropic(
    client: anthropic.Anthropic, *, clock: Callable[[], float] = perf_counter
) -> Result:
    output_config = {
        "format": {
            "type": "json_schema",
            "schema": anthropic.transform_schema(ProposerOutput),
        },
        "effort": "low",
    }
    messages = [{"role": "user", "content": prompt()}]
    started = clock()
    first = served = finish = tokens = None
    parts: list[str] = []
    error = None
    http_status = None
    try:
        with client.beta.messages.stream(
            model=ANTHROPIC_MODEL,
            system=SYSTEM,
            messages=messages,
            max_tokens=OUTPUT_LIMIT + 4000,
            output_config=output_config,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        ) as stream:
            for event in stream:
                if (
                    event.type == "content_block_delta"
                    and event.delta.type == "text_delta"
                ):
                    if event.delta.text:
                        if first is None:
                            first = clock() - started
                        parts.append(event.delta.text)
            try:
                final = stream.get_final_message()
            except AssertionError:  # SDK has no final message on an empty stream.
                error = "missing_finish_reason"
            else:
                served, finish = final.model, final.stop_reason
                tokens = final.usage.output_tokens
    except anthropic.APIStatusError as exc:
        http_status = exc.status_code
        error = "http_error"
    except (anthropic.APITimeoutError, httpx2.TimeoutException):
        error = "timeout"
    except (anthropic.APIConnectionError, httpx2.RequestError):
        error = "connection_error"
    except (anthropic.APIError, ValueError, RuntimeError):
        error = "stream_error"
    latency = clock() - started
    status, count = (
        (error, None) if error else parse_response("".join(parts), finish, False)
    )
    return Result(status, served, finish, first, latency, tokens, count, http_status)


def number(value: float | int | None) -> str:
    return "n/a" if value is None else f"{value:.3f}"


def report(label: str, result: Result, emit: Callable[[str], None]) -> None:
    status = result.parse_status
    if result.http_status is not None:
        status += f" (HTTP {result.http_status})"
    count = result.scheme_count if result.scheme_count is not None else "n/a"
    tokens = result.output_tokens if result.output_tokens is not None else "n/a"
    emit(
        f"{label}: parse={status}; schemes={count}; served_model={result.served_model or 'n/a'}; "
        f"finish_reason={result.finish_reason or 'n/a'}; TTFT={number(result.ttft_s)} s; "
        f"output_tokens={tokens}; tok/s={number(result.tokens_per_s)}; "
        f"latency={number(result.latency_s)} s"
    )


def report_bench(results: list[Result], emit: Callable[[str], None]) -> None:
    valid = [result for result in results if result.ok]
    emit(f"bench: {len(valid)}/{len(results)} valid; medians over valid samples:")
    for label, attribute in (
        ("TTFT (s)", "ttft_s"),
        ("tok/s", "tokens_per_s"),
        ("latency (s)", "latency_s"),
        ("output tokens", "output_tokens"),
    ):
        values = [
            value
            for result in valid
            if (value := getattr(result, attribute)) is not None
        ]
        emit(
            f"  {label}: {number(median(values) if values else None)} (n={len(values)})"
        )


def positive_int(value: str) -> int:
    count = int(value)
    if count < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return count


def main(argv: list[str] | None = None, *, settings: Settings | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser(
        "schema", help="probe a Fireworks model's JSON schema support"
    ).add_argument("model")
    bench = commands.add_parser(
        "bench", help="measure a Fireworks model (target: ~2k output tokens)"
    )
    bench.add_argument("model")
    bench.add_argument("--n", type=positive_int, default=10)
    bench.add_argument(
        "--prompt-only",
        action="store_true",
        help="omit response_format if schema mode is unsupported",
    )
    commands.add_parser("nexus", help="probe Nexus Auto first, then a named model")
    commands.add_parser(
        "anthropic", help="probe Claude structured output at low effort"
    )
    args = parser.parse_args(argv)
    try:
        settings = settings if settings is not None else Settings()
    except ValidationError:
        print(
            "Invalid project settings; check the environment and .env.", file=sys.stderr
        )
        return 2

    credentials = {
        "FIREWORKS_API_KEY": settings.fireworks_api_key,
        "NEXUS_API_KEY": settings.nexus_api_key,
        "ANTHROPIC_API_KEY": settings.anthropic_api_key,
    }
    env_name = {"nexus": "NEXUS_API_KEY", "anthropic": "ANTHROPIC_API_KEY"}.get(
        args.command, "FIREWORKS_API_KEY"
    )
    key = credentials[env_name]
    if not key:
        print(f"Set {env_name} in the environment or local .env.", file=sys.stderr)
        return 2

    def emit(line: str) -> None:
        # A provider can echo arbitrary strings in response metadata.
        for secret in sorted(filter(None, credentials.values()), key=len, reverse=True):
            line = line.replace(secret, "[redacted]")
        print("".join(char if char.isprintable() else "?" for char in line))

    if args.command == "anthropic":
        with anthropic.Anthropic(api_key=key, max_retries=0, timeout=120) as client:
            result = call_anthropic(client)
        report("anthropic", result, emit)
        return 0 if result.ok else 1

    with openai_client(key) as client:
        if args.command == "nexus":
            plain = call_openai(client, "auto", structured=False, no_reasoning=False)
            report("nexus auto (prompt only)", plain, emit)
            structured = call_openai(
                client, "auto", structured=True, no_reasoning=False
            )
            report("nexus auto (json_schema)", structured, emit)
            named = call_openai(
                client, NAMED_NEXUS_MODEL, structured=False, no_reasoning=False
            )
            report("nexus named (HTTP 403 expected for auto-only keys)", named, emit)
            return (
                0
                if plain.ok and structured.ok and (named.ok or named.http_status == 403)
                else 1
            )

        if args.command == "schema":
            result = call_openai(client, args.model, structured=True, no_reasoning=True)
            report("schema", result, emit)
            return 0 if result.ok else 1

        results = []
        for i in range(args.n):
            result = call_openai(
                client,
                args.model,
                structured=not args.prompt_only,
                no_reasoning=True,
                benchmark=True,
            )
            results.append(result)
            report(f"bench {i + 1}/{args.n}", result, emit)
        report_bench(results, emit)
        return 0 if all(result.ok for result in results) else 1


if __name__ == "__main__":
    # Never emit SDK debug logs, even if a user's environment enables them.
    logging.disable(logging.CRITICAL)
    sys.exit(main())
