#!/usr/bin/env python3
"""Repository hygiene checks used by CI."""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SELF_PATH = "scripts/check_repo.py"
DOCS_TOKEN = "docs" + "/"
SECRET_PREFIXES = ("f" + "w_", "sk-" + "ant-")
SECRET_PATTERNS = tuple(re.compile(re.escape(prefix)) for prefix in SECRET_PREFIXES)
DOCS_SCOPE_PREFIXES = (
    "breakline/",
    "engine/",
    "web/src/",
    "scripts/",
    "tests/",
    "docker/",
)
DOCS_SCOPE_FILES = {"pyproject.toml", "web/package.json"}
FORBIDDEN_TRACKED_PREFIXES = (
    "var/",
    "data/raw/",
    ".claude/settings.local.json",
    ".claude/commands/",
)
MAX_FILE_BYTES = 50 * 1024 * 1024
MAX_SITE_PACK_BYTES = 25 * 1024 * 1024
MAX_REPLAYS_BYTES = 150 * 1024 * 1024


def tracked_files(root: Path) -> list[str]:
    """List files tracked by git, falling back to a working-tree walk."""
    try:
        output = subprocess.check_output(
            ["git", "-C", str(root), "ls-files", "-z"],
            stderr=subprocess.DEVNULL,
        )
    except (OSError, subprocess.CalledProcessError):
        skip = {
            ".git",
            ".venv",
            "node_modules",
            "__pycache__",
            ".pytest_cache",
            ".ruff_cache",
        }
        return sorted(
            path.relative_to(root).as_posix()
            for path in root.rglob("*")
            if path.is_file() and not any(part in skip for part in path.parts)
        )
    return [entry for entry in output.decode("utf-8", "replace").split("\0") if entry]


def dir_size(path: Path) -> int:
    return sum(p.stat().st_size for p in path.rglob("*") if p.is_file())


def _in_docs_scope(rel: str) -> bool:
    return rel in DOCS_SCOPE_FILES or rel.startswith(DOCS_SCOPE_PREFIXES)


def check(root: Path = REPO_ROOT) -> list[str]:
    """Return every hygiene violation found under root."""
    errors: list[str] = []
    files = tracked_files(root)

    for rel in files:
        if rel.startswith("docs" + "/"):
            continue
        if rel == ".env" or rel.startswith(FORBIDDEN_TRACKED_PREFIXES):
            errors.append(f"{rel}: must not be tracked")
        path = root / rel
        if not path.is_file():
            continue
        size = path.stat().st_size
        if size > MAX_FILE_BYTES:
            errors.append(f"{rel}: file is {size} bytes (limit {MAX_FILE_BYTES})")
        if rel == SELF_PATH:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        if _in_docs_scope(rel) and DOCS_TOKEN in text:
            errors.append(f"{rel}: references the internal documentation folder")
        for pattern in SECRET_PATTERNS:
            if pattern.search(text):
                errors.append(f"{rel}: contains a secret-like key prefix")
                break

    sitepacks = root / "sitepacks"
    if sitepacks.is_dir():
        for site_dir in sorted(sitepacks.iterdir()):
            if site_dir.is_dir():
                size = dir_size(site_dir)
                if size > MAX_SITE_PACK_BYTES:
                    errors.append(
                        f"sitepacks/{site_dir.name}: {size} bytes (limit {MAX_SITE_PACK_BYTES})"
                    )

    replays = root / "web" / "public" / "replays"
    if replays.is_dir():
        size = dir_size(replays)
        if size > MAX_REPLAYS_BYTES:
            errors.append(
                f"web/public/replays: {size} bytes (limit {MAX_REPLAYS_BYTES})"
            )

    return errors


def main() -> int:
    errors = check()
    if errors:
        for error in errors:
            print(error, file=sys.stderr)
        return 1
    print("ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
