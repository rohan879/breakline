"""Export sessions and their site assets into a static replay bundle (AI §7)."""

from __future__ import annotations

import json
import shutil
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

from pydantic import TypeAdapter

from breakline.config import get_settings
from breakline.contracts import SessionEvent, SessionInfo, SiteSummary
from breakline.session.index import RESULTS_DIR, build_index, site_summary
from breakline.sites.sitepack import SITEPACKS_ROOT

MB = 1024 * 1024
WARN_BYTES = 80 * MB
MAX_BYTES = 150 * MB
DEFAULT_DEST = Path("web/public/replays")

_EVENT = TypeAdapter(SessionEvent)


class ExportError(ValueError):
    """The replay bundle cannot be built."""


@dataclass(frozen=True)
class ExportResult:
    dest: Path
    sessions: tuple[str, ...]
    sites: tuple[str, ...]
    total_bytes: int
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class _SessionPlan:
    session_id: str
    source: Path
    info: SessionInfo
    rewrites: dict[str, bytes]


@dataclass(frozen=True)
class _SitePlan:
    site_id: str
    source: Path
    manifest: dict


def _path_segment(value: str) -> str:
    if value in {"", ".", ".."} or any(c in value for c in "/\\:\0"):
        raise ExportError(f"not a file path segment: {value!r}")
    return value


