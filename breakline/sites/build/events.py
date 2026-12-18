"""Events step: hydrology readings -> Event series (SITES §4.8)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import Any

import numpy as np

from breakline.contracts import Event, EventSeries, Window
from breakline.sites.config_model import SiteConfig
from breakline.sites.sources.hydrology import READINGS_URL

STEP_S = 900.0
MAX_GAP_S = 2 * 3600.0
FULL_BEFORE_H = 36.0
FULL_AFTER_H = 12.0
SERIES_LEAD_H = 1.0
SCREEN_AFTER_H = 1.0


@dataclass(frozen=True)
class Reading:
    time: datetime
    value: float
    quality: str | None


def _parse_time(text: str) -> datetime:
    """Parse an EA timestamp, with or without a trailing ``Z``, as UTC."""
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def parse_readings(items: list[dict[str, Any]]) -> tuple[list[tuple[datetime, float]], int]:
    """Return sorted ``(time_utc, value)`` pairs and the count of Suspect readings.

    Null values are dropped; quality "Suspect" readings are kept and counted.
    """
    pairs: list[tuple[datetime, float]] = []
    suspect = 0
    for item in items:
        value = item.get("value")
        if value is None:
            continue
        time = _parse_time(item["dateTime"])
        quality = item.get("quality")
        if quality == "Suspect":
            suspect += 1
        pairs.append((time, float(value)))
    pairs.sort(key=lambda pair: pair[0])
    return pairs, suspect


def _read_items(path: Path) -> list[dict[str, Any]]:
    return json.loads(path.read_text(encoding="utf-8")).get("items", [])


def _day_bounds(search: tuple[str, str]) -> tuple[datetime, datetime]:
    start = datetime.combine(date.fromisoformat(search[0]), time(0, 0), tzinfo=UTC)
    end = datetime.combine(
        date.fromisoformat(search[1]) + timedelta(days=1), time(0, 0), tzinfo=UTC
    )
    return start, end


def _interpolate(
    pairs: list[tuple[datetime, float]],
    targets: list[datetime],
    *,
    full_start: datetime,
    full_end: datetime,
    name: str,
) -> list[float]:
    """Linear interpolation of 15-min readings onto ``targets`` (SITES §4.8).

    Gaps up to 2 h are interpolated; longer gaps inside the full window raise
    ValueError. Targets outside the data range raise ValueError.
    """
    if len(pairs) < 2:
        raise ValueError(f"{name}: fewer than two readings")
    times = np.array([t.timestamp() for t, _ in pairs], dtype=np.float64)
    values = np.array([v for _, v in pairs], dtype=np.float64)
    if np.any(np.diff(times) <= 0):
        raise ValueError(f"{name}: duplicate timestamps")
    fs, fe = full_start.timestamp(), full_end.timestamp()
    for i in range(len(times) - 1):
        if times[i + 1] - times[i] > MAX_GAP_S and times[i] < fe and times[i + 1] >= fs:
            gap_start = datetime.fromtimestamp(times[i], UTC)
            gap_end = datetime.fromtimestamp(times[i + 1], UTC)
            raise ValueError(
                f"{name}: gap {gap_start:%Y-%m-%dT%H:%M}Z to {gap_end:%Y-%m-%dT%H:%M}Z "
                "exceeds 2 h inside the full window"
            )
    target_times = np.array([t.timestamp() for t in targets], dtype=np.float64)
    if target_times[0] < times[0] or target_times[-1] > times[-1]:
        raise ValueError(
            f"{name}: data covers {datetime.fromtimestamp(times[0], UTC)} to "
            f"{datetime.fromtimestamp(times[-1], UTC)}, "
            f"series needs {targets[0]} to {targets[-1]}"
        )
    return np.interp(target_times, times, values).tolist()


def _iso(time: datetime) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ")


def assemble_event(
    event_id: str,
    *,
    label: str,
    peak: datetime,
    flow: list[tuple[datetime, float]],
    level: list[tuple[datetime, float]],
    datum: float,
    screen_hours: float,
    initial_slope: float,
    outflow_dist: float,
    source: str,
    has_outline: bool = False,
) -> Event:
    """Assemble an Event around ``peak`` from parsed flow and level readings."""
    full_start = peak - timedelta(hours=FULL_BEFORE_H)
    full_end = peak + timedelta(hours=FULL_AFTER_H)
    start_utc = full_start - timedelta(hours=SERIES_LEAD_H)
    n_steps = int(round((full_end - start_utc).total_seconds() / STEP_S)) + 1
    targets = [start_utc + timedelta(seconds=STEP_S * i) for i in range(n_steps)]
    t_s = [STEP_S * i for i in range(n_steps)]

    inflow = _interpolate(
        flow, targets, full_start=full_start, full_end=full_end, name=f"{event_id} flow"
    )
    level_values = _interpolate(
        level, targets, full_start=full_start, full_end=full_end, name=f"{event_id} level"
    )
    stage_ref = [value + datum for value in level_values]
    stage_down = [value - initial_slope * outflow_dist for value in stage_ref]

    screen_start_s = (
        (FULL_BEFORE_H + SERIES_LEAD_H) - (screen_hours - SCREEN_AFTER_H)
    ) * 3600.0
    screen_end_s = (FULL_BEFORE_H + SERIES_LEAD_H + SCREEN_AFTER_H) * 3600.0
    full_start_s = SERIES_LEAD_H * 3600.0
    full_end_s = (FULL_BEFORE_H + SERIES_LEAD_H + FULL_AFTER_H) * 3600.0

    # peak_utc is a series step (start_utc + 37 h), so this is the flow at it.
    peak_value = inflow[int(round((peak - start_utc).total_seconds() / STEP_S))]
    return Event(
        event_id=event_id,
        label=label,
        start_utc=_iso(start_utc),
        peak_utc=_iso(peak),
        peak_inflow_m3s=round(peak_value, 3),
        series=EventSeries(
            t_s=t_s,
            inflow_m3s=[round(v, 3) for v in inflow],
            stage_ref_m=[round(v, 3) for v in stage_ref],
            stage_down_m=[round(v, 3) for v in stage_down],
        ),
        screen_window=Window(start_s=screen_start_s, end_s=screen_end_s),
        full_window=Window(start_s=full_start_s, end_s=full_end_s),
        has_outline=has_outline,
        source=source,
    )


def _event_paths(raw_dir: Path, event_id: str) -> tuple[Path, Path]:
    return (
        raw_dir / f"hydrology_{event_id}_flow.json",
        raw_dir / f"hydrology_{event_id}_level.json",
    )


def build_event(
    cfg: SiteConfig,
    raw_dir: Path,
    event_id: str,
    *,
    outflow_dist: float,
) -> tuple[Event, int]:
    """Build one event from cached raw hydrology; returns (event, suspect count)."""
    spec = cfg.events[event_id]
    flow_path, level_path = _event_paths(raw_dir, event_id)
    flow, flow_suspect = parse_readings(_read_items(flow_path))
    level, level_suspect = parse_readings(_read_items(level_path))

    search_start, search_end = _day_bounds(spec.search)
    in_search = [(t, v) for t, v in flow if search_start <= t < search_end]
    if not in_search:
        raise ValueError(f"{event_id}: no flow readings inside the search window")
    peak_time, _ = max(in_search, key=lambda pair: pair[1])

    source = "; ".join(
        [
            READINGS_URL.format(measure_id=cfg.gauge.flow_measure),
            READINGS_URL.format(measure_id=cfg.gauge.level_measure),
        ]
    )
    event = assemble_event(
        event_id,
        label=spec.label,
        peak=peak_time,
        flow=flow,
        level=level,
        datum=cfg.gauge.level_datum_m_aod,
        screen_hours=cfg.screen_hours,
        initial_slope=cfg.initial_slope,
        outflow_dist=outflow_dist,
        source=source,
    )
    return event, flow_suspect + level_suspect


STATION_URL = "https://environment.data.gov.uk/hydrology/id/stations/{guid}.json"
FALLBACK_GAUGE_SOUTH_M = 485.0


def _station_guid(cfg: SiteConfig) -> str:
    for measure in (cfg.gauge.level_measure, cfg.gauge.flow_measure):
        for marker in ("-level", "-flow"):
            if marker in measure:
                return measure.split(marker)[0]
    return cfg.gauge.station_id


def _fallback_gauge_xy(cfg: SiteConfig, channel: np.ndarray) -> tuple[float, float]:
    x0, _y0, _x1, y1 = cfg.bbox
    y = y1 - FALLBACK_GAUGE_SOUTH_M
    row = int(np.clip((y1 - y) // cfg.dx, 0, channel.shape[0] - 1))
    cols = np.flatnonzero(channel[row, :])
    if len(cols) == 0:
        raise ValueError(f"no channel cells on gauge row {row} for the fallback gauge")
    x = x0 + (float(cols.mean()) + 0.5) * cfg.dx
    return (x, y)


def resolve_gauge_xy(
    cfg: SiteConfig, raw_dir: Path, channel: np.ndarray, *, refresh: bool = False
) -> tuple[float, float]:
    """Gauge location: config xy, else EA station metadata, else channel centre."""
    if cfg.gauge.xy is not None:
        return (float(cfg.gauge.xy[0]), float(cfg.gauge.xy[1]))
    import httpx

    from breakline.sites.sources import is_cached, write_json, write_meta

    path = Path(raw_dir) / "station.json"
    if not is_cached(path, refresh=refresh):
        url = STATION_URL.format(guid=_station_guid(cfg))
        try:
            response = httpx.get(url, follow_redirects=True, timeout=60.0)
            response.raise_for_status()
            write_json(path, response.json())
            write_meta(path, url)
        except (httpx.HTTPError, ValueError) as exc:
            print(f"gauge: station metadata unavailable ({exc}); using channel centre")
            return _fallback_gauge_xy(cfg, channel)
    items = json.loads(path.read_text(encoding="utf-8")).get("items", [])
    if items and items[0].get("easting") is not None and items[0].get("northing") is not None:
        return (float(items[0]["easting"]), float(items[0]["northing"]))
    print("gauge: station metadata has no easting/northing; using channel centre")
    return _fallback_gauge_xy(cfg, channel)


def collect_q_stage_pairs(cfg: SiteConfig, raw_dir: Path) -> list[tuple[float, float]]:
    """All 15-min (Q, stage) pairs from all events for the rating fit."""
    pairs: list[tuple[float, float]] = []
    for event_id in cfg.events:
        flow_path, level_path = _event_paths(raw_dir, event_id)
        flow, _ = parse_readings(_read_items(flow_path))
        level, _ = parse_readings(_read_items(level_path))
        level_by_time = dict(level)
        for time, q in flow:
            stage = level_by_time.get(time)
            if stage is not None:
                pairs.append((q, stage + cfg.gauge.level_datum_m_aod))
    return pairs
