"""Resumable benchmark harness (EVALUATION §4-6)."""

from __future__ import annotations

import asyncio
import json
import math
import os
import platform
import shutil
import subprocess
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

import yaml

from breakline.ai.clients import require_provider_key
from breakline.baselines import hybrid, nsga, random_search
from breakline.config import Settings, get_settings
from breakline.contracts import (
    ArmConfig,
    BenchmarkHardware,
    Brief,
    SessionEvent,
    SessionInfo,
    SessionRequest,
)
from breakline.session.arms import resolve_arm
from breakline.session.loop import run_session
from breakline.sites.sitepack import SitePack, load
from breakline.validation.verify import load_session

AI_ARMS = frozenset({"ultrafast", "standard", "frontier", "oneshot"})
BASELINE_ARMS = frozenset({"random", "nsga", "hybrid"})
BENCH_ARMS = AI_ARMS | BASELINE_ARMS
TITLE_PREFIX = "bench:"
SCHEMES_PER_ROUND = 16

_TOP_LEVEL_KEYS = {
    "name",
    "site",
    "rounds",
    "escalation",
    "seeds",
    "briefs",
    "arms",
    "extra",
}


@dataclass(frozen=True)
class BenchCell:
    brief_id: str
    arm: str
    seed: int


@dataclass(frozen=True)
class BenchConfig:
    name: str
    site_id: str
    rounds: int
    escalation: bool
    seeds: tuple[int, ...]
    briefs: dict[str, Brief]
    arms: tuple[str, ...]
    extra: dict[str, tuple[str, ...]]
    cells: tuple[BenchCell, ...]


@dataclass(frozen=True)
class RunResult:
    ran: tuple[tuple[BenchCell, str], ...]
    skipped: tuple[tuple[BenchCell, str], ...]


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _require_mapping(value: object, label: str) -> Mapping:
    if not isinstance(value, Mapping):
        raise ValueError(f"{label} must be a mapping")
    return value


def _require_arm_list(value: object, label: str) -> list[str]:
    if not isinstance(value, list):
        raise ValueError(f"{label} must be a list of arm IDs")
    arms: list[str] = []
    for item in value:
        if not isinstance(item, str) or item not in BENCH_ARMS:
            allowed = ", ".join(sorted(BENCH_ARMS))
            raise ValueError(f"{label}: unknown arm {item!r} (allowed: {allowed})")
        arms.append(item)
    return list(dict.fromkeys(arms))


def _build_brief(site_id: str, brief_id: str, raw: object) -> Brief:
    data = dict(_require_mapping(raw, f"briefs.{brief_id}"))
    brief_site = data.pop("site_id", site_id)
    if brief_site != site_id:
        raise ValueError(
            f"briefs.{brief_id}: site_id {brief_site!r} does not match site {site_id!r}"
        )
    try:
        return Brief(site_id=site_id, **data)
    except ValueError as exc:
        raise ValueError(f"briefs.{brief_id}: {exc}") from exc


def load_config(path: Path) -> BenchConfig:
    """Read and validate a benchmark YAML config."""
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise ValueError(f"cannot read benchmark config {path}: {exc}") from exc
    data = _require_mapping(raw, "benchmark config")
    unknown = sorted(set(data) - _TOP_LEVEL_KEYS)
    if unknown:
        raise ValueError(f"unknown benchmark config keys: {', '.join(unknown)}")

    name = data.get("name")
    if not isinstance(name, str) or not name.strip():
        raise ValueError("benchmark config needs a non-empty name")
    site_id = data.get("site")
    if not isinstance(site_id, str) or not site_id.strip():
        raise ValueError("benchmark config needs a non-empty site")
    rounds = data.get("rounds")
    if not _is_int(rounds) or rounds < 1:
        raise ValueError("benchmark config rounds must be an integer >= 1")
    escalation = data.get("escalation", False)
    if not isinstance(escalation, bool):
        raise ValueError("benchmark config escalation must be a boolean")

    seeds_raw = data.get("seeds")
    if not isinstance(seeds_raw, list) or not seeds_raw:
        raise ValueError("benchmark config seeds must be a non-empty list")
    seeds: list[int] = []
    for seed in seeds_raw:
        if not _is_int(seed):
            raise ValueError(f"benchmark config seed is not an integer: {seed!r}")
        if seed in seeds:
            raise ValueError(f"duplicate benchmark seed: {seed}")
        seeds.append(seed)

    briefs_raw = _require_mapping(data.get("briefs"), "briefs")
    if not briefs_raw:
        raise ValueError("benchmark config briefs must not be empty")
    briefs: dict[str, Brief] = {}
    for brief_id, brief_raw in briefs_raw.items():
        if not isinstance(brief_id, str) or not brief_id.strip():
            raise ValueError("brief IDs must be non-empty strings")
        briefs[brief_id] = _build_brief(site_id, brief_id, brief_raw)

    arms = _require_arm_list(data.get("arms"), "arms")
    if not arms:
        raise ValueError("benchmark config arms must not be empty")

    extra_raw = data.get("extra", {})
    extra_mapping = _require_mapping(extra_raw, "extra")
    extra: dict[str, tuple[str, ...]] = {}
    for brief_id, extra_arms in extra_mapping.items():
        if brief_id not in briefs:
            raise ValueError(f"extra references unknown brief {brief_id!r}")
        extra[brief_id] = tuple(_require_arm_list(extra_arms, f"extra.{brief_id}"))

    cells: list[BenchCell] = []
    seen: set[tuple[str, str, int]] = set()

    def add(brief_id: str, arm: str, seed: int) -> None:
        key = (brief_id, arm, seed)
        if key not in seen:
            seen.add(key)
            cells.append(BenchCell(brief_id, arm, seed))

    for brief_id in briefs:
        for seed in seeds:
            for arm in arms:
                add(brief_id, arm, seed)
    for brief_id, extra_arms in extra.items():
        for seed in seeds:
            for arm in extra_arms:
                add(brief_id, arm, seed)

    return BenchConfig(
        name=name.strip(),
        site_id=site_id,
        rounds=rounds,
        escalation=escalation,
        seeds=tuple(seeds),
        briefs=briefs,
        arms=tuple(arms),
        extra=extra,
        cells=tuple(cells),
    )


