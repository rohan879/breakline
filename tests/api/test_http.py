import asyncio
import json
import re
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import TypeAdapter

from breakline.api import routes_data, routes_runs, routes_sessions
from breakline.api.app import app
from breakline.ai import nexus
from breakline.ai.clients import LlmResult
from breakline.config import Settings
from breakline.contracts import (
    ArmConfig,
    Brief,
    LlmCall,
    ProposerOutput,
    RunRecord,
    Scheme,
    SchemeOrigin,
    SessionEvent,
    SessionInfo,
    SessionRequest,
)
from breakline.session import loop as session_loop


FIXTURE_SESSION = Path("tests/fixtures/sessions/tiny-fixture")
EVENT_ADAPTER = TypeAdapter(SessionEvent)


def request(arm_id: str = "fixture", **arm_kwargs: Any) -> SessionRequest:
    return SessionRequest(
        brief=Brief(site_id="tiny", event_id="synth", budget_gbp=2_000_000),
        arm=ArmConfig(arm_id=arm_id, **arm_kwargs),
        title="API session",
    )


@pytest.fixture
def data_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "var"
    (root / "sessions").mkdir(parents=True)
    (root / "sessions" / "tiny-fixture").mkdir()
    for name in ("session.json", "events.jsonl"):
        (root / "sessions" / "tiny-fixture" / name).write_bytes(
            (FIXTURE_SESSION / name).read_bytes()
        )
    runs = root / "sessions" / "tiny-fixture" / "runs"
    runs.mkdir()
    for path in (FIXTURE_SESSION / "runs").glob("*.blf.gz"):
        (runs / path.name).write_bytes(path.read_bytes())
    settings = Settings(_env_file=None, data_dir=root)
    for module in (routes_data, routes_runs, routes_sessions):
        monkeypatch.setattr(module, "get_settings", lambda: settings)
    return root


@pytest.fixture(autouse=True)
def reset_server_state(monkeypatch: pytest.MonkeyPatch):
    routes_sessions.ACTIVE = None
    routes_runs._BASELINES.clear()
    yield
    routes_sessions.ACTIVE = None
    routes_runs._BASELINES.clear()


@pytest.mark.asyncio
async def test_health_and_data_routes(data_root: Path) -> None:
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        health = await client.get("/api/health")
        assert health.status_code == 200
        assert health.json() == {
            "ok": True,
            "engine": True,
            "proposer_model": "accounts/fireworks/routers/deepseek-v4p1-flash-1214-ultrafast",
            "fireworks": False,
            "anthropic": False,
            "nexus": False,
        }

        manifest = await client.get("/api/data/sites/tiny/manifest.json")
        assert manifest.status_code == 200
        assert manifest.json()["site_id"] == "tiny"

        replay = await client.get(
            "/api/data/sessions/tiny-fixture/runs/b-nothing.blf.gz"
        )
        assert replay.status_code == 200
        assert replay.headers["content-type"] == "application/octet-stream"
        assert "content-encoding" not in replay.headers

        index = await client.get("/api/data/index.json")
        assert index.status_code == 200
        body = index.json()
        sites = {site["site_id"]: site for site in body["sites"]}
        assert sites["tiny"] == {
            "site_id": "tiny",
            "name": "Tiny",
            "river": "Synthetic",
            "validated": False,
            "csi": None,
        }
        assert sites["bewdley"] == {
            "site_id": "bewdley",
            "name": "Bewdley",
            "river": "River Severn",
            "validated": True,
            "csi": 0.8260068439062911,
        }
        assert [session["session_id"] for session in body["sessions"]] == [
            "tiny-fixture"
        ]

        missing = await client.get("/api/data/sites/tiny/not-there.json")
        assert missing.status_code == 404
        assert missing.json() == {"detail": "not found"}


