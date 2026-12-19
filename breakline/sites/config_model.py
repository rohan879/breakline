"""Site configuration model (SITES §3)."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import yaml
from pydantic import Field, field_validator

from breakline.contracts import Model

CONFIG_DIR = Path(__file__).resolve().parent / "config"


class GaugeConfig(Model):
    station_id: str
    name: str
    level_measure: str
    flow_measure: str
    xy: tuple[float, float] | None = None
    level_datum_m_aod: float


class ChannelConfig(Model):
    max_z: float
    keep: Literal["row_window", "largest_component"]
    row_window_m: float = 0.0
    bed_depth_m: float = 0.0


class BoundariesConfig(Model):
    inflow_edge: Literal["N", "S", "E", "W"]
    outflow_edge: Literal["N", "S", "E", "W"]
    outflow_kind: Literal["stage", "free"]
    outflow_pad_cells: int = 0
    floodplain_edges: Literal["wall", "free"] = "wall"


class EventConfig(Model):
    label: str
    search: tuple[str, str]
    validate_mode: Literal[True, False, "auto"] = Field(default=False, alias="validate")

    @field_validator("search")
    @classmethod
    def _ordered_dates(cls, value: tuple[str, str]) -> tuple[str, str]:
        from datetime import date

        start, end = date.fromisoformat(value[0]), date.fromisoformat(value[1])
        if start > end:
            raise ValueError("event search start is after its end")
        return value


class ClimateAllowanceConfig(Model):
    label: str
    uplift_pct: float


class SiteConfig(Model):
    site_id: str
    name: str
    river: str
    bbox: tuple[float, float, float, float]
    dx: float = Field(gt=0)
    render_dx: float = Field(gt=0)
    flow_axis: Literal["NS", "WE"]
    os_tile: str
    gauge: GaugeConfig
    channel: ChannelConfig
    boundaries: BoundariesConfig
    manning_n: float = Field(gt=0)
    initial_slope: float = Field(gt=0, allow_inf_nan=False)
    active_max_z: float
    max_depth_m: float
    dt_s: float = Field(gt=0)
    setbacks_m: list[int]
    screen_hours: float = Field(gt=2)
    events: dict[str, EventConfig]
    default_event: str
    climate_allowances: list[ClimateAllowanceConfig]
    ea_crest_fallback_m_aod: float
    ea_crest_overrides: dict[str, float] = Field(default_factory=dict)
    ea_line_ids: dict[str, str] = Field(default_factory=dict)
    limitations: list[str]

    @field_validator("ea_line_ids")
    @classmethod
    def _valid_line_ids(cls, value: dict[str, str]) -> dict[str, str]:
        for asset_id, line_id in value.items():
            if not line_id or line_id != line_id.strip():
                raise ValueError(
                    f"ea_line_ids[{asset_id!r}] must be nonblank without surrounding whitespace"
                )
        return value

    @field_validator("bbox")
    @classmethod
    def _bbox_order(
        cls, value: tuple[float, float, float, float]
    ) -> tuple[float, float, float, float]:
        x0, y0, x1, y1 = value
        if not (x0 < x1 and y0 < y1):
            raise ValueError("bbox must be [x0, y0, x1, y1] with x0 < x1, y0 < y1")
        return value

    @field_validator("default_event")
    @classmethod
    def _default_event_known(cls, value: str, info) -> str:
        events = info.data.get("events")
        if events is not None and value not in events:
            raise ValueError(f"default_event {value!r} is not a configured event")
        return value


def config_path(site_id: str) -> Path:
    return CONFIG_DIR / f"{site_id}.yaml"


def load_config(site_id: str) -> SiteConfig:
    """Load and validate ``breakline/sites/config/<site_id>.yaml``."""
    path = config_path(site_id)
    if not path.is_file():
        raise FileNotFoundError(f"site config not found: {path}")
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    return SiteConfig.model_validate(raw)