def validate_config_for_site(config: BenchConfig, site: SitePack) -> None:
    """Check every configured event and priority area exists in the site pack."""
    if site.manifest.site_id != config.site_id:
        raise ValueError(
            f"config site {config.site_id!r} does not match pack {site.manifest.site_id!r}"
        )
    area_ids = {area.id for area in site.manifest.areas}
    for brief_id, brief in config.briefs.items():
        if brief.event_id not in site.events:
            raise ValueError(
                f"briefs.{brief_id}: unknown event {brief.event_id!r} for site "
                f"{config.site_id}"
            )
        unknown_areas = [area for area in brief.priority_areas if area not in area_ids]
        if unknown_areas:
            raise ValueError(
                f"briefs.{brief_id}: unknown priority areas {unknown_areas}"
            )


def bench_title(name: str, brief_id: str, arm: str, seed: int) -> str:
    return f"{TITLE_PREFIX}{name}:{brief_id}:{arm}:{seed}"


def parse_bench_title(title: str) -> dict | None:
    if not title.startswith(TITLE_PREFIX):
        return None
    parts = title[len(TITLE_PREFIX) :].split(":")
    if len(parts) < 4:
        return None
    try:
        seed = int(parts[-1])
    except ValueError:
        return None
    return {
        "name": ":".join(parts[:-3]),
        "brief_id": parts[-3],
        "arm": parts[-2],
        "seed": seed,
    }


def read_completed_session(path: Path) -> tuple[SessionInfo, list[SessionEvent]]:
    info, events = load_session(path)
    if (
        info.status != "completed"
        or info.session_id != path.name
        or info.site_id != info.brief.site_id
        or len(events) < 2
        or events[0].type != "session.started"
        or events[-1].type != "session.completed"
        or events[-1].cancelled
    ):
        raise ValueError(f"incomplete session: {path}")
    # Benchmark provenance lives in session.json, not in the append-only log.
    if (
        events[0].session.model_copy(
            update={
                "status": info.status,
                "title": info.title,
                "hardware": info.hardware,
            }
        )
        != info
    ):
        raise ValueError(f"session metadata does not match the log: {path}")
    previous_t = 0.0
    for seq, event in enumerate(events):
        if (
            event.seq != seq
            or not math.isfinite(event.t)
            or event.t < previous_t
            or (
                0 < seq < len(events) - 1
                and event.type
                in {
                    "session.started",
                    "session.completed",
                    "session.failed",
                }
            )
        ):
            raise ValueError(f"invalid event sequence: {path}")
        previous_t = event.t
    return info, events


def load_completed_sessions(
    sessions_dir: Path,
) -> list[tuple[SessionInfo, Path, list[SessionEvent]]]:
    """Read complete, schema-valid sessions, ignoring unfinished or corrupt logs."""
    result = []
    for path in sorted(sessions_dir.glob("*")):
        if not path.is_dir():
            continue
        try:
            info, events = read_completed_session(path)
        except (OSError, ValueError):
            continue
        result.append((info, path, events))
    return result