@pytest.mark.asyncio
async def test_sse_replays_finished_session_and_ends(data_root: Path) -> None:
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        async with client.stream(
            "GET", "/api/sessions/tiny-fixture/stream"
        ) as response:
            assert response.status_code == 200
            assert response.headers["content-type"].startswith("text/event-stream")
            text = ""
            async for chunk in response.aiter_text():
                text += chunk

    data_lines = [line[6:] for line in text.splitlines() if line.startswith("data: ")]
    events = [EVENT_ADAPTER.validate_json(line) for line in data_lines]
    assert [event.seq for event in events] == list(range(len(events)))
    assert events[0].type == "session.started"
    assert events[-1].type == "session.completed"
    assert text.endswith("\n\n")


@pytest.mark.asyncio
async def test_start_session_and_reject_concurrent_start(
    data_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    entered = asyncio.Event()
    release = asyncio.Event()
    monkeypatch.setattr(
        routes_sessions, "require_provider_key", lambda provider, settings: "key"
    )

    async def fake_run_session(
        request: SessionRequest, store: Path, *, info, started, cancelled, allow_memo
    ):
        assert store == data_root / "sessions"
        assert request.title == "API session"
        assert info.session_id
        assert allow_memo is True
        assert callable(cancelled) and not cancelled()
        started()
        entered.set()
        await release.wait()
        return info.session_id

    monkeypatch.setattr(routes_sessions, "run_session", fake_run_session)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        first_task = asyncio.create_task(
            client.post(
                "/api/sessions",
                json=request(arm_id="ultrafast", rounds=1, strategists=1).model_dump(
                    mode="json"
                ),
            )
        )
        await asyncio.wait_for(entered.wait(), timeout=2)
        conflict = await client.post(
            "/api/sessions",
            json=request(arm_id="ultrafast", rounds=1, strategists=1).model_dump(
                mode="json"
            ),
        )
        assert conflict.status_code == 409
        assert conflict.json() == {"detail": "a session is already running"}
        release.set()
        first = await asyncio.wait_for(first_task, timeout=2)

    assert first.status_code == 201
    assert first.json()["status"] == "running"
    assert first.json()["title"] == "API session"
    for _ in range(20):
        if routes_sessions.ACTIVE is None:
            break
        await asyncio.sleep(0.01)
    assert routes_sessions.ACTIVE is None


@pytest.mark.asyncio
async def test_cancel_running_session(
    data_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    entered = asyncio.Event()
    release = asyncio.Event()
    monkeypatch.setattr(
        routes_sessions, "require_provider_key", lambda provider, settings: "key"
    )

    async def fake_run_session(
        request: SessionRequest, store: Path, *, info, started, cancelled, allow_memo
    ):
        started()
        entered.set()
        await release.wait()
        assert cancelled()
        return info.session_id

    monkeypatch.setattr(routes_sessions, "run_session", fake_run_session)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        start_task = asyncio.create_task(
            client.post(
                "/api/sessions",
                json=request(arm_id="ultrafast", rounds=1, strategists=1).model_dump(
                    mode="json"
                ),
            )
        )
        await asyncio.wait_for(entered.wait(), timeout=2)
        assert routes_sessions.ACTIVE is not None
        session_id = routes_sessions.ACTIVE.session_id
        cancelled = await client.post(f"/api/sessions/{session_id}/cancel")
        assert cancelled.status_code == 200
        assert cancelled.json()["session_id"] == session_id
        release.set()
        start = await asyncio.wait_for(start_task, timeout=2)
        assert start.status_code == 201

    missing = httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    )
    response = await missing.post("/api/sessions/not-there/cancel")
    await missing.aclose()
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_cancel_stops_real_loop_after_current_round(
    data_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = Settings(
        _env_file=None,
        data_dir=data_root,
        fireworks_api_key="unit-test-key",
    )
    monkeypatch.setattr(routes_sessions, "get_settings", lambda: settings)
    monkeypatch.setattr(session_loop, "get_settings", lambda: settings)

    provider_called = asyncio.Event()
    allow_provider_return = asyncio.Event()
    provider_calls = 0
    parsed = ProposerOutput.model_validate(
        {
            "schemes": [
                {
                    "label": "East wall",
                    "rationale": "A wall",
                    "elements": [
                        {
                            "kind": "wall",
                            "bank": "right",
                            "setback_m": 0,
                            "from_ch_m": 80,
                            "to_ch_m": 112,
                            "crest_m_aod": 19,
                        }
                    ],
                }
            ]
        }
    )

    async def fake_complete_json(provider, model, system, user, schema, **kwargs):
        nonlocal provider_calls
        assert provider == "fireworks" and schema is ProposerOutput
        provider_calls += 1
        provider_called.set()
        await allow_provider_return.wait()
        return LlmResult(
            parsed,
            parsed.model_dump_json(),
            LlmCall(
                provider=provider,
                model_requested=model,
                model_served=model,
                latency_s=0.01,
                tokens_in=1,
                tokens_out=1,
                cost_usd=0,
                ok=True,
                error=None,
            ),
        )

    monkeypatch.setattr(session_loop, "complete_json", fake_complete_json)
    body = request(
        arm_id="ultrafast",
        rounds=2,
        strategists=1,
        schemes_per_call=1,
        verify_top=1,
        seed=17,
    ).model_dump(mode="json")

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        started = await client.post("/api/sessions", json=body)
        assert started.status_code == 201
        session_id = started.json()["session_id"]
        await asyncio.wait_for(provider_called.wait(), timeout=10)
        active = routes_sessions.ACTIVE
        assert active is not None and active.task is not None
        cancelled = await client.post(f"/api/sessions/{session_id}/cancel")
        assert cancelled.status_code == 200
        allow_provider_return.set()
        await asyncio.wait_for(active.task, timeout=15)

    directory = data_root / "sessions" / session_id
    events = [
        EVENT_ADAPTER.validate_json(line)
        for line in (directory / "events.jsonl").read_bytes().splitlines()
    ]
    info = SessionInfo.model_validate_json((directory / "session.json").read_bytes())
    assert provider_calls == 1
    assert not any(
        event.type == "round.started" and event.round == 2 for event in events
    )
    assert not any(event.type == "verification.started" for event in events)
    assert events[-1].type == "session.completed"
    assert events[-1].cancelled is True
    assert info.status == "cancelled"


@pytest.mark.parametrize(
    ("arm_id", "missing", "other_secret"),
    [
        ("ultrafast", "FIREWORKS_API_KEY", "anthropic-secret-value"),
        ("frontier", "ANTHROPIC_API_KEY", "fireworks-secret-value"),
    ],
)
@pytest.mark.asyncio
async def test_start_session_requires_provider_credentials(
    data_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    arm_id: str,
    missing: str,
    other_secret: str,
) -> None:
    settings = Settings(
        _env_file=None,
        data_dir=data_root,
        fireworks_api_key=None if missing == "FIREWORKS_API_KEY" else other_secret,
        anthropic_api_key=None if missing == "ANTHROPIC_API_KEY" else other_secret,
    )
    monkeypatch.setattr(routes_sessions, "get_settings", lambda: settings)
    before = set((data_root / "sessions").iterdir())

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            "/api/sessions",
            json=request(arm_id=arm_id, rounds=1, strategists=1).model_dump(
                mode="json"
            ),
        )

    assert response.status_code == 503
    assert response.json() == {
        "detail": f"{missing} is not set; add it to the environment or local .env"
    }
    assert other_secret not in response.text
    assert set((data_root / "sessions").iterdir()) == before
    assert routes_sessions.ACTIVE is None


@pytest.mark.asyncio
async def test_start_session_rejects_unknown_event(data_root: Path) -> None:
    body = request().model_dump(mode="json")
    body["brief"]["event_id"] = "not-an-event"
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post("/api/sessions", json=body)
    assert response.status_code == 422
    assert response.json() == {"detail": "invalid event ID"}
    assert routes_sessions.ACTIVE is None


@pytest.mark.asyncio
async def test_single_run_uses_and_caches_baseline(
    data_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class FakeBaseline:
        pass

    baseline_calls: list[tuple[str, str, str, float]] = []
    base = FakeBaseline()
    record = RunRecord(
        run_id="r0",
        scheme=Scheme(
            scheme_id="user",
            label="User scheme",
            origin=SchemeOrigin(kind="user"),
        ),
        event_id="synth",
        window="screen",
        simulated=True,
        metrics=None,
    )

    def fake_run_baseline(site, event, window, uplift_pct, **kwargs):
        baseline_calls.append(
            (site.manifest.site_id, event.event_id, window, uplift_pct)
        )
        return record, b"baseline-data", base

    def fake_evaluate_schemes(site, brief, event, window, schemes, used_base, **kwargs):
        assert used_base is base
        assert len(schemes) == 1
        yield record.model_copy(update={"run_id": kwargs["run_ids"][0]}), b"frame-data"

    monkeypatch.setattr(routes_runs, "run_baseline", fake_run_baseline)
    monkeypatch.setattr(routes_runs, "evaluate_schemes", fake_evaluate_schemes)

    body = {
        "site_id": "tiny",
        "event_id": "synth",
        "window": "screen",
        "climate_uplift_pct": 0.0,
        "scheme": {
            "scheme_id": "user",
            "label": "User scheme",
            "origin": {"kind": "user"},
        },
        "brief": None,
    }
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        first = await client.post("/api/runs", json=body)
        second = await client.post("/api/runs", json=body)

    assert first.status_code == 200
    assert second.status_code == 200
    first_body = first.json()
    second_body = second.json()
    assert re.fullmatch(r"u-\d{8}T\d{6}-[0-9a-f]{4}", first_body["run_id"])
    assert re.fullmatch(r"u-\d{8}T\d{6}-[0-9a-f]{4}", second_body["run_id"])
    assert (
        first_body["frames_file"]
        == f"sessions/adhoc/runs/{first_body['run_id']}.blf.gz"
    )
    assert (
        data_root / "sessions" / "adhoc" / "runs" / Path(first_body["frames_file"]).name
    ).read_bytes() == b"frame-data"
    assert len(baseline_calls) == 1


@pytest.mark.asyncio
async def test_brief_parse_uses_nexus(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        routes_sessions, "require_provider_key", lambda provider, settings: "key"
    )
    brief = Brief(site_id="tiny", event_id="synth", budget_gbp=2_000_000)
    expected_schema = json.dumps(
        Brief.model_json_schema(), separators=(",", ":"), ensure_ascii=False
    )

    async def fake_complete_json(provider, model, system, user, schema, **kwargs):
        assert provider == "nexus" and model == "auto" and schema is Brief
        assert "available_event_ids: synth" in user
        assert "Protect tiny" in user
        assert "Respond only with JSON matching the schema" in user
        assert not kwargs.get("extra_headers")
        assert f"Schema: {expected_schema}" in system
        call = LlmCall(
            provider="nexus",
            model_requested="auto",
            model_served="deepseek-v4p1-flash-1214-ultrafast",
            latency_s=0,
            tokens_in=1,
            tokens_out=1,
            cost_usd=0,
            ok=True,
            error=None,
        )
        return LlmResult(brief, brief.model_dump_json(), call)

    monkeypatch.setattr(nexus, "complete_json", fake_complete_json)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            "/api/brief/parse", json={"site_id": "tiny", "text": "Protect tiny"}
        )
    assert response.status_code == 200
    body = response.json()
    assert body["brief"]["site_id"] == "tiny"
    assert body["served_model"] == "deepseek-v4p1-flash-1214-ultrafast"


@pytest.mark.parametrize(
    ("parsed", "detail"),
    [
        (
            Brief(site_id="bewdley", event_id="nov2000", budget_gbp=2_000_000),
            "brief parser returned a different site",
        ),
        (
            Brief(site_id="tiny", event_id="not-an-event", budget_gbp=2_000_000),
            "brief parser returned an unknown event",
        ),
    ],
)
@pytest.mark.asyncio
async def test_brief_parse_rejects_invalid_provider_result(
    monkeypatch: pytest.MonkeyPatch, parsed: Brief, detail: str
) -> None:
    monkeypatch.setattr(
        routes_sessions, "require_provider_key", lambda provider, settings: "key"
    )

    async def fake_complete_json(provider, model, system, user, schema, **kwargs):
        call = LlmCall(
            provider="nexus",
            model_requested="auto",
            model_served="auto",
            latency_s=0,
            tokens_in=1,
            tokens_out=1,
            cost_usd=0,
            ok=True,
            error=None,
        )
        return LlmResult(parsed, parsed.model_dump_json(), call)

    monkeypatch.setattr(nexus, "complete_json", fake_complete_json)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            "/api/brief/parse", json={"site_id": "tiny", "text": "Protect tiny"}
        )
    assert response.status_code == 502
    assert response.json() == {"detail": detail}


