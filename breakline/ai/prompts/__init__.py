"""Prompt assembly for the four strategist calls (AI §3)."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass

from breakline.contracts import Brief, Event, RunRecord
from breakline.impacts.metrics import BaselineState
from breakline.sites.sitepack import SitePack

from .history import HISTORY_TOKEN_CAP, history_block
from .site_context import site_context
from .strategists import STRATEGISTS, Strategist, get_strategist
from .system import system_prompt

TEMPERATURE = 0.8
JSON_ONLY = "Respond only with JSON matching the schema."

__all__ = [
    "HISTORY_TOKEN_CAP",
    "JSON_ONLY",
    "STRATEGISTS",
    "TEMPERATURE",
    "Prompt",
    "Strategist",
    "brief_line",
    "build_prompt",
    "get_strategist",
    "history_block",
    "max_tokens_for",
    "seed_for",
    "site_context",
    "system_prompt",
    "task_line",
]


@dataclass(frozen=True)
class Prompt:
    """The system prompt and user message, with the shared user prefix exposed."""

    system: str
    prefix: str
    user: str
    history_ids: tuple[str, ...] = ()


def brief_line(brief: Brief, site: SitePack) -> str:
    names = {area.id: area.name for area in site.manifest.areas}
    priority = ", ".join(names.get(area, area) for area in brief.priority_areas)
    event = site.events.get(brief.event_id)
    label = event.label if event is not None else brief.event_id
    line = (
        f"Budget £{brief.budget_gbp:,.0f}. "
        f"Priority areas: {priority or 'none'}. "
        f"Event: {label} (+{brief.climate_uplift_pct:g}% flow). "
        f"Constraints: no more than {brief.max_new_flooded_properties} properties "
        f"newly flooded; downstream rise ≤ {brief.max_downstream_rise_m:g} m. "
        f"Notes: {brief.notes}"
    )
    return line.rstrip()


def task_line(n: int) -> str:
    return (
        f"Return exactly {n} new schemes as JSON. Do not repeat an evaluated scheme. "
        "Each rationale: what it protects and why it should avoid the listed failures "
        "(≤ 300 characters)."
    )


def max_tokens_for(n: int) -> int:
    """Output token limit for one call requesting ``n`` schemes (AI §3)."""
    return 700 * n + 200


def seed_for(session_seed: int, round_number: int, strategist: int) -> int:
    """Stable Fireworks sampling seed for (session seed, round, strategist)."""
    payload = f"{session_seed}:{round_number}:{strategist}".encode()
    digest = hashlib.blake2b(payload, digest_size=8).digest()
    return int.from_bytes(digest, "big") & 0x7FFFFFFF


def build_prompt(
    *,
    site: SitePack,
    event: Event,
    base: BaselineState,
    brief: Brief,
    round_number: int,
    strategist: int,
    n: int,
    feedback: bool = True,
    top: Sequence[RunRecord] = (),
    last_round: Sequence[RunRecord] = (),
    history_token_cap: int = HISTORY_TOKEN_CAP,
) -> Prompt:
    """Build the system prompt and user message in the cached-prefix order."""
    system = system_prompt(site)
    context = site_context(site, event, base, brief)
    brief_text = brief_line(brief, site)
    prefix = f"{context}\n\n{brief_text}"
    chosen = get_strategist(strategist)
    strategist_text = f"STRATEGIST: {chosen.name}\n{chosen.instruction(site)}"
    history_text = ""
    if feedback and round_number > 1:
        history_text = history_block(
            top=top, last_round=last_round, token_cap=history_token_cap
        )
    parts = [prefix, strategist_text]
    if history_text:
        parts.append(history_text)
    parts.append(f"{JSON_ONLY}\n{task_line(n)}")
    # Only link IDs actually shown, not history entries trimmed by the cap.
    history_ids = tuple(
        json.loads(line)["id"]
        for line in history_text.split("\n")
        if line.startswith("{")
    )
    return Prompt(
        system=system, prefix=prefix, user="\n\n".join(parts), history_ids=history_ids
    )
