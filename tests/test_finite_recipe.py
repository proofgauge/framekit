"""Reject non-finite recipe values at the shared model boundary."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from framekit.errors import SchemaError
from framekit.models import load_project, load_project_dict


def _recipe() -> dict:
    return {
        "duration": 1.5,
        "tracks": [
            {"id": "v", "type": "video", "clips": [{"type": "color", "duration": 1.0}]},
            {
                "id": "a", "type": "audio",
                "clips": [{"type": "audio", "src": "reference.wav", "duration": 1.0}],
            },
        ],
        "subtitles": {"src": "reference.vtt"},
    }


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf"), "NaN", "+inf", "-inf"])
@pytest.mark.parametrize("field", ["offset", "x", "y", "start", "duration", "in", "fade_in", "fade_out"])
def test_nonfinite_clip_values_rejected(field: str, value: float | str) -> None:
    data = _recipe()
    data["tracks"][1]["clips"][0][field] = value
    with pytest.raises(SchemaError, match=field):
        load_project_dict(data)


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
@pytest.mark.parametrize("field", ["duration", "fps"])
def test_nonfinite_project_values_rejected(field: str, value: float) -> None:
    data = _recipe()
    data[field] = value
    with pytest.raises(SchemaError, match=field):
        load_project_dict(data)


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
def test_nonfinite_subtitle_offset_rejected(value: float) -> None:
    data = _recipe()
    data["subtitles"]["offset"] = value
    with pytest.raises(SchemaError, match="offset"):
        load_project_dict(data)


@pytest.mark.parametrize("format_name", ["json", "yaml"])
def test_recipe_file_nonfinite_rejected_before_media_access(
    tmp_path: Path, format_name: str,
) -> None:
    data = _recipe()
    data["tracks"][1]["clips"][0]["offset"] = float("inf")
    path = tmp_path / f"invalid.{format_name}"
    if format_name == "json":
        # CPython accepts this nonstandard token unless the application rejects it.
        path.write_text(json.dumps(data), encoding="utf-8")
    else:
        path.write_text(yaml.safe_dump(data), encoding="utf-8")
    with pytest.raises(SchemaError, match="offset"):
        load_project(path)


def test_finite_values_keep_numeric_coercion_signed_offsets_and_defaults() -> None:
    data = _recipe()
    data["tracks"][1]["clips"][0].update(
        {"offset": "-0.25", "in": 0.125, "start": 0.5, "duration": 0.8, "x": -0.1, "y": 1.1}
    )
    data["subtitles"]["offset"] = 0.25
    project = load_project_dict(data)
    clip = project.tracks[1].clips[0]
    assert (clip.offset, clip.in_point, clip.start, clip.duration, clip.x, clip.y) == (
        -0.25, 0.125, 0.5, 0.8, -0.1, 1.1
    )
    assert project.subtitles is not None and project.subtitles.offset == 0.25
    assert project.fps == 30.0
