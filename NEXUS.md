# Nexus and model use

How the team used Fireworks Nexus to build Breakline, which models the product calls at runtime, and the AI-assistance disclosure.

## How the team used Nexus

Every builder coded through Nexus Auto in their own coding agent for the whole build. Claude Code was connected to Nexus with `nexus claude on`, which sets the Fireworks base URL, a Nexus Auto model entry (`auto[1m]`) and a usage status line in the repository's local `.claude` settings. Codex was connected with `nexus codex on`, which writes a separate `nexus/auto` profile. Each builder took Analytics and Savings screenshots of their registered Nexus account at the end of each phase day and stored them privately (not in this repository). Nexus was used for building, not as a hidden dependency of the product: the proposer hot loop uses a Fireworks Platform key so app traffic does not consume the builders' Nexus allowance.

## Builders

**rohan879** — Built with Claude Code on Nexus Auto and, for some sessions, Claude Opus 5.5 through Nexus. Work included the engine build skeleton, the C++ kernel port and its ctypes wrapper, the parallel batch runner and frame codec, historical outline validation and hydraulic checks, the `verify` command, the performance pass, the 3D hero view, the LISFLOOD-FP footprint parity check, the Ironbridge second site, the NSGA-II and hybrid baselines, baseline templates, the EA defence-line compiler rules, cost calibration, cross-review fixes, and the public documentation. Second-model reviews of the engine warm-up fix and the Ironbridge site were done with Codex on a personal plan rather than Nexus. Analytics and Savings screenshots were stored privately on 16–19 December.

## Models used in the product

All model IDs and request settings below are taken from the code (`breakline/config.py`, `breakline/ai/clients.py`, `breakline/ai/prompts/`, `breakline/ai/nexus.py`, `breakline/session/loop.py`, `breakline/ai/pricing.py`) and from the `model_requested` / `model_served` fields in recorded session logs.

| Use | Provider and exact model ID | Request settings | Credential |
|---|---|---|---|
| **Proposer, hot loop** (4 strategist calls per round, 4 schemes per call) | Fireworks `accounts/fireworks/routers/deepseek-v4p1-flash-1214-ultrafast` | `response_format` JSON schema (`ProposerOutput`, strict); `reasoning_effort: "none"`; temperature 0.8; `max_tokens` 700·n + 200 (3000 for n = 4); streaming with usage; sampling seed derived from (session seed, round, strategist); header `x-session-affinity: <session_id>` | `FIREWORKS_API_KEY` |
| **Proposer fallbacks** | Fireworks `accounts/fireworks/routers/deepseek-v4p1-flash-1017-ultrafast`, then `accounts/fireworks/models/deepseek-v4p1-flash-1214` | Same settings; used on HTTP 404, 429 or 503 or after a second validation failure | `FIREWORKS_API_KEY` |
| **Standard speed-control arm** | Fireworks `accounts/fireworks/models/deepseek-v4p1-flash-1214` | Same Fireworks settings, with no fallbacks | `FIREWORKS_API_KEY` |
| **Frontier arm and escalation** | Anthropic `claude-opus-5-5` | `output_config` JSON schema (`ProposerOutput`) with `effort: "low"`; no `temperature`, `top_p` or `seed`; `max_tokens` 700·n + 200 + 4000; streaming; server-side fallback (`server-side-fallback-2026-07-01`, `fallbacks: "default"`) | `ANTHROPIC_API_KEY` |
| **Brief parsing** | Nexus `auto` (base URL `https://api.fireworks.ai/inference/v1`) | `max_tokens` 1000; no `response_format` (the compact `Brief` JSON schema is in the prompt); strict validation; served model returned in the response and shown as a badge in the UI | `NEXUS_API_KEY` |
| **Engineer's memo** (optional) | Nexus `auto` | `max_tokens` 1000; no `response_format` (`_MemoOutput` schema in the prompt); header `x-anthropic-api-key` carries `ANTHROPIC_API_KEY` so Nexus may route to a closed model; at most 250 words including the screening caveat; off by default (`BREAKLINE_ENABLE_NEXUS_MEMO=false`) | `NEXUS_API_KEY` and `ANTHROPIC_API_KEY` |

Round defaults are 8 rounds, 4 strategists, 4 schemes per call and verification of the top 4 schemes. Escalation is enabled on the Ultra-fast showcase arm and off in the benchmark arms: a strategist slot switches to `claude-opus-5-5` after two consecutive rounds with no improvement in which at least 2 of its schemes had a critical diagnostic or protected no properties, with at most 2 escalations per session.

The Fireworks model is priced at $0.375 input / $0.0075 cached input / $1.50 output per 1M tokens for the 1214 Ultra-fast router, $1.20 / $0.024 / $4.80 for the 1017 router, $0.15 / $0.003 / $0.60 for the standard model, and $4 / $0.20 / $20 for Claude Opus 5.5. Nexus calls are logged at $0 (included usage). The budget guard defaults are $1.50 per session for Fireworks arms, $4.00 for the frontier arm and $15 per provider per day.

In the recorded session logs, the Ultra-fast router was requested as `accounts/fireworks/routers/deepseek-v4p1-flash-1214-ultrafast` and the provider reported `model_served` as `accounts/fireworks/models/deepseek-v4p1-flash-1214` (the router reports its base model; billing uses the requested router). The standard arm requested and was served `accounts/fireworks/models/deepseek-v4p1-flash-1214`. Escalation entries requested `claude-opus-5-5`; the logs in this checkout recorded an empty `model_served` for those calls because `ANTHROPIC_API_KEY` was not set in the environment that ran them. Nexus brief-parsing calls are not part of the simulation session logs; their served model is returned by the API and shown in the UI.

## AI-assistance disclosure

The code, tests, prompts and documentation were written with coding agents (Claude Code and Codex) connected through Nexus Auto, which routes between open and closed models, and with Claude Opus 5.5 through Nexus for some sessions. Human team members set the direction, reviewed and merged the changes, and ran the builds and benchmarks. In the product, AI models are used at runtime for the scheme proposals (Fireworks DeepSeek V4.1 Flash Ultra-fast), brief parsing and the optional engineer's memo (Nexus Auto), and escalation to Claude Opus 5.5. Every logged simulation result can be re-simulated with `breakline verify`; proposals themselves cannot be regenerated exactly.
