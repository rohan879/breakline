"""Write the session metadata, append-only event log and replay frames."""

from pathlib import Path
from time import monotonic

from pydantic import BaseModel, TypeAdapter

from breakline.contracts import SessionEvent, SessionInfo

_EVENT = TypeAdapter(SessionEvent)


def _path_segment(value: str) -> str:
    if value in {"", ".", ".."} or any(c in value for c in "/\\:\0"):
        raise ValueError(f"not a file path segment: {value!r}")
    return value


class SessionWriter:
    def __init__(self, root: Path, info: SessionInfo):
        """Create a new session in root (normally var/sessions)."""
        self._dir = root / _path_segment(info.session_id)
        self._dir.mkdir(parents=True, exist_ok=False)
        self._start = monotonic()
        self._seq = 0
        (self._dir / "runs").mkdir()
        (self._dir / "events.jsonl").touch()
        self._info = info
        self._write_info(info)

    def _write_info(self, info: SessionInfo) -> None:
        temp = self._dir / "session.json.tmp"
        temp.write_text(info.model_dump_json(indent=2) + "\n", encoding="utf-8")
        temp.replace(self._dir / "session.json")

    def emit(self, event_without_seq_t: BaseModel) -> SessionEvent:
        data = event_without_seq_t.model_dump()
        data.update(seq=self._seq, t=monotonic() - self._start)
        event = _EVENT.validate_python(data)
        with (self._dir / "events.jsonl").open("ab") as log:
            log.write(_EVENT.dump_json(event) + b"\n")
            log.flush()
        self._seq += 1
        return event

    def write_frames(self, run_id: str, data: bytes) -> str:
        path = f"runs/{_path_segment(run_id)}.blf.gz"
        (self._dir / path).write_bytes(data)
        return path

    def set_status(self, status: str) -> None:
        info = SessionInfo.model_validate(self._info.model_dump() | {"status": status})
        self._write_info(info)
        self._info = info
