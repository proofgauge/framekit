from __future__ import annotations

import json
from pathlib import Path

import pytest

from framekit.errors import SchemaError
from framekit.validate import load_schema, validate_project_data, validate_schema
from helpers import slideshow_project, write_project


def test_schema_loads_and_declares_tracks() -> None:
    schema = load_schema()
    assert schema["title"] == "framekit project"
    assert "tracks" in schema["required"]


def test_valid_project_passes_schema(project_dir: Path) -> None:
    data = slideshow_project()
    validate_schema(data)
    project, timeline = validate_project_data(data, project_dir)
    assert project.width == 640
    assert timeline.duration == pytest.approx(2.1)


def test_schema_rejects_unknown_aspect() -> None:
    data = slideshow_project()
    data["aspect"] = "3:2"
    with pytest.raises(SchemaError):
        validate_schema(data)


def test_schema_rejects_missing_src_for_image() -> None:
    data = slideshow_project()
    del data["tracks"][0]["clips"][0]["src"]
    with pytest.raises(SchemaError):
        validate_project_data(data, Path("."), require_assets=False)


def test_builtin_templates_match_schema() -> None:
    root = Path(__file__).resolve().parents[1] / "src" / "framekit" / "templates"
    for path in root.glob("*.json"):
        validate_schema(json.loads(path.read_text(encoding="utf-8")))


def test_validate_file_roundtrip(project_dir: Path) -> None:
    path = write_project(project_dir, slideshow_project())
    from framekit.validate import validate_project_file

    project, timeline = validate_project_file(path)
    assert project.name == "smoke_slideshow"
    assert timeline.tracks[0].clips[0].duration == 1.2
