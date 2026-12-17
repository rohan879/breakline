from typing import Literal

import pytest
from pydantic import BaseModel, TypeAdapter, ValidationError

from breakline.contracts import ArmConfig, Brief, SessionEvent, SessionInfo
from breakline.session import store

EVENT = TypeAdapter(SessionEvent)


class Started(BaseModel):
    type: Literal["round.started"] = "round.started"
    round: int


def test_writer_flushes_ordered_events_and_persists_status(tmp_path, monkeypatch):
    clock = iter([100.0, 100.25, 101.5])
    monkeypatch.setattr(store, "monotonic", lambda: next(clock))
    info = SessionInfo(
        session_id="example",
        created_utc="2026-12-17T00:00:00Z",
        site_id="tiny",
        brief=Brief(site_id="tiny", event_id="synth", budget_gbp=2e6),
        arm=ArmConfig(arm_id="fixture"),
        status="running",
    )
    writer = store.SessionWriter(tmp_path, info)
    session = tmp_path / "example"
    meta = session / "session.json"
    assert SessionInfo.model_validate_json(meta.read_bytes()) == info
    event = writer.emit(Started(round=1))
    log = session / "events.jsonl"
    assert EVENT.validate_json(log.read_bytes()) == event
    writer.emit(Started(round=2))
    restored = [EVENT.validate_json(line) for line in log.read_bytes().splitlines()]
    assert [(e.seq, e.t, e.round) for e in restored] == [(0, 0.25, 1), (1, 1.5, 2)]

    path = writer.write_frames("v-b-nothing", b"frame bytes")
    assert path == "runs/v-b-nothing.blf.gz"
    assert (session / path).read_bytes() == b"frame bytes"
    with pytest.raises(ValueError):
        writer.write_frames("../escape", b"not written")
    with pytest.raises(ValidationError):
        writer.set_status("unknown")
    writer.set_status("cancelled")
    assert SessionInfo.model_validate_json(meta.read_bytes()) == info.model_copy(
        update={"status": "cancelled"}
    )
    assert info.status == "running"
    with pytest.raises(FileExistsError):
        store.SessionWriter(tmp_path, info)
