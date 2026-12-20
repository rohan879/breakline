"""Read-only data routes for sites, sessions and the built index."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response
from pydantic import TypeAdapter

from breakline.config import get_settings
from breakline.contracts import DataIndex, SessionInfo, SiteSummary
from breakline.session.index import build_index, site_summary
from breakline.sites.sitepack import SITEPACKS_ROOT

router = APIRouter(prefix="/api/data")
_SESSION = TypeAdapter(SessionInfo)


@router.get("/index.json")
async def index() -> DataIndex:
    sites: list[SiteSummary] = []
    for path in sorted(SITEPACKS_ROOT.glob("*/manifest.json")):
        try:
            manifest = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(manifest, dict):
            continue
        site_id = manifest.get("site_id")
        if not site_id:
            continue
        sites.append(site_summary(site_id, manifest))

    sessions = []
    sessions_root = get_settings().data_dir / "sessions"
    for path in sorted(sessions_root.glob("*/session.json")):
        try:
            sessions.append(_SESSION.validate_json(path.read_bytes()))
        except Exception:
            continue
    return build_index(sites, sessions)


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