@pytest.mark.asyncio
async def test_brief_parse_requires_nexus(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = Settings(_env_file=None, data_dir=Path("var"))
    monkeypatch.setattr(routes_sessions, "get_settings", lambda: settings)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            "/api/brief/parse", json={"site_id": "tiny", "text": "Protect tiny"}
        )
    assert response.status_code == 503


@pytest.mark.asyncio
async def test_request_validation_errors_are_strings_without_input(
    data_root: Path,
) -> None:
    body = request(arm_id="ultrafast").model_dump(mode="json")
    body["brief"]["budget_gbp"] = 0
    body["brief"]["notes"] = "TOP-SECRET-INPUT"
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post("/api/sessions", json=body)
    assert response.status_code == 422
    assert response.json() == {
        "detail": "brief.budget_gbp: Input should be greater than 0"
    }
    assert "TOP-SECRET-INPUT" not in response.text


@pytest.mark.asyncio
async def test_nexus_health_reports_key_presence_without_a_call(monkeypatch):
    settings = Settings(_env_file=None, nexus_api_key="fake-nexus-key")
    monkeypatch.setattr(routes_sessions, "get_settings", lambda: settings)

    async def unexpected_call(*args, **kwargs):
        pytest.fail("health must not call Nexus")

    monkeypatch.setattr(nexus, "complete_json", unexpected_call)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get("/api/health")
    assert response.status_code == 200 and response.json()["nexus"] is True
    assert "fake-nexus-key" not in response.text