def benchmark_cell(
    info: SessionInfo,
    events: list[SessionEvent],
    config: BenchConfig | None,
    *,
    include_hybrid_source: bool = False,
) -> BenchCell | None:
    """Select benchmark evidence, not arbitrary sessions with the same brief."""
    marker = parse_bench_title(info.title)
    arm = info.arm
    if (
        marker is None
        or arm.arm_id not in BENCH_ARMS
        or marker["arm"] != arm.arm_id
        or marker["seed"] != arm.seed
    ):
        return None
    cell = BenchCell(marker["brief_id"], arm.arm_id, arm.seed)
    escalation = (
        config.escalation if config is not None and cell.arm in AI_ARMS else False
    )
    if arm.escalation is not escalation:
        return None
    if config is not None:
        is_hybrid_source = (
            include_hybrid_source
            and cell.arm == "ultrafast"
            and BenchCell(cell.brief_id, "hybrid", cell.seed) in config.cells
        )
        if (
            marker["name"] != config.name
            or (cell not in config.cells and not is_hybrid_source)
            or info.brief != config.briefs[cell.brief_id]
            or arm.rounds != config.rounds
        ):
            return None
    terminal = events[-1]
    runs = [event.record for event in events if event.type == "run.completed"]
    verification = [event for event in events if event.type == "verification.started"]
    rounds = list(range(1, arm.rounds + 1))
    if (
        not rounds
        or terminal.type != "session.completed"
        or terminal.totals.rounds != arm.rounds
        or [e.round for e in events if e.type == "round.started"] != rounds
        or [e.round for e in events if e.type == "round.completed"] != rounds
        or terminal.totals.runs != len(runs)
        or len(verification) != 1
        or (not escalation and any(e.type == "escalated" for e in events))
    ):
        return None
    screen_baselines = [
        r
        for r in runs
        if r.run_id == "b-nothing" and r.window == "screen" and r.simulated
    ]
    full_runs = {r.run_id for r in runs if r.window == "full"}
    if (
        len(screen_baselines) != 1
        or "v-b-nothing" not in full_runs
        or set(verification[0].run_ids) != full_runs
        or not any(
            r.run_id == "v-b-nothing" and r.window == "full" and r.simulated
            for r in runs
        )
    ):
        return None
    return cell


def strip_frames_events(events_path: Path) -> str:
    """Return events.jsonl text with every frames_file cleared (no frames kept)."""
    lines: list[str] = []
    for raw in events_path.read_text(encoding="utf-8").splitlines():
        if not raw.strip():
            continue
        row = json.loads(raw)
        if row.get("type") == "run.completed":
            record = row.get("record")
            if isinstance(record, dict) and "frames_file" in record:
                record["frames_file"] = None
        lines.append(json.dumps(row, separators=(",", ":"), ensure_ascii=False))
    return "\n".join(lines) + ("\n" if lines else "")


def store_benchmark_session(
    source_dir: Path, dest_dir: Path, *, title: str | None = None
) -> Path:
    """Copy session.json and frame-free events.jsonl into the results tree."""
    info = SessionInfo.model_validate_json((source_dir / "session.json").read_bytes())
    if info.status != "completed":
        raise ValueError(
            f"cannot store incomplete session {info.session_id}: {info.status}"
        )
    if dest_dir.resolve() == source_dir.resolve():
        raise ValueError("cannot archive a session over its original")
    dest_dir.mkdir(parents=True, exist_ok=True)
    runs = dest_dir / "runs"
    if runs.exists():
        shutil.rmtree(runs)
    if title is None:
        (dest_dir / "session.json").write_bytes(
            (source_dir / "session.json").read_bytes()
        )
    else:
        updated = info.model_copy(update={"title": title})
        (dest_dir / "session.json").write_text(
            updated.model_dump_json(indent=2) + "\n", encoding="utf-8"
        )
    (dest_dir / "events.jsonl").write_text(
        strip_frames_events(source_dir / "events.jsonl"), encoding="utf-8"
    )
    return dest_dir


def capture_hardware() -> BenchmarkHardware:
    """Capture the local benchmark host once, before running cells."""
    system = platform.system()
    cpu = None
    try:
        if system == "Darwin":
            cpu = subprocess.check_output(
                ["sysctl", "-n", "machdep.cpu.brand_string"],
                text=True,
                stderr=subprocess.DEVNULL,
            ).strip()
        elif system == "Linux":
            for line in Path("/proc/cpuinfo").read_text(encoding="utf-8").splitlines():
                key, _, value = line.partition(":")
                if key.strip() == "model name" and value.strip():
                    cpu = value.strip()
                    break
    except (OSError, subprocess.SubprocessError):
        pass
    return {
        "cpu": cpu or platform.processor() or None,
        "cores": os.cpu_count(),
        "os": platform.platform(),
    }


