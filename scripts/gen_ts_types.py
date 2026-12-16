#!/usr/bin/env python3
"""Generate web/src/contracts.ts from breakline.contracts."""

from __future__ import annotations

import inspect
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

from pydantic import BaseModel, TypeAdapter
from pydantic.json_schema import DEFAULT_REF_TEMPLATE, models_json_schema

import breakline.contracts as contracts

REPO_ROOT = Path(__file__).resolve().parents[1]
SCHEMA_PATH = REPO_ROOT / "web" / "src" / "contracts.schema.json"
TS_PATH = REPO_ROOT / "web" / "src" / "contracts.ts"


def exported_models() -> list[type[BaseModel]]:
    """Return the contract models defined in breakline.contracts."""
    models: list[type[BaseModel]] = []
    for name, obj in vars(contracts).items():
        if name.startswith("_") or obj is contracts.Model:
            continue
        if (
            inspect.isclass(obj)
            and issubclass(obj, BaseModel)
            and obj.__module__ == contracts.__name__
        ):
            models.append(obj)
    return models


def build_contracts_schema() -> dict[str, Any]:
    """Build one JSON Schema containing every contract model and SessionEvent."""
    model_pairs = [(model, "validation") for model in exported_models()]
    _, schema = models_json_schema(model_pairs, ref_template=DEFAULT_REF_TEMPLATE)
    definitions = schema.setdefault("$defs", {})

    event_schema = TypeAdapter(contracts.SessionEvent).json_schema(
        ref_template=DEFAULT_REF_TEMPLATE
    )
    event_definitions = event_schema.pop("$defs", {})
    definitions.update(event_definitions)
    definitions["SessionEvent"] = event_schema

    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        **schema,
    }


def write_schema(path: Path = SCHEMA_PATH) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(build_contracts_schema(), indent=2) + "\n", encoding="utf-8"
    )
    return path


def generate_types(schema_path: Path = SCHEMA_PATH, ts_path: Path = TS_PATH) -> None:
    web_dir = REPO_ROOT / "web"
    cwd = web_dir if web_dir.is_dir() else REPO_ROOT
    ts_path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "npx",
            "json-schema-to-typescript",
            "--input",
            str(schema_path),
            "--output",
            str(ts_path),
            "--unreachableDefinitions",
        ],
        cwd=cwd,
        check=True,
    )


def main() -> int:
    schema_path = write_schema()
    generate_types(schema_path)
    print(
        f"Wrote {schema_path.relative_to(REPO_ROOT)} and {TS_PATH.relative_to(REPO_ROOT)}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