def _tree_files(root: Path) -> dict[str, Path]:
    if not root.is_dir():
        return {}
    return {
        path.relative_to(root).as_posix(): path
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def _under(rel: str, prefix: str) -> bool:
    return rel == prefix or rel.startswith(prefix + "/")


def _format_mb(value: int) -> str:
    return f"{value / MB:.1f} MB"


def _write_atomic(path: Path, data: bytes) -> None:
    temp = path.with_name(path.name + ".tmp")
    temp.write_bytes(data)
    temp.replace(path)


def _check_destination(dest: Path, sources: Sequence[Path]) -> None:
    resolved = dest.resolve()
    for source in sources:
        root = source.resolve()
        if resolved.is_relative_to(root) or root.is_relative_to(resolved):
            raise ExportError(f"replay destination overlaps source: {source}")
    for part in ("sessions", "sites"):
        if (dest / part).is_symlink():
            raise ExportError(f"replay destination contains a linked {part} directory")


def _check_frames(folder: Path) -> None:
    root = folder.resolve()
    with (folder / "events.jsonl").open(encoding="utf-8") as stream:
        for line in stream:
            if not line.strip():
                continue
            try:
                event = _EVENT.validate_json(line)
            except ValueError as exc:
                raise ExportError(f"invalid event in {folder.name}") from exc
            if event.type != "run.completed" or event.record.frames_file is None:
                continue
            ref = Path(event.record.frames_file)
            frame = folder / ref
            if (
                ref.is_absolute()
                or not frame.resolve().is_relative_to(root)
                or not frame.is_file()
            ):
                raise ExportError(f"missing or invalid frame in {folder.name}: {ref}")


def _publish(stage: Path, dest: Path, prefixes: Sequence[str]) -> None:
    """Install completed trees, restoring all prior entries if publication fails."""
    if not dest.exists():
        stage.replace(dest)
        return
    backup = stage.parent / "backup"
    installed: list[Path] = []
    moved: list[tuple[Path, Path]] = []
    try:
        for prefix in prefixes:
            target = dest / prefix
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.exists() or target.is_symlink():
                saved = backup / prefix
                saved.parent.mkdir(parents=True, exist_ok=True)
                target.rename(saved)
                moved.append((saved, target))
            (stage / prefix).replace(target)
            installed.append(target)
        # Publish the only file readers use to discover new sessions last.
        (stage / "index.json").replace(dest / "index.json")
    except BaseException:
        for target in reversed(installed):
            target.rename(stage / target.relative_to(dest))
        for saved, target in reversed(moved):
            saved.rename(target)
        raise


def _titled_events(raw: bytes, title: str) -> bytes:
    """Rewrite the embedded SessionInfo title in session.started events."""
    out: list[bytes] = []
    for line in raw.splitlines(keepends=True):
        stripped = line.strip()
        if not stripped:
            out.append(line)
            continue
        try:
            data = json.loads(stripped)
        except json.JSONDecodeError:
            out.append(line)
            continue
        if not (
            isinstance(data, dict)
            and data.get("type") == "session.started"
            and isinstance(data.get("session"), dict)
        ):
            out.append(line)
            continue
        data["session"]["title"] = title
        try:
            event = _EVENT.validate_python(data)
        except ValueError as exc:
            raise ExportError(f"invalid session.started event: {exc}") from exc
        newline = b"\n" if line.endswith(b"\n") else b""
        out.append(_EVENT.dump_json(event, exclude_unset=True) + newline)
    return b"".join(out)


def _load_session_plan(
    sessions_root: Path, session_id: str, title: str
) -> _SessionPlan:
    _path_segment(session_id)
    source = sessions_root / session_id
    if not (source / "session.json").is_file():
        raise ExportError(f"unknown session: {session_id}")
    if not (source / "events.jsonl").is_file():
        raise ExportError(f"session {session_id} has no events.jsonl")
    try:
        info = SessionInfo.model_validate_json((source / "session.json").read_bytes())
    except (OSError, ValueError) as exc:
        raise ExportError(f"cannot read session {session_id}: {exc}") from exc
    if info.session_id != session_id:
        raise ExportError(
            f"session directory {session_id} contains session {info.session_id!r}"
        )
    _check_frames(source)
    rewrites: dict[str, bytes] = {}
    if title:
        info = info.model_copy(update={"title": title})
        rewrites["session.json"] = (
            info.model_dump_json(indent=2, exclude_unset=True) + "\n"
        ).encode("utf-8")
        rewrites["events.jsonl"] = _titled_events(
            (source / "events.jsonl").read_bytes(), title
        )
    return _SessionPlan(
        session_id=session_id, source=source, info=info, rewrites=rewrites
    )


def _load_site_plan(sitepacks_root: Path, site_id: str) -> _SitePlan:
    _path_segment(site_id)
    source = sitepacks_root / site_id
    manifest_path = source / "manifest.json"
    if not manifest_path.is_file():
        raise ExportError(f"unknown site: {site_id}")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ExportError(f"cannot read site manifest for {site_id}: {exc}") from exc
    if not isinstance(manifest, dict):
        raise ExportError(f"invalid site manifest for {site_id}")
    named = manifest.get("site_id")
    if named is not None and named != site_id:
        raise ExportError(f"site pack {site_id} manifest names {named!r}")
    return _SitePlan(site_id=site_id, source=source, manifest=manifest)


def _dest_sessions(dest: Path, skip: set[str]) -> list[SessionInfo]:
    out: list[SessionInfo] = []
    root = dest / "sessions"
    if not root.is_dir():
        return out
    for path in sorted(root.glob("*/session.json")):
        if path.parent.name in skip:
            continue
        try:
            out.append(SessionInfo.model_validate_json(path.read_bytes()))
        except (OSError, ValueError):
            continue
    return out


def _dest_sites(dest: Path, skip: set[str], results_dir: Path) -> list[SiteSummary]:
    out: list[SiteSummary] = []
    root = dest / "sites"
    if not root.is_dir():
        return out
    for path in sorted(root.glob("*/manifest.json")):
        if path.parent.name in skip:
            continue
        try:
            manifest = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(manifest, dict):
            continue
        site_id = manifest.get("site_id") or path.parent.name
        out.append(site_summary(site_id, manifest, results_dir=results_dir))
    return out


def export_replays(
    session_ids: Sequence[str],
    dest: Path = DEFAULT_DEST,
    *,
    title: str = "",
    sessions_root: Path | None = None,
    sitepacks_root: Path = SITEPACKS_ROOT,
    results_dir: Path = RESULTS_DIR,
    warn_bytes: int | None = None,
    max_bytes: int | None = None,
) -> ExportResult:
    """Copy sessions, site assets and a rewritten index.json into dest (AI §7)."""
    warn_limit = WARN_BYTES if warn_bytes is None else warn_bytes
    fail_limit = MAX_BYTES if max_bytes is None else max_bytes
    if not session_ids:
        raise ExportError("no sessions to export")
    unique_ids = list(dict.fromkeys(session_ids))
    root = (
        sessions_root
        if sessions_root is not None
        else get_settings().data_dir / "sessions"
    )
    if dest.exists() and not dest.is_dir():
        raise ExportError(f"replay destination is not a directory: {dest}")

    session_plans = [
        _load_session_plan(root, session_id, title) for session_id in unique_ids
    ]
    site_ids = sorted({plan.info.site_id for plan in session_plans})
    site_plans = [_load_site_plan(sitepacks_root, site_id) for site_id in site_ids]

    _check_destination(
        dest,
        [
            root,
            sitepacks_root,
            *(p.source for p in session_plans),
            *(p.source for p in site_plans),
        ],
    )
    sessions = _dest_sessions(dest, set(unique_ids)) + [
        plan.info for plan in session_plans
    ]
    sites = _dest_sites(dest, set(site_ids), results_dir) + [
        site_summary(plan.site_id, plan.manifest, results_dir=results_dir)
        for plan in site_plans
    ]
    index = build_index(sites, sessions)
    index_bytes = (index.model_dump_json(indent=2) + "\n").encode("utf-8")

    replace_prefixes = [f"sessions/{sid}" for sid in unique_ids] + [
        f"sites/{site_id}" for site_id in site_ids
    ]
    planned: dict[str, int] = {}
    for rel, path in _tree_files(dest).items():
        if rel == "index.json" or any(_under(rel, p) for p in replace_prefixes):
            continue
        planned[rel] = path.stat().st_size
    for plan in session_plans:
        for rel, path in _tree_files(plan.source).items():
            data = plan.rewrites.get(rel)
            planned[f"sessions/{plan.session_id}/{rel}"] = (
                len(data) if data is not None else path.stat().st_size
            )
    for plan in site_plans:
        planned[f"sites/{plan.site_id}/manifest.json"] = (
            (plan.source / "manifest.json").stat().st_size
        )
        for sub in ("web", "events"):
            for rel, path in _tree_files(plan.source / sub).items():
                planned[f"sites/{plan.site_id}/{sub}/{rel}"] = path.stat().st_size
    planned["index.json"] = len(index_bytes)

    total_bytes = sum(planned.values())
    if total_bytes > fail_limit:
        raise ExportError(
            f"replay folder would be {_format_mb(total_bytes)} "
            f"(limit {_format_mb(fail_limit)})"
        )
    warnings: list[str] = []
    if total_bytes > warn_limit:
        warnings.append(
            f"replay folder is {_format_mb(total_bytes)} "
            f"(warning threshold {_format_mb(warn_limit)})"
        )

    dest.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=dest.parent, prefix=".replay-") as tmp:
        stage = Path(tmp) / "bundle"
        for plan in session_plans:
            target = stage / "sessions" / plan.session_id
            shutil.copytree(plan.source, target)
            for rel, data in plan.rewrites.items():
                _write_atomic(target / rel, data)
            _check_frames(target)
        for site in site_plans:
            target = stage / "sites" / site.site_id
            target.mkdir(parents=True)
            shutil.copy2(site.source / "manifest.json", target / "manifest.json")
            for sub in ("web", "events"):
                shutil.copytree(site.source / sub, target / sub)
        _write_atomic(stage / "index.json", index_bytes)
        _publish(stage, dest, replace_prefixes)

    return ExportResult(
        dest=dest,
        sessions=tuple(unique_ids),
        sites=tuple(site_ids),
        total_bytes=total_bytes,
        warnings=tuple(warnings),
    )
