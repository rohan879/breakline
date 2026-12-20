"""Build the shared DataIndex for the live API and exported replay bundles."""

from __future__ import annotations

import json
from collections.abc import Iterable
from pathlib import Path

from breakline.contracts import DataIndex, SessionInfo, SiteSummary

REPO_ROOT = Path(__file__).resolve().parents[2]
RESULTS_DIR = REPO_ROOT / "bench" / "results"
VALIDATED_CSI = 0.60


def validation_status(
    site_id: str, results_dir: Path = RESULTS_DIR
) -> tuple[float | None, bool]:
    """Return (csi, validated) for the primary event's full window (AI §6)."""
    path = results_dir / f"validation_{site_id}.json"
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
    return csi, csi is not None and csi >= VALIDATED_CSI


def site_summary(
    site_id: str,
    manifest: dict,
    *,
    results_dir: Path = RESULTS_DIR,
) -> SiteSummary:
    csi, validated = validation_status(site_id, results_dir)
    return SiteSummary(
        site_id=site_id,
        name=manifest.get("name", site_id),
        river=manifest.get("river", ""),
        validated=validated,
        csi=csi,
    )


def build_index(
    sites: Iterable[SiteSummary], sessions: Iterable[SessionInfo]
) -> DataIndex:
    """Sort sites by ID and sessions by creation time, as the API does."""
    return DataIndex(
        sites=sorted(sites, key=lambda site: site.site_id),
        sessions=sorted(
            sessions, key=lambda session: (session.created_utc, session.session_id)
        ),
    )
