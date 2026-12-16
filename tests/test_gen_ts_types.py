"""Tests for the TypeScript type generator."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "gen_ts_types.py"


def load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("gen_ts_types", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_schema_contains_models_and_session_event_union() -> None:
    module = load_script()
    schema = module.build_contracts_schema()
    defs = schema["$defs"]

    for name in (
        "SiteManifest",
        "Scheme",
        "RunRecord",
        "SessionInfo",
        "ProposerOutput",
        "SessionEvent",
    ):
        assert name in defs

    session_event = defs["SessionEvent"]
    assert "oneOf" in session_event
    assert len(session_event["oneOf"]) == 9
    assert session_event["oneOf"][0]["$ref"].startswith("#/$defs/")
    assert session_event["discriminator"]["propertyName"] == "type"
