"""Shared data contracts (authoritative). Change only via the team contract-change rule."""
from __future__ import annotations

from typing import Annotated, Literal, Union

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from typing_extensions import TypedDict

Coord = tuple[float, float]
Bank = Literal["left", "right"]
ElementKind = Literal["wall", "embankment", "demountable"]
WindowName = Literal["screen", "full"]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ---------- site pack ----------
class GridSpec(Model):
    rows: int
    cols: int
    dx: float
    x0: float
    y_top: float
    crs: Literal["EPSG:27700"] = "EPSG:27700"


class EdgeBoundary(Model):
    edge: Literal["N", "S", "E", "W"]
    start: int
    end: int
    kind: Literal["inflow", "stage", "free"]
    free_slope: float | None = None


class RatingCurve(Model):
    z0: float
    a: float
    b: float


class AreaInfo(Model):
    id: str
    name: str
    building_count: int
    property_count: int
    bank: Bank
    chainage_m: tuple[float, float]


class BankInfo(Model):
    bank: Bank
    length_m: float


class GaugeInfo(Model):
    station_id: str              # EA hydrology station reference
    name: str
    xy: Coord                    # gauge location (may lie outside the grid, e.g. upstream)
    level_datum_m_aod: float     # stage (m AOD) = reported level + datum


class ClimateAllowance(Model):
    label: str                   # e.g. "2080s central"
    uplift_pct: float            # peak-flow allowance for the site's management catchment


class SiteManifest(Model):
    schema_version: Literal[1] = 1
    site_id: str
    name: str
    river: str
    grid: GridSpec
    render_grid: GridSpec
    boundaries: list[EdgeBoundary]
    manning_n: float
    bed_depth_m: float
    initial_slope: float
    active_max_z: float
    max_depth_m: float
    dt_s: float
    rating: RatingCurve | None
    gauge: GaugeInfo
    climate_allowances: list[ClimateAllowance]
    banks: list[BankInfo]
    setbacks_m: list[int]
    areas: list[AreaInfo]
    events: list[str]
    validation_events: list[str]
    default_event: str
    building_count: int
    property_count: int
    attribution: list[str]
    limitations: list[str]
    built_utc: str


class BankProfiles(Model):
    step_m: float
    # profiles[bank][str(setback_m)] = ground level (m AOD) at chainage 0, step, 2*step, ...
    profiles: dict[Bank, dict[str, list[float | None]]]


class EventSeries(Model):
    t_s: list[float]
    inflow_m3s: list[float]
    stage_ref_m: list[float]
    stage_down_m: list[float] | None = None


class Window(Model):
    start_s: float
    end_s: float


class Event(Model):
    event_id: str
    label: str
    start_utc: str
    peak_utc: str
    peak_inflow_m3s: float
    series: EventSeries
    screen_window: Window
    full_window: Window
    has_outline: bool
    source: str


# ---------- schemes ----------
class BankElement(Model):
    kind: ElementKind
    bank: Bank
    setback_m: int
    from_ch_m: float
    to_ch_m: float
    crest_m_aod: float


class PolylineElement(Model):
    kind: ElementKind
    coords: list[Coord] = Field(min_length=2)
    crest_m_aod: float
    source: Literal["ea_asset", "user", "baseline"]
    ref: str | None = None


class TemplateElement(Model):
    # Exact site-pack line_id. Only the compiler resolves constituent geometry.
    template_id: str = Field(pattern=r"^\S(.*\S)?$")
    crest_raise_m: float = Field(strict=True, ge=0.0, le=0.5, multiple_of=0.1, allow_inf_nan=False)

    @field_validator("crest_raise_m")
    @classmethod
    def allowed_raise(cls, value: float) -> float:
        # Pydantic's multiple_of check alone accepts near-multiples.
        if value not in (0.0, 0.1, 0.2, 0.3, 0.4, 0.5):
            raise ValueError("crest_raise_m must be in 0.1 m increments")
        return value


class SchemeOrigin(Model):
    kind: Literal["ai", "random", "nsga", "reference", "user", "baseline"]
    strategist: str | None = None
    model: str | None = None
    round: int | None = None
    parent_ids: list[str] = []


class Scheme(Model):
    scheme_id: str
    label: str
    bank_elements: list[BankElement] = []
    polyline_elements: list[PolylineElement] = []
    template_elements: list[TemplateElement] = Field(default_factory=list, max_length=6)
    rationale: str = ""
    origin: SchemeOrigin

    @field_validator("template_elements")
    @classmethod
    def unique_templates(cls, elements: list[TemplateElement]) -> list[TemplateElement]:
        if len({e.template_id for e in elements}) != len(elements):
            raise ValueError("template_id must be unique within a scheme")
        return elements


