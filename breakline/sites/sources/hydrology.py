"""EA Hydrology flow and level fetcher (SITES §2, §4 step 8)."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
from typing import Any

import httpx

from breakline.sites.sources import (
    cfg_get,
    is_cached,
    write_json,
    write_meta,
)

READINGS_URL = (
    "https://environment.data.gov.uk/hydrology/id/measures/{measure_id}/readings"
)
PAGE_LIMIT = 5000
SEARCH_PAD_DAYS = 3
MAX_PAGES = 1000


def _fetch_readings(
    measure_id: str, start: date, end: date
) -> tuple[list[dict[str, Any]], dict[str, Any], str]:
    """Fetch every 15-min reading for one measure between start and end."""
    base = READINGS_URL.format(measure_id=measure_id)
    items: list[dict[str, Any]] = []
    meta: dict[str, Any] = {}
    first_url = ""
    offset = 0
    for _ in range(MAX_PAGES):
        params = {
            "mineq-date": start.isoformat(),
            "max-date": end.isoformat(),
            "_limit": PAGE_LIMIT,
            "_offset": offset,
        }
        if not first_url:
            first_url = str(httpx.URL(base, params=params))
        response = httpx.get(base, params=params, follow_redirects=True, timeout=120.0)
        response.raise_for_status()
        payload = response.json()
        page = payload.get("items", [])
        if not meta:
            meta = payload.get("meta", {})
        items.extend(page)
        if len(page) < PAGE_LIMIT:
            break
        offset += len(page)
    return items, meta, first_url


def fetch(cfg: Any, dest: Path, *, refresh: bool = False) -> Path:
    """Fetch flow and level for each event into dest; return dest."""
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    gauge = cfg_get(cfg, "gauge")
    measures = {
        "flow": cfg_get(gauge, "flow_measure"),
        "level": cfg_get(gauge, "level_measure"),
    }
    events = cfg_get(cfg, "events")
    for event, spec in events.items():
        search = cfg_get(spec, "search")
        start = date.fromisoformat(search[0]) - timedelta(days=SEARCH_PAD_DAYS)
        end = date.fromisoformat(search[1]) + timedelta(days=SEARCH_PAD_DAYS)
        for kind, measure_id in measures.items():
            path = dest / f"hydrology_{event}_{kind}.json"
            if is_cached(path, refresh=refresh):
                continue
            items, meta, url = _fetch_readings(measure_id, start, end)
            write_json(path, {"meta": meta, "items": items})
            write_meta(path, url)
    return dest