@pytest.mark.asyncio
@pytest.mark.parametrize("arm", ["random", "nsga"])
async def test_live_baseline_session(data_root, monkeypatch, arm):
    from breakline.validation.verify import verify_session

    def forbidden(*args, **kwargs):
        pytest.fail("a baseline must never request provider credentials")

    monkeypatch.setattr(routes_sessions, "require_provider_key", forbidden)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            "/api/sessions", json=request(arm, rounds=1, seed=7).model_dump()
        )
        assert response.status_code == 201, response.text
        info = SessionInfo.model_validate(response.json())
        assert info.title == "API session"
        assert info.arm.provider == "none" and info.arm.proposer_model is None
        assert info.arm.seed == 7 and info.arm.rounds == 1
        assert info.arm.max_session_usd == 0 and not info.arm.escalation
        assert info.arm.strategists * info.arm.schemes_per_call == 16
        sid = info.session_id
        stream = await asyncio.wait_for(
            client.get(f"/api/sessions/{sid}/stream"), timeout=120
        )
        events = [
            EVENT_ADAPTER.validate_json(line[6:])
            for line in stream.text.splitlines()
            if line.startswith("data: ")
        ]
        assert events[0].session == info
        assert [e.seq for e in events] == list(range(len(events)))
        runs = [e.record for e in events if e.type == "run.completed"]
        assert (
            len(
                [
                    r
                    for r in runs
                    if r.window == "screen" and r.simulated and r.run_id != "b-nothing"
                ]
            )
            == 16
        )
        assert "v-b-nothing" in {r.run_id for r in runs}
        assert events[-1].type == "session.completed" and not events[-1].cancelled
        assert events[-1].totals.llm_calls == 0 and events[-1].totals.cost_usd == {}
        directory = data_root / "sessions" / sid
        assert (
            json.loads((directory / "session.json").read_text())["status"]
            == "completed"
        )
        assert verify_session(directory)["ok"]


