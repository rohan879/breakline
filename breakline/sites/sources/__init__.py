"""Raw data fetchers for EA and OS sources (SITES §2–3, P0-B2)."""

from __future__ import annotations

import json
import time
from collections.abc import Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
import yaml
from pyproj import Transformer

CONFIG_DIR = Path(__file__).resolve().parents[1] / "config"
RAW_ROOT = Path("data/raw")


def cfg_get(cfg: Any, *keys: str) -> Any:
    """Read nested config values from a mapping or an object."""
    value = cfg
    for key in keys:
        if isinstance(value, Mapping):
            value = value[key]
        else:
            value = getattr(value, key)
    return value


def load_site_config(site_id: str) -> dict[str, Any]:
    """Load breakline/sites/config/<site_id>.yaml."""
    path = CONFIG_DIR / f"{site_id}.yaml"
    return yaml.safe_load(path.read_text())


def utc_now() -> str:
    """Return the current UTC time as an ISO 8601 string ending in Z."""
    return (
        datetime.now(timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


def is_cached(path: Path, *, refresh: bool = False) -> bool:
    """A file is cached when it exists and refresh was not requested."""
    return path.exists() and not refresh


def write_meta(path: Path, url: str) -> Path:
    """Write <name>.meta.json with the URL, UTC time and byte count."""
    meta_path = path.with_suffix(".meta.json")
    meta = {
        "url": url,
        "fetched_utc": utc_now(),
        "bytes": path.stat().st_size,
    }
    meta_path.write_text(json.dumps(meta, indent=2) + "\n")
    return meta_path


def write_json(path: Path, payload: Any) -> None:
    """Write JSON atomically (via a .part file)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    part.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")))
    part.replace(path)


DOWNLOAD_RETRIES = 3
DOWNLOAD_RETRY_DELAY_S = 2.0


def download(url: str, path: Path, *, timeout: float = 900.0) -> int:
    """Stream a URL to path, following redirects, and return the byte count.

    Restarts from scratch on transient network errors.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    last_error: Exception | None = None
    for attempt in range(DOWNLOAD_RETRIES):
        total = 0
        try:
            with httpx.stream(
                "GET", url, follow_redirects=True, timeout=timeout
            ) as response:
                response.raise_for_status()
                with part.open("wb") as fh:
                    for chunk in response.iter_bytes(chunk_size=1 << 20):
                        fh.write(chunk)
                        total += len(chunk)
            part.replace(path)
            return total
        except httpx.TransportError as exc:
            part.unlink(missing_ok=True)
            last_error = exc
            if attempt + 1 < DOWNLOAD_RETRIES:
                time.sleep(DOWNLOAD_RETRY_DELAY_S * (attempt + 1))
        except BaseException:
            part.unlink(missing_ok=True)
            raise
    assert last_error is not None
    raise last_error


def bbox_wgs84(bbox: list[float] | tuple[float, ...]) -> tuple[float, ...]:
    """Convert an EPSG:27700 bbox to (lon0, lat0, lon1, lat1) in WGS84."""
    transformer = Transformer.from_crs(27700, 4326, always_xy=True)
    lon0, lat0 = transformer.transform(bbox[0], bbox[1])
    lon1, lat1 = transformer.transform(bbox[2], bbox[3])
    return (
        min(lon0, lon1),
        min(lat0, lat1),
        max(lon0, lon1),
        max(lat0, lat1),
    )


def fetch_ogc_items(
    items_url: str,
    bbox: list[float] | tuple[float, ...],
    path: Path,
    *,
    refresh: bool = False,
    page_limit: int = 200,
) -> Path:
    """Fetch all OGC API features in an EPSG:27700 bbox, following paging."""
    if is_cached(path, refresh=refresh):
        return path
    lon0, lat0, lon1, lat1 = bbox_wgs84(bbox)
    params: dict[str, Any] = {
        "f": "json",
        "bbox": f"{lon0:.6f},{lat0:.6f},{lon1:.6f},{lat1:.6f}",
        "limit": page_limit,
    }
    first_url = str(httpx.URL(items_url, params=params))
    features: list[dict[str, Any]] = []
    first: dict[str, Any] | None = None
    url: str | None = items_url
    page_params: dict[str, Any] | None = params
    for _ in range(1000):
        if url is None:
            break
        response = httpx.get(
            url, params=page_params, follow_redirects=True, timeout=120.0
        )
        response.raise_for_status()
        payload = response.json()
        if first is None:
            first = payload
        page = payload.get("features", [])
        features.extend(page)
        url = None
        page_params = None
        for link in payload.get("links", []):
            if link.get("rel") == "next" and link.get("href"):
                url = link["href"]
                break
        if url is None:
            matched = payload.get("numberMatched")
            if matched is not None and len(features) < int(matched):
                url = items_url
                page_params = {**params, "startIndex": len(features)}
        if url is None:
            break
    result = dict(first or {"type": "FeatureCollection"})
    result["features"] = features
    result["numberReturned"] = len(features)
    write_json(path, result)
    write_meta(path, first_url)
    return path


def fetch_all(
    cfg: Any,
    dest: Path | None = None,
    *,
    refresh: bool = False,
) -> list[Path]:
    """Fetch every raw source for a site into data/raw/<site_id>/."""
    from breakline.sites.sources import (
        defences,
        hydrology,
        lidar,
        os_openmap,
        os_uprn,
        outlines,
    )

    if dest is None:
        dest = RAW_ROOT / cfg_get(cfg, "site_id")
    dest = Path(dest)
    # UPRN first: its 620 MB zip is streamed, filtered and deleted before the rest.
    return [
        os_uprn.fetch(cfg, dest, refresh=refresh),
        os_openmap.fetch(cfg, dest, refresh=refresh),
        lidar.fetch(cfg, dest, refresh=refresh),
        outlines.fetch(cfg, dest, refresh=refresh),
        defences.fetch(cfg, dest, refresh=refresh),
        hydrology.fetch(cfg, dest, refresh=refresh),
    ]
