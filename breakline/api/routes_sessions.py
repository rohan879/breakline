"""Session lifecycle, SSE replay and Nexus brief parsing routes."""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import TypeAdapter

from breakline.ai.clients import ConfigError, complete_json, require_provider_key
from breakline.config import get_settings
from breakline.contracts import (
    ArmConfig,
    Brief,
    BriefParseRequest,
    BriefParseResult,
    Health,
    SessionEvent,
    SessionInfo,
    SessionRequest,
)
from breakline.session.arms import LIVE_BASELINES, resolve_arm
from breakline.session.loop import run_session
from breakline.sites.sitepack import load

router = APIRouter(prefix="/api")

_EVENT = TypeAdapter(SessionEvent)
_TERMINAL = {"session.completed", "session.failed"}
BRIEF_SCHEMA = json.dumps(
    Brief.model_json_schema(), separators=(",", ":"), ensure_ascii=False
)


@dataclass
class _Active:
    session_id: str
    task: asyncio.Task | None
    info: SessionInfo
    cancel_requested: bool = False


ACTIVE: _Active | None = None


@router.get("/health")
async def health() -> Health:
    settings = get_settings()
    try:
        from breakline.engine._lib import find_library

        engine = find_library().is_file()
    except Exception:
        engine = False
    return Health(
        ok=engine,
        engine=engine,
        proposer_model=settings.proposer_model,
        fireworks=bool(settings.fireworks_api_key),
        anthropic=bool(settings.anthropic_api_key),
        nexus=bool(settings.nexus_api_key),
    )


def _new_info(request: SessionRequest, arm: ArmConfig) -> SessionInfo:
    return SessionInfo(
        session_id=uuid.uuid4().hex,
        created_utc=datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        site_id=request.brief.site_id,
        brief=request.brief,
        arm=arm,
        status="running",
        title=request.title,
    )


def _clear_active(task: asyncio.Task) -> None:
    global ACTIVE
    if ACTIVE is not None and ACTIVE.task is task:
        ACTIVE = None


@router.post("/sessions", status_code=201)
async def start_session(request: SessionRequest) -> SessionInfo:
    global ACTIVE
    if ACTIVE is not None:
        raise HTTPException(status_code=409, detail="a session is already running")
    site_id = request.brief.site_id
    if not site_id or not all(c.isalnum() or c in "_-" for c in site_id):
        raise HTTPException(status_code=422, detail="invalid site ID")
    try:
        site = load(site_id)
    except (FileNotFoundError, ValueError):
        raise HTTPException(status_code=422, detail="invalid site ID") from None
    if request.brief.event_id not in site.events:
        raise HTTPException(status_code=422, detail="invalid event ID")
    settings = get_settings()
    arm = resolve_arm(request.arm, settings)
    if arm.arm_id in LIVE_BASELINES:
        if arm.rounds < 1:
            raise HTTPException(status_code=422, detail="invalid round count")
    else:
        if arm.provider not in ("fireworks", "anthropic") or not arm.proposer_model:
            raise HTTPException(
                status_code=422,
                detail="session requires an AI arm and a proposer model",
            )
        try:
            require_provider_key(arm.provider, settings)
        except ConfigError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from None
    info = _new_info(request, arm)
    active = _Active(session_id=info.session_id, task=None, info=info)
    ACTIVE = active
    ready = asyncio.Event()
    task = asyncio.create_task(
        run_session(
            request,
            settings.data_dir / "sessions",
            info=info,
            started=ready.set,
            cancelled=lambda: active.cancel_requested,
        )
    )
    active.task = task
    task.add_done_callback(_clear_active)
    waiter = asyncio.create_task(ready.wait())
    _done, pending = await asyncio.wait(
        {waiter, task}, return_when=asyncio.FIRST_COMPLETED
    )
    if ready.is_set():
        if waiter in pending:
            waiter.cancel()
            await asyncio.gather(waiter, return_exceptions=True)
        return info
    if waiter in pending:
        waiter.cancel()
        await asyncio.gather(waiter, return_exceptions=True)
    try:
        await task
    except Exception as exc:
        _clear_active(task)
        raise HTTPException(status_code=422, detail=str(exc)) from None
    return info


