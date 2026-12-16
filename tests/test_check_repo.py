"""Tests for the repository hygiene script."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "check_repo.py"


def load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("check_repo", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_clean_tree_passes(tmp_path: Path) -> None:
    module = load_script()
    (tmp_path / "breakline").mkdir()
    (tmp_path / "breakline" / "ok.py").write_text("value = 1\n", encoding="utf-8")

    assert module.check(tmp_path) == []


def test_docs_reference_is_reported(tmp_path: Path) -> None:
    module = load_script()
    (tmp_path / "breakline").mkdir()
    token = "docs" + "/"
    (tmp_path / "breakline" / "bad.py").write_text(
        f'path = "{token}file.md"\n', encoding="utf-8"
    )

    errors = module.check(tmp_path)

    assert any("internal documentation folder" in error for error in errors)


def test_secret_pattern_is_reported(tmp_path: Path) -> None:
    module = load_script()
    (tmp_path / "breakline").mkdir()
    secret = "f" + "w_" + "abcdef123456"
    (tmp_path / "breakline" / "bad.py").write_text(
        f'key = "{secret}"\n', encoding="utf-8"
    )

    errors = module.check(tmp_path)

    assert any("secret-like" in error for error in errors)


def test_internal_docs_are_not_scanned(tmp_path: Path) -> None:
    module = load_script()
    docs = tmp_path / ("docs")
    docs.mkdir()
    token = "docs" + "/"
    (docs / "note.md").write_text(
        f'see {token} and "f' + 'w_abcdef"\n', encoding="utf-8"
    )

    assert module.check(tmp_path) == []


def test_size_limits(tmp_path: Path, monkeypatch) -> None:
    module = load_script()
    monkeypatch.setattr(module, "MAX_FILE_BYTES", 10)
    (tmp_path / "big.bin").write_bytes(b"x" * 20)

    errors = module.check(tmp_path)

    assert any("file is" in error for error in errors)
