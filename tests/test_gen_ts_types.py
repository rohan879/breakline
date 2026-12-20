"""Tests for the TypeScript type generator."""

from __future__ import annotations

import importlib.util
import json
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
        "ProposedScheme",
        "TemplateElement",
        "SessionEvent",
        "EvidenceSummary",
    ):
        assert name in defs

    session_event = defs["SessionEvent"]
    assert "oneOf" in session_event
    assert len(session_event["oneOf"]) == 9
    assert session_event["oneOf"][0]["$ref"].startswith("#/$defs/")
    assert session_event["discriminator"]["propertyName"] == "type"


def test_checked_in_schema_is_current() -> None:
    module = load_script()
    expected = module.build_contracts_schema()
    actual = json.loads(
        (
            Path(__file__).resolve().parents[1]
            / "web"
            / "src"
            / "contracts.schema.json"
        ).read_text(encoding="utf-8")
    )
    assert actual == expected


def test_proposed_scheme_schema_supports_templates() -> None:
    module = load_script()
    schema = module.build_contracts_schema()
    proposed = schema["$defs"]["ProposedScheme"]
    assert "elements" in proposed["required"]
    assert "template_elements" in proposed["required"]
    assert (
        proposed["properties"]["template_elements"]["items"]["$ref"]
        == "#/$defs/TemplateElement"
    )
    template = schema["$defs"]["TemplateElement"]
    assert set(template["properties"]) == {"template_id", "crest_raise_m"}
    assert "coords" not in template["properties"]