def _read_events(directory: Path) -> tuple[list[SessionEvent], bool]:
    path = directory / "events.jsonl"
    events = [_EVENT.validate_json(line) for line in path.read_bytes().splitlines()]
    return events, bool(events and events[-1].type in _TERMINAL)


async def _sse(directory: Path):
    sent = 0
    last_output = time.monotonic()
    while True:
        try:
            events, terminal = _read_events(directory)
        except FileNotFoundError:
            raise HTTPException(status_code=404, detail="not found") from None
        # A baseline worker appends the terminal event just before it commits
        # session.json. Don't let a client race that final status update.
        active = ACTIVE
        if terminal and active and active.session_id == directory.name and active.task:
            await asyncio.wait({active.task})
        for event in events[sent:]:
            yield f"data: {event.model_dump_json()}\n\n"
            last_output = time.monotonic()
        sent = len(events)
        if terminal:
            return
        if time.monotonic() - last_output >= 15.0:
            yield ": heartbeat\n\n"
            last_output = time.monotonic()
        await asyncio.sleep(0.25)


@router.get("/sessions/{session_id}/stream")
async def stream_session(session_id: str) -> StreamingResponse:
    if session_id in {"", ".", ".."} or any(c in session_id for c in "/\\:"):
        raise HTTPException(status_code=404, detail="not found")
    directory = get_settings().data_dir / "sessions" / session_id
    if not (directory / "session.json").is_file():
        raise HTTPException(status_code=404, detail="not found")
    return StreamingResponse(
        _sse(directory),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store"},
    )


@router.post("/sessions/{session_id}/cancel")
async def cancel_session(session_id: str) -> SessionInfo:
    if session_id in {"", ".", ".."} or any(c in session_id for c in "/\\:"):
        raise HTTPException(status_code=404, detail="not found")
    if ACTIVE is not None and ACTIVE.session_id == session_id:
        ACTIVE.cancel_requested = True
        return ACTIVE.info
    directory = get_settings().data_dir / "sessions" / session_id
    path = directory / "session.json"
    if not path.is_file():
        raise HTTPException(status_code=404, detail="not found")
    try:
        return SessionInfo.model_validate_json(path.read_bytes())
    except (OSError, ValueError):
        raise HTTPException(status_code=404, detail="not found") from None


@router.post("/brief/parse")
async def parse_brief(request: BriefParseRequest) -> BriefParseResult:
    settings = get_settings()
    try:
        site = load(request.site_id)
    except (FileNotFoundError, ValueError):
        raise HTTPException(status_code=422, detail="invalid site ID") from None
    try:
        require_provider_key("nexus", settings)
    except ConfigError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from None
    system = (
        "Parse the flood-defence brief request into the Breakline Brief JSON schema. "
        "Use the requested site_id and choose an event_id that exists for that site. "
        f"Respond only with JSON matching the schema.\nSchema: {BRIEF_SCHEMA}"
    )
    events = ", ".join(sorted(site.events))
    user = (
        f"site_id: {request.site_id}\navailable_event_ids: {events}\n\n{request.text}"
    )
    result = await complete_json(
        "nexus",
        "auto",
        system,
        user,
        Brief,
        max_tokens=1000,
        session_id="brief-parse",
    )
    if result.parsed is None or not result.call.ok:
        raise HTTPException(
            status_code=502, detail=result.call.error or "brief parsing failed"
        )
    parsed = result.parsed
    if not isinstance(parsed, Brief):
        raise HTTPException(
            status_code=502, detail="brief parser returned invalid JSON"
        )
    if parsed.site_id != request.site_id:
        raise HTTPException(
            status_code=502, detail="brief parser returned a different site"
        )
    if parsed.event_id not in site.events:
        raise HTTPException(
            status_code=502, detail="brief parser returned an unknown event"
        )
    return BriefParseResult(brief=parsed, served_model=result.call.model_served)
