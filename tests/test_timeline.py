from __future__ import annotations

from pathlib import Path

import pytest

from framekit.models import load_project_dict
from framekit.timeline import build_timeline, sequential_xfade_plan
from helpers import slideshow_project


def test_sequential_xfade_overlap(project_dir: Path) -> None:
    project = load_project_dict(slideshow_project())
    timeline = build_timeline(project, project_dir)
    clips = timeline.tracks_of("video")[0].clips
    assert clips[0].start == 0.0
    assert clips[1].start == pytest.approx(0.9)
    assert timeline.duration == pytest.approx(2.1)
    plan = sequential_xfade_plan(clips)
    assert plan[0][1] == pytest.approx(0.3)


def test_explicit_start_is_honored(project_dir: Path) -> None:
    data = slideshow_project()
    data["tracks"][0]["clips"][1]["start"] = 2.0
    data["tracks"][0]["clips"][0]["transition_out"] = {"type": "cut", "duration": 0}
    project = load_project_dict(data)
    timeline = build_timeline(project, project_dir)
    clips = timeline.tracks_of("video")[0].clips
    assert clips[1].start == 2.0
    assert timeline.duration == pytest.approx(3.2)
