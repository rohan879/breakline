"""Read-only data routes for sites, sessions and the built index."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response
from pydantic import TypeAdapter

from breakline.config import get_settings
from breakline.contracts import DataIndex, SessionInfo, SiteSummary
from breakline.sites.sitepack import SITEPACKS_ROOT

router = APIRouter(prefix="/api/data")
_SESSION = TypeAdapter(SessionInfo)


def _validation(site_id: str) -> tuple[float | None, bool]:
    path = (
        Path(__file__).resolve().parents[2]
        / "bench"
        / "results"
        / f"validation_{site_id}.json"
    )
    if not path.is_file():
        return None, False
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None, False
    primary = data.get("primary_event")
    events = data.get("windows", {}).get("full", {}).get("events", [])
    event = next((item for item in events if item.get("event_id") == primary), None)
    csi = event.get("csi") if event else None
    return csi, csi is not None and csi >= 0.60


@router.get("/index.json")
async def index() -> DataIndex:
    sites: list[SiteSummary] = []
    for path in sorted(SITEPACKS_ROOT.glob("*/manifest.json")):
        try:
            manifest = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        site_id = manifest.get("site_id")
        if not site_id:
            continue
        csi, validated = _validation(site_id)
        sites.append(
            SiteSummary(
                site_id=site_id,
                name=manifest.get("name", site_id),
                river=manifest.get("river", ""),
                validated=validated,
                csi=csi,
            )
        )

    sessions = []
    sessions_root = get_settings().data_dir / "sessions"
    for path in sorted(sessions_root.glob("*/session.json")):
        try:
            sessions.append(_SESSION.validate_json(path.read_bytes()))
        except Exception:
            continue
    sessions.sort(key=lambda item: (item.created_utc, item.session_id))
    return DataIndex(sites=sites, sessions=sessions)


@router.get("/{path:path}")
async def data(path: str) -> Response:
    if path in {"", ".", ".."} or path.startswith(("../", "/")):
        raise HTTPException(status_code=404, detail="not found")

    if path.startswith("sites/"):
        site_id, separator, rest = path.removeprefix("sites/").partition("/")
        if not separator or site_id in {"", ".", ".."} or not rest:
            raise HTTPException(status_code=404, detail="not found")
        root = SITEPACKS_ROOT / site_id
        relative = Path(rest)
    elif path.startswith("sessions/"):
        session_id, separator, rest = path.removeprefix("sessions/").partition("/")
        if not separator or session_id in {"", ".", ".."} or not rest:
            raise HTTPException(status_code=404, detail="not found")
        root = get_settings().data_dir / "sessions" / session_id
        relative = Path(rest)
    else:
        raise HTTPException(status_code=404, detail="not found")

    try:
        target = (root / relative).resolve()
        target.relative_to(root.resolve())
    except (OSError, ValueError):
        raise HTTPException(status_code=404, detail="not found") from None
    if not target.is_file():
        raise HTTPException(status_code=404, detail="not found")
    media_type = "application/octet-stream" if target.name.endswith(".blf.gz") else None
    return Response(content=target.read_bytes(), media_type=media_type)