class ElementStats(Model):
    index: int
    kind: ElementKind             # representative kind for a template, never a costing input for it
    template_id: str | None = None
    length_m: float
    mean_height_m: float
    max_height_m: float
    footprint_cells: int
    line: list[Coord] = []        # final element geometry incl. tie-ins (EPSG:27700), for export and 3D


class Diagnostic(Model):
    code: Literal[
        # compiler (A)
        "bad_setback", "bad_chainage", "too_short", "crest_too_low", "crest_too_high",
        "crosses_channel", "crosses_building", "open_end", "too_many_elements", "outside_domain",
        # impacts (B)
        "overtopped", "outflanked", "transfers_flooding", "deeper_elsewhere", "downstream_rise",
        "over_budget", "no_benefit", "priority_unprotected", "unstable_run",
        # session (D)
        "duplicate",
    ]
    severity: Literal["info", "warning", "critical"]
    source: Literal["compiler", "impacts", "engine", "session"]
    element_index: int | None = None
    message: str
    location: Coord | None = None
    value: float | None = None


# ---------- briefs, metrics, runs ----------
class Brief(Model):
    site_id: str
    event_id: str
    climate_uplift_pct: float = 0.0
    budget_gbp: float = Field(gt=0)
    priority_areas: list[str] = []
    max_new_flooded_properties: int = 0
    max_downstream_rise_m: float = 0.05
    notes: str = ""


class RunMetrics(Model):
    properties_affected: int          # units in buildings with water at the walls (depth >= 0.10 m)
    properties_flooded: int           # units in buildings with water above floor level
    properties_protected: int         # flooded in b-nothing, not flooded here
    priority_protected: int           # properties_protected inside brief.priority_areas
    properties_newly_flooded: int     # not flooded in b-nothing, flooded here
    newly_wet_area_m2: float
    deeper_area_m2: float
    downstream_stage_change_m: float
    cost_gbp: float
    damage_gbp: float
    damage_avoided_gbp: float
    benefit_cost_ratio: float | None
    within_budget: bool
    feasible: bool
    score: float
    mass_error_pct: float
    csi: float | None = None


class RunRecord(Model):
    run_id: str
    scheme: Scheme
    event_id: str
    window: WindowName
    climate_uplift_pct: float = 0.0
    simulated: bool
    metrics: RunMetrics | None
    element_stats: list[ElementStats] = []
    diagnostics: list[Diagnostic] = []
    frames_file: str | None = None
    sim_wall_s: float | None = None
    # Building indices (= buildings.geojson `id`) flooded per IMPACTS §2 at full
    # precision, ascending. The BLF max layer is quantised, so readers must not
    # reclassify from it. None for runs not simulated and in older logs.
    flooded_buildings: list[int] | None = None


class FrameHeader(Model):
    rows: int
    cols: int
    dx: float
    x0: float
    y_top: float
    n_frames: int
    frame_times_s: list[float]
    depth_step_m: float = 0.05


# ---------- sessions ----------
class ArmConfig(Model):
    # Fields left None are filled by the server from ARM_PRESETS (section 6a); stored sessions are fully resolved.
    arm_id: Literal["ultrafast", "standard", "frontier", "oneshot", "random", "nsga", "hybrid", "manual", "ea", "nothing", "fixture"]
    provider: Literal["fireworks", "anthropic", "none"] | None = None
    proposer_model: str | None = None
    feedback: bool | None = None
    escalation: bool | None = None
    max_session_usd: float | None = None
    rounds: int = 8
    strategists: int = 4
    schemes_per_call: int = 4
    verify_top: int = 4
    seed: int = 0


class SessionRequest(Model):
    brief: Brief
    arm: ArmConfig
    title: str = ""


class Health(Model):
    ok: bool
    engine: bool
    proposer_model: str
    fireworks: bool
    anthropic: bool
    nexus: bool


class BriefParseRequest(Model):
    site_id: str
    text: str


class BenchmarkHardware(TypedDict):
    cpu: str | None
    cores: int | None  # logical CPUs visible to the benchmark process
    os: str


class BriefParseResult(Model):
    brief: Brief
    served_model: str


class SessionInfo(Model):
    session_id: str
    created_utc: str
    site_id: str
    brief: Brief
    arm: ArmConfig
    status: Literal["running", "completed", "failed", "cancelled"]
    title: str = ""
    hardware: BenchmarkHardware | None = None  # captured when a benchmark runs


class SiteSummary(Model):
    site_id: str
    name: str
    river: str
    validated: bool               # csi >= 0.60
    csi: float | None             # from bench/results/validation_<site>.json: primary (default) event, full window


