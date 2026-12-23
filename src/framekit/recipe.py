"""Safe JSON / YAML recipe loading. Never uses pickle or unsafe YAML tags."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import yaml

from framekit.errors import SchemaError

_YAML_SUFFIXES = {".yaml", ".yml"}
_JSON_SUFFIXES = {".json"}


def load_recipe_dict(path: str | Path) -> dict[str, Any]:
    recipe_path = Path(path)
    if not recipe_path.exists():
        raise SchemaError(f"Project file not found: {recipe_path}")
    suffix = recipe_path.suffix.lower()
    text = recipe_path.read_text(encoding="utf-8")
    if suffix in _YAML_SUFFIXES:
        try:
            data = yaml.safe_load(text)
        except yaml.YAMLError as exc:
            raise SchemaError(f"Invalid YAML in {recipe_path}: {exc}") from exc
    elif suffix in _JSON_SUFFIXES or suffix == "":
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise SchemaError(f"Invalid JSON in {recipe_path}: {exc}") from exc
    else:
        raise SchemaError(f"Unsupported recipe format '{suffix}'. Use .json, .yaml, or .yml")
    if not isinstance(data, dict):
        raise SchemaError("Project recipe must be an object")
    return data