def _preflight_keys(
    config: BenchConfig, settings: Settings, missing: list[BenchCell]
) -> None:
    arms = dict.fromkeys(cell.arm for cell in missing)
    for arm in arms:
        if arm not in AI_ARMS:
            continue
        resolved = resolve_arm(
            ArmConfig(
                arm_id=arm,
                rounds=config.rounds,
                escalation=config.escalation,
                seed=config.seeds[0],
            ),
            settings,
        )
        if resolved.provider in ("fireworks", "anthropic"):
            require_provider_key(resolved.provider, settings)


def _run_cell(
    config: BenchConfig,
    cell: BenchCell,
    site: SitePack,
    sessions_root: Path,
    existing: dict[BenchCell, tuple[SessionInfo, Path]],
) -> Path:
    brief = config.briefs[cell.brief_id]
    event = site.events[brief.event_id]
    sims = config.rounds * SCHEMES_PER_ROUND
    if cell.arm in AI_ARMS:
        request = SessionRequest(
            brief=brief,
            arm=ArmConfig(
                arm_id=cell.arm,
                rounds=config.rounds,
                escalation=config.escalation,
                seed=cell.seed,
            ),
            title=bench_title(config.name, cell.brief_id, cell.arm, cell.seed),
        )
        session_id = asyncio.run(run_session(request, sessions_root))
        return sessions_root / session_id
    if cell.arm == "random":
        return random_search.run_random(
            site, brief, event, sessions_root, sims=sims, seed=cell.seed
        )
    if cell.arm == "nsga":
        return nsga.run_nsga(
            site, brief, event, sessions_root, sims=sims, seed=cell.seed
        )
    if cell.arm == "hybrid":
        source = existing.get(BenchCell(cell.brief_id, "ultrafast", cell.seed))
        if source is None:
            raise ValueError(
                f"hybrid arm needs a completed ultrafast session for "
                f"{cell.brief_id} seed {cell.seed}"
            )
        _, source_dir = source
        return hybrid.run_hybrid(
            site,
            brief,
            event,
            sessions_root,
            source_dir,
            sims=sims,
            seed=cell.seed,
        )
    raise ValueError(f"unsupported benchmark arm: {cell.arm}")


def run_config(
    config_path: Path,
    *,
    results_dir: Path,
    data_dir: Path | None = None,
    settings: Settings | None = None,
    echo: Callable[[str], None] = print,
) -> RunResult:
    """Run every missing (brief, arm, seed) cell sequentially and store results."""
    settings = settings if settings is not None else get_settings()
    config = load_config(config_path)
    site = load(config.site_id)
    validate_config_for_site(config, site)
    sessions_dir = results_dir / "sessions"
    existing: dict[BenchCell, tuple[SessionInfo, Path]] = {}
    for info, path, events in load_completed_sessions(sessions_dir):
        cell = benchmark_cell(info, events, config, include_hybrid_source=True)
        if cell is not None:
            previous = existing.get(cell)
            if previous is None or (info.created_utc, info.session_id) > (
                previous[0].created_utc,
                previous[0].session_id,
            ):
                existing[cell] = (info, path)
    missing = [cell for cell in config.cells if cell not in existing]
    _preflight_keys(config, settings, missing)
    sessions_root = (
        data_dir if data_dir is not None else settings.data_dir
    ) / "sessions"
    if sessions_root.resolve() == sessions_dir.resolve():
        raise ValueError("live and evidence session roots must be separate")

    hardware = capture_hardware() if missing else None
    ran: list[tuple[BenchCell, str]] = []
    skipped: list[tuple[BenchCell, str]] = []
    for cell in config.cells:
        if cell in existing:
            info, _path = existing[cell]
            skipped.append((cell, info.session_id))
            echo(f"skip {cell.brief_id} {cell.arm} seed {cell.seed}: {info.session_id}")
            continue
        source_dir = _run_cell(config, cell, site, sessions_root, existing)
        original, events = read_completed_session(source_dir)
        original = original.model_copy(update={"hardware": hardware})
        marker = bench_title(config.name, cell.brief_id, cell.arm, cell.seed)
        info = original.model_copy(update={"title": marker})
        if benchmark_cell(info, events, config) != cell:
            raise ValueError(f"incompatible benchmark session: {source_dir}")
        metadata = source_dir / "session.json"
        temp = metadata.with_suffix(".json.tmp")
        # Keep the original title and log intact; only the copy needs the marker.
        temp.write_text(original.model_dump_json(indent=2) + "\n", encoding="utf-8")
        temp.replace(metadata)
        dest = store_benchmark_session(
            source_dir, sessions_dir / info.session_id, title=marker
        )
        existing[cell] = (info, dest)
        ran.append((cell, info.session_id))
        echo(f"ran {cell.brief_id} {cell.arm} seed {cell.seed}: {info.session_id}")
    echo(f"bench run complete: {len(ran)} ran, {len(skipped)} skipped")
    return RunResult(ran=tuple(ran), skipped=tuple(skipped))