@pytest.mark.asyncio
@pytest.mark.parametrize("arm", ["random", "nsga"])
async def test_baseline_cancel_and_exclusion(data_root, monkeypatch, arm):
    from threading import Event
    from breakline.baselines.common import BaselineSession

    entered = Event()
    release = Event()
    original = BaselineSession.end_round

    def block(self, *args):
        original(self, *args)
        entered.set()
        assert release.wait(timeout=30)

    monkeypatch.setattr(BaselineSession, "end_round", block)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        body = request(arm, rounds=2).model_dump()
        try:
            response = await client.post("/api/sessions", json=body)
            assert response.status_code == 201, response.text
            sid = response.json()["session_id"]
            assert await asyncio.to_thread(entered.wait, 90)
            assert (await client.post("/api/sessions", json=body)).status_code == 409
            assert (await client.post(f"/api/sessions/{sid}/cancel")).status_code == 200
        finally:
            release.set()
        stream = await asyncio.wait_for(
            client.get(f"/api/sessions/{sid}/stream"), timeout=30
        )
        events = [
            EVENT_ADAPTER.validate_json(line[6:])
            for line in stream.text.splitlines()
            if line.startswith("data: ")
        ]
        assert [e.round for e in events if e.type == "round.started"] == [1]
        assert not any(e.type == "verification.started" for e in events)
        assert events[-1].type == "session.completed" and events[-1].cancelled
        assert (
            json.loads((data_root / "sessions" / sid / "session.json").read_text())[
                "status"
            ]
            == "cancelled"
        )


