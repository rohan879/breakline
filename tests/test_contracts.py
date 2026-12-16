"""Tests for the shared contract models."""

from __future__ import annotations

from typing import get_args

from pydantic import TypeAdapter

import breakline.contracts as contracts


def test_session_event_union_has_all_event_types() -> None:
    union = get_args(contracts.SessionEvent)[0]
    assert len(get_args(union)) == 9

    schema = TypeAdapter(contracts.SessionEvent).json_schema()
    assert schema["discriminator"]["propertyName"] == "type"
    assert len(schema["oneOf"]) == 9


def test_session_event_args_are_accessible() -> None:
    assert len(contracts.SessionEvent.__args__) >= 1


def test_core_contract_models_exist() -> None:
    for name in (
        "SiteManifest",
        "Event",
        "Scheme",
        "Brief",
        "RunMetrics",
        "RunRecord",
        "SessionInfo",
        "SessionEvent",
        "ProposerOutput",
    ):
        assert hasattr(contracts, name)
