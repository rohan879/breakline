"""Replay export and static index tests (AI §7, CONTRACTS §6)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
from pydantic import TypeAdapter
from typer.testing import CliRunner

from breakline.cli import app
from breakline.cli import session as session_cli
from breakline.config import Settings
from breakline.contracts import DataIndex, SessionEvent, SessionInfo, SiteSummary
from breakline.session import export as export_mod
from breakline.session.export import ExportError, export_replays
from breakline.sites.sitepack import SITEPACKS_ROOT

FIXTURE_ROOT = Path("tests/fixtures/sessions")
FIXTURE = FIXTURE_ROOT / "tiny-fixture"
EVENT = TypeAdapter(SessionEvent)
runner = CliRunner()


def _results(tmp_path: Path) -> Path:
    return tmp_path / "results"


def _copy_session(root: Path, session_id: str, created_utc: str) -> Path:
    """Copy tiny-fixture under a new ID with its own timestamp."""
    target = root / session_id
    shutil.copytree(FIXTURE, target)
    info = SessionInfo.model_validate_json((target / "session.json").read_bytes())
    updated = info.model_copy(
        update={"session_id": session_id, "created_utc": created_utc}
    )
    (target / "session.json").write_text(
        updated.model_dump_json(indent=2) + "\n", encoding="utf-8"
    )
    lines = (target / "events.jsonl").read_text(encoding="utf-8").splitlines()
    started = json.loads(lines[0])
    started["session"]["session_id"] = session_id
    started["session"]["created_utc"] = created_utc
    lines[0] = json.dumps(started, separators=(",", ":"))
    (target / "events.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return target


def _write_validation(results: Path, site_id: str, csi: float) -> None:
    results.mkdir(parents=True, exist_ok=True)
    (results / f"validation_{site_id}.json").write_text(
        json.dumps(
            {
                "site_id": site_id,
                "primary_event": "synth",
                "windows": {"full": {"events": [{"event_id": "synth", "csi": csi}]}},
            }
        ),
        encoding="utf-8",
    )


def test_export_copies_session_and_referenced_site_assets(tmp_path: Path) -> None:
    dest = tmp_path / "replays"
    result = export_replays(
        ["tiny-fixture"],
        dest,
        sessions_root=FIXTURE_ROOT,
        results_dir=_results(tmp_path),
    )

    assert result.dest == dest
    assert result.sessions == ("tiny-fixture",)
    assert result.sites == ("tiny",)
    assert result.warnings == ()

    for name in ("session.json", "events.jsonl"):
        assert (dest / "sessions/tiny-fixture" / name).read_bytes() == (
            FIXTURE / name
        ).read_bytes()
    for path in (FIXTURE / "runs").glob("*.blf.gz"):
        assert (
            dest / "sessions/tiny-fixture/runs" / path.name
        ).read_bytes() == path.read_bytes()

    pack = SITEPACKS_ROOT / "tiny"
    assert (dest / "sites/tiny/manifest.json").read_bytes() == (
        pack / "manifest.json"
    ).read_bytes()
    source_web = {
        path.relative_to(pack / "web").as_posix(): path.read_bytes()
        for path in (pack / "web").rglob("*")
        if path.is_file()
    }
    copied_web = {
        path.relative_to(dest / "sites/tiny/web").as_posix(): path.read_bytes()
        for path in (dest / "sites/tiny/web").rglob("*")
        if path.is_file()
    }
    assert copied_web == source_web
    for path in (pack / "events").glob("*.json"):
        assert (dest / "sites/tiny/events" / path.name).read_bytes() == (
            path.read_bytes()
        )
    for name in (
        "dem.npy",
        "channel.npy",
        "chan_dist.npy",
        "buildings.geojson",
        "building_cells.npz",
        "areas.geojson",
        "alignments.geojson",
        "bank_profiles.json",
        "defences_ea.geojson",
    ):
        assert not (dest / "sites/tiny" / name).exists()

    index = DataIndex.model_validate_json((dest / "index.json").read_bytes())
    assert index.sites == [
        SiteSummary(
            site_id="tiny",
            name="Tiny",
            river="Synthetic",
            validated=False,
            csi=None,
        )
    ]
    assert index.sessions == [
        SessionInfo.model_validate_json((FIXTURE / "session.json").read_bytes())
    ]
    actual_size = sum(path.stat().st_size for path in dest.rglob("*") if path.is_file())
    assert result.total_bytes == actual_size


def test_export_title_rewrites_session_and_started_event(tmp_path: Path) -> None:
    source_info_bytes = (FIXTURE / "session.json").read_bytes()
    source_events_bytes = (FIXTURE / "events.jsonl").read_bytes()
    dest = tmp_path / "replays"

    export_replays(
        ["tiny-fixture"],
        dest,
        title="race:ultrafast-vs-standard",
        sessions_root=FIXTURE_ROOT,
        results_dir=_results(tmp_path),
    )

    info = SessionInfo.model_validate_json(
        (dest / "sessions/tiny-fixture/session.json").read_bytes()
    )
    assert info.title == "race:ultrafast-vs-standard"
    index = DataIndex.model_validate_json((dest / "index.json").read_bytes())
    assert index.sessions[0].title == "race:ultrafast-vs-standard"

    source_lines = source_events_bytes.splitlines()
    copied_lines = (
        (dest / "sessions/tiny-fixture/events.jsonl").read_bytes().splitlines()
    )
    assert len(copied_lines) == len(source_lines)
    events = [EVENT.validate_json(line) for line in copied_lines]
    assert events[0].type == "session.started"
    assert events[0].session.title == "race:ultrafast-vs-standard"
    assert copied_lines[1:] == source_lines[1:]
    original_started = json.loads(source_lines[0])
    copied_started = json.loads(copied_lines[0])
    original_started["session"]["title"] = "race:ultrafast-vs-standard"
    assert copied_started == original_started

    assert (FIXTURE / "session.json").read_bytes() == source_info_bytes
    assert (FIXTURE / "events.jsonl").read_bytes() == source_events_bytes


def test_export_rewrites_index_from_destination(tmp_path: Path) -> None:
    sessions_root = tmp_path / "sessions"
    shutil.copytree(FIXTURE, sessions_root / "tiny-fixture")
    _copy_session(sessions_root, "second", "2026-12-18T00:00:00Z")
    dest = tmp_path / "replays"
    results = _results(tmp_path)

    export_replays(["second"], dest, sessions_root=sessions_root, results_dir=results)
    export_replays(
        ["tiny-fixture"], dest, sessions_root=sessions_root, results_dir=results
    )

    index = DataIndex.model_validate_json((dest / "index.json").read_bytes())
    assert [site.site_id for site in index.sites] == ["tiny"]
    assert [session.session_id for session in index.sessions] == [
        "tiny-fixture",
        "second",
    ]
    assert [session.title for session in index.sessions] == [
        "Tiny development fixture",
        "Tiny development fixture",
    ]

    export_replays(
        ["second"],
        dest,
        title="Updated",
        sessions_root=sessions_root,
        results_dir=results,
    )
    updated = DataIndex.model_validate_json((dest / "index.json").read_bytes())
    assert [session.session_id for session in updated.sessions] == [
        "tiny-fixture",
        "second",
    ]
    assert [session.title for session in updated.sessions] == [
        "Tiny development fixture",
        "Updated",
    ]


@pytest.mark.parametrize("bad", ["missing", "../tiny-fixture", "a/b", ""])
def test_export_rejects_bad_session_ids(tmp_path: Path, bad: str) -> None:
    dest = tmp_path / "replays"
    with pytest.raises(ExportError):
        export_replays(
            [bad],
            dest,
            sessions_root=FIXTURE_ROOT,
            results_dir=_results(tmp_path),
        )
    assert not dest.exists()


def test_export_rejects_unknown_site(tmp_path: Path) -> None:
    sessions_root = tmp_path / "sessions"
    target = _copy_session(sessions_root, "other", "2026-12-18T00:00:00Z")
    info = SessionInfo.model_validate_json((target / "session.json").read_bytes())
    (target / "session.json").write_text(
        info.model_copy(update={"site_id": "missing_site"}).model_dump_json(indent=2)
        + "\n",
        encoding="utf-8",
    )
    dest = tmp_path / "replays"
    with pytest.raises(ExportError, match="unknown site"):
        export_replays(
            ["other"],
            dest,
            sessions_root=sessions_root,
            results_dir=_results(tmp_path),
        )
    assert not dest.exists()


def test_export_size_thresholds_match_spec() -> None:
    assert export_mod.WARN_BYTES == 80 * 1024 * 1024
    assert export_mod.MAX_BYTES == 150 * 1024 * 1024


def test_export_warns_and_fails_on_replay_folder_size(tmp_path: Path) -> None:
    dest = tmp_path / "replays"
    result = export_replays(
        ["tiny-fixture"],
        dest,
        sessions_root=FIXTURE_ROOT,
        results_dir=_results(tmp_path),
        warn_bytes=10,
        max_bytes=10**9,
    )
    assert result.warnings
    assert "warning threshold" in result.warnings[0]

    # Re-exporting replaces files instead of counting them twice.
    again = export_replays(
        ["tiny-fixture"],
        dest,
        sessions_root=FIXTURE_ROOT,
        results_dir=_results(tmp_path),
        max_bytes=result.total_bytes,
    )
    assert again.total_bytes == result.total_bytes
    assert again.warnings == ()

    failed_dest = tmp_path / "too_big"
    with pytest.raises(ExportError, match="limit"):
        export_replays(
            ["tiny-fixture"],
            failed_dest,
            sessions_root=FIXTURE_ROOT,
            results_dir=_results(tmp_path),
            max_bytes=10,
        )
    assert not failed_dest.exists()

    existing = tmp_path / "existing"
    existing.mkdir()
    (existing / "keep.txt").write_text("keep", encoding="utf-8")
    with pytest.raises(ExportError, match="limit"):
        export_replays(
            ["tiny-fixture"],
            existing,
            sessions_root=FIXTURE_ROOT,
            results_dir=_results(tmp_path),
            max_bytes=10,
        )
    assert [path.name for path in existing.iterdir()] == ["keep.txt"]


@pytest.mark.parametrize(
    "csi,validated", [(0.60, True), (0.5999, False), (0.826, True)]
)
def test_export_reads_csi_and_validated_badge(
    tmp_path: Path, csi: float, validated: bool
) -> None:
    results = _results(tmp_path)
    _write_validation(results, "tiny", csi)
    dest = tmp_path / "replays"
    export_replays(
        ["tiny-fixture"], dest, sessions_root=FIXTURE_ROOT, results_dir=results
    )
    index = DataIndex.model_validate_json((dest / "index.json").read_bytes())
    assert index.sites[0].csi == csi
    assert index.sites[0].validated is validated


@pytest.fixture
def cli_data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "var"
    shutil.copytree(FIXTURE, root / "sessions" / "tiny-fixture")
    settings = Settings(_env_file=None, data_dir=root)
    monkeypatch.setattr(session_cli, "get_settings", lambda: settings)
    return root


def test_export_cli_builds_replay_bundle(tmp_path: Path, cli_data: Path) -> None:
    dest = tmp_path / "replays"
    result = runner.invoke(
        app,
        [
            "export",
            "tiny-fixture",
            "--dest",
            str(dest),
            "--title",
            "Showcase",
        ],
    )

    assert result.exit_code == 0, result.output
    assert "tiny-fixture" in result.output
    assert "tiny" in result.output
    index = DataIndex.model_validate_json((dest / "index.json").read_bytes())
    assert index.sessions[0].title == "Showcase"
    assert (dest / "sites/tiny/manifest.json").is_file()
    assert (dest / "sessions/tiny-fixture/runs/b-nothing.blf.gz").is_file()


def test_export_cli_reports_unknown_session(tmp_path: Path, cli_data: Path) -> None:
    dest = tmp_path / "replays"
    result = runner.invoke(app, ["export", "nope", "--dest", str(dest)])

    assert result.exit_code == 2
    assert "unknown session" in result.stderr
    assert not dest.exists()


def test_export_cli_warns_above_warning_threshold(
    tmp_path: Path, cli_data: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(export_mod, "WARN_BYTES", 1)
    dest = tmp_path / "replays"
    result = runner.invoke(app, ["export", "tiny-fixture", "--dest", str(dest)])

    assert result.exit_code == 0, result.output
    assert "Warning:" in result.stderr
    assert (dest / "index.json").is_file()


def _snapshot(folder: Path) -> dict[str, bytes]:
    return {
        str(p.relative_to(folder)): p.read_bytes()
        for p in folder.rglob("*")
        if p.is_file()
    }


@pytest.mark.parametrize("location", ["same", "nested", "alias", "child_alias", "site"])
def test_export_overlap_rejected_before_writes(tmp_path, location, monkeypatch):
    root = tmp_path / "var/sessions"
    source = root / FIXTURE.name
    shutil.copytree(FIXTURE, source)
    dest = tmp_path / "bundle"
    if location == "same":
        dest = root.parent
    elif location == "nested":
        dest = source / "bundle"
    elif location == "alias":
        dest.symlink_to(root.parent, target_is_directory=True)
    elif location == "site":
        dest = tmp_path / "packs/tiny/web"
    else:
        dest.mkdir()
        (dest / "sessions").symlink_to(root, target_is_directory=True)
    shutil.copytree(SITEPACKS_ROOT / "tiny", tmp_path / "packs/tiny")
    before = _snapshot(root)

    def fail(*args, **kwargs):
        pytest.fail("source and destination must be checked before copying or removal")

    monkeypatch.setattr(shutil, "copytree", fail)
    monkeypatch.setattr(shutil, "rmtree", fail)
    with pytest.raises(ExportError):
        export_replays(
            [FIXTURE.name], dest, sessions_root=root, sitepacks_root=tmp_path / "packs"
        )
    assert _snapshot(root) == before


@pytest.mark.parametrize("point", ["session", "site", "index", "publish"])
def test_failed_replacement_preserves_bundle(tmp_path, monkeypatch, point):
    dest = tmp_path / "out"
    export_replays([FIXTURE.name], dest, sessions_root=FIXTURE_ROOT)
    (dest / "other.txt").write_text("keep")
    before = _snapshot(dest)
    original_copy = shutil.copytree
    original_replace = Path.replace

    def copy(src, dst, *args, **kw):
        if (point == "session" and Path(src) == FIXTURE) or (
            point == "site" and Path(src).name == "events"
        ):
            raise OSError("injected")
        return original_copy(src, dst, *args, **kw)

    def replace(path, target):
        if Path(target).name == "index.json" and (
            (point == "index" and Path(target).parent != dest)
            or (
                point == "publish"
                and Path(target).parent == dest
                and "backup" not in path.parts
            )
        ):
            raise OSError("injected")
        return original_replace(path, target)

    monkeypatch.setattr(shutil, "copytree", copy)
    monkeypatch.setattr(Path, "replace", replace)
    with pytest.raises(OSError, match="injected"):
        export_replays([FIXTURE.name], dest, title="new", sessions_root=FIXTURE_ROOT)
    assert _snapshot(dest) == before


def test_rejects_missing_reference_but_allows_null(tmp_path):
    root = tmp_path / "sessions"
    source = root / FIXTURE.name
    shutil.copytree(FIXTURE, source)
    events = source / "events.jsonl"
    rows = list(map(json.loads, events.read_text().splitlines()))
    record = next(
        row["record"] for row in rows if row.get("record", {}).get("frames_file")
    )
    missing = record["frames_file"]
    (source / missing).rename(tmp_path / "removed-frame")
    dest = tmp_path / "out"
    with pytest.raises(ExportError, match="frame"):
        export_replays([FIXTURE.name], dest, sessions_root=root)
    assert not dest.exists()
    for row in rows:
        if row.get("record", {}).get("frames_file") == missing:
            row["record"]["frames_file"] = None
    events.write_text("".join(json.dumps(row) + "\n" for row in rows))
    export_replays([FIXTURE.name], dest, sessions_root=root)