@pytest.mark.asyncio
@pytest.mark.parametrize("arm", ["random", "nsga"])
async def test_baseline_invalid_round_count(data_root, arm):
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        before = set((data_root / "sessions").iterdir())
        response = await client.post(
            "/api/sessions", json=request(arm, rounds=0).model_dump()
        )
        assert response.status_code == 422
        assert set((data_root / "sessions").iterdir()) == before


@pytest.mark.asyncio
async def test_terminal_stream_waits_for_active_writer(data_root):
    directory = data_root / "sessions" / "tiny-fixture"
    info = SessionInfo.model_validate_json((directory / "session.json").read_bytes())
    release = asyncio.Event()
    task = asyncio.create_task(release.wait())
    routes_sessions.ACTIVE = routes_sessions._Active(
        session_id=info.session_id, task=task, info=info
    )

    async def collect():
        return [chunk async for chunk in routes_sessions._sse(directory)]

    stream = asyncio.create_task(collect())
    try:
        await asyncio.sleep(0)
        assert not stream.done()
    finally:
        release.set()
        await task
        chunks = await stream
    assert "session.completed" in chunks[-1]


@pytest.mark.asyncio
async def test_baseline_failure_is_terminal(data_root, monkeypatch):
    from breakline.baselines.common import BaselineSession

    def fail(self):
        raise RuntimeError("offline simulator failed")

    monkeypatch.setattr(BaselineSession, "screen_nothing", fail)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            "/api/sessions", json=request("nsga", rounds=1).model_dump()
        )
        assert response.status_code == 201
        sid = response.json()["session_id"]
        stream = await asyncio.wait_for(
            client.get(f"/api/sessions/{sid}/stream"), timeout=15
        )
        events = [
            EVENT_ADAPTER.validate_json(line[6:])
            for line in stream.text.splitlines()
            if line.startswith("data: ")
        ]
        assert [event.type for event in events] == ["session.started", "session.failed"]
        assert (
            json.loads((data_root / "sessions" / sid / "session.json").read_text())[
                "status"
            ]
            == "failed"
        )
