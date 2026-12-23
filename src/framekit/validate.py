"""Project validation against JSON Schema, Pydantic models, and assets."""

from __future__ import annotations

import json
from importlib.resources import files
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

from framekit.errors import SchemaError
from framekit.looks.engine import normalize_look
from framekit.models import Project, load_project_dict
from framekit.recipe import load_recipe_dict
from framekit.timeline import Timeline, build_timeline


def load_schema() -> dict[str, Any]:
    schema_path = files("framekit").joinpath("schema/project.schema.json")
    return json.loads(schema_path.read_text(encoding="utf-8"))


def validate_schema(data: dict[str, Any]) -> None:
    validator = Draft202012Validator(load_schema())
    errors = sorted(validator.iter_errors(data), key=lambda err: list(err.path))
    if errors:
        messages = []
        for err in errors:
            location = ".".join(str(part) for part in err.path) or "<root>"
            messages.append(f"{location}: {err.message}")
        raise SchemaError("Schema validation failed:\n  " + "\n  ".join(messages))


def validate_project_data(
    data: dict[str, Any],
    project_dir: str | Path,
    *,
    require_assets: bool = True,
) -> tuple[Project, Timeline]:
    payload = dict(data)
    if payload.get("look"):
        payload["look"] = normalize_look(str(payload["look"]))
    validate_schema(payload)
    project = load_project_dict(payload)
    timeline = build_timeline(
        project,
        project_dir,
        probe_media=require_assets,
        require_assets=require_assets,
    )
    return project, timeline


def validate_project_file(
    path: str | Path,
    *,
    require_assets: bool = True,
) -> tuple[Project, Timeline]:
    project_path = Path(path)
    data = load_recipe_dict(project_path)
    return validate_project_data(
        data,
        project_path.parent,
        require_assets=require_assets,
    )