class DataIndex(Model):
    sites: list[SiteSummary]
    sessions: list[SessionInfo]


class AiContributionRow(TypedDict):
    brief_id: str
    arm: str
    seed: int
    simulations: int
    best_at: dict[str, float | None]
    verified_best: float | None
    valid_rate: float
    repair_rate: float | None
    usd: float
    session_id: str


class SpeedEvidenceRow(TypedDict):
    brief_id: str
    arm: str
    seed: int
    model: str
    hardware: BenchmarkHardware | None
    time_to_target_s: float | None
    target_score: float | None
    llm_s_per_round: float | None
    tok_s: float | None
    ttft_s: float | None


class EvidenceSummary(Model):
    generated_utc: str
    git_sha: str
    validation: list[dict]
    engine: list[dict]
    ai_contribution: list[AiContributionRow]
    speed: list[SpeedEvidenceRow]
    llm_micro: list[dict]
    robustness: list[dict]
    verification: list[dict]
    cost_calibration: dict | None
    hydraulic_checks: list[dict]
    user_value: list[dict]
    claims: list[dict]


class LlmCall(Model):
    provider: Literal["fireworks", "anthropic", "nexus"]
    model_requested: str
    model_served: str
    latency_s: float
    ttft_s: float | None = None
    tokens_in: int
    tokens_cached: int = 0
    tokens_out: int
    cost_usd: float
    ok: bool
    error: str | None = None


class RunRequest(Model):
    site_id: str
    event_id: str
    window: WindowName = "screen"
    climate_uplift_pct: float = 0.0
    scheme: Scheme
    brief: Brief | None = None


class _Ev(Model):
    seq: int
    t: float


class SessionStarted(_Ev):
    type: Literal["session.started"] = "session.started"
    session: SessionInfo


class RoundStarted(_Ev):
    type: Literal["round.started"] = "round.started"
    round: int


class ProposalsReceived(_Ev):
    type: Literal["proposals.received"] = "proposals.received"
    round: int
    strategist: str
    call: LlmCall | None
    schemes: list[Scheme]
    parse_errors: list[str] = []


class RunCompleted(_Ev):
    type: Literal["run.completed"] = "run.completed"
    round: int | None
    record: RunRecord


class RoundCompleted(_Ev):
    type: Literal["round.completed"] = "round.completed"
    round: int
    best_run_id: str | None
    best_score: float | None
    round_llm_s: float
    round_sim_s: float


class Escalated(_Ev):
    type: Literal["escalated"] = "escalated"
    round: int
    strategist: str
    reason: str
    model: str


class VerificationStarted(_Ev):
    type: Literal["verification.started"] = "verification.started"
    run_ids: list[str]


class SessionTotals(Model):
    runs: int
    rounds: int
    llm_calls: int
    llm_s: float
    sim_s: float
    tokens_in: int
    tokens_out: int
    cost_usd: dict[str, float]


class SessionCompleted(_Ev):
    type: Literal["session.completed"] = "session.completed"
    shortlist: list[str]          # "v-..." run IDs (screen-window IDs when cancelled)
    totals: SessionTotals
    memo: str | None = None
    cancelled: bool = False


class SessionFailed(_Ev):
    type: Literal["session.failed"] = "session.failed"
    error: str


SessionEvent = Annotated[
    Union[SessionStarted, RoundStarted, ProposalsReceived, RunCompleted, RoundCompleted,
          Escalated, VerificationStarted, SessionCompleted, SessionFailed],
    Field(discriminator="type"),
]


# ---------- LLM output ----------
class ProposedElement(Model):
    kind: ElementKind
    bank: Bank
    setback_m: int
    from_ch_m: float
    to_ch_m: float
    crest_m_aod: float


def _proposed_scheme_json_schema(schema: dict) -> None:
    # Strict structured-output providers require every property in `required`.
    schema["required"] = ["label", "elements", "template_elements", "rationale"]


class ProposedScheme(Model):
    model_config = ConfigDict(extra="forbid", json_schema_extra=_proposed_scheme_json_schema)
    label: str = Field(max_length=60)
    elements: list[ProposedElement] = Field(default_factory=list, max_length=6)
    template_elements: list[TemplateElement] = Field(default_factory=list, max_length=6)
    rationale: str = Field(max_length=300)

    @model_validator(mode="after")
    def combined_element_limit(self) -> ProposedScheme:
        total = len(self.elements) + len(self.template_elements)
        if not 1 <= total <= 6:
            raise ValueError("a scheme must contain 1-6 elements in total")
        return self


class ProposerOutput(Model):
    schemes: list[ProposedScheme] = Field(min_length=1, max_length=8)
