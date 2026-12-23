from pathlib import Path

from framekit.audio import AudioInput, build_audio_graph, parse_loudnorm_stats
from framekit.models import load_project_dict
from framekit.timeline import build_timeline
from helpers import slideshow_project


def test_audio_graph_includes_duck_and_loudnorm(project_dir: Path) -> None:
    project = load_project_dict(slideshow_project())
    timeline = build_timeline(project, project_dir)
    audio_clips = timeline.tracks_of("audio")[0].clips
    inputs = [AudioInput(index=i + 2, clip=clip) for i, clip in enumerate(audio_clips)]
    filters, label = build_audio_graph(timeline, inputs, mix=project.audio)
    joined = ";".join(filters)
    assert label == "aout"
    assert "sidechaincompress" in joined
    assert "loudnorm=I=-14.00" in joined
    assert "afade=" in joined


def test_silent_graph_when_no_audio(project_dir: Path) -> None:
    data = slideshow_project()
    data["tracks"] = [track for track in data["tracks"] if track["type"] != "audio"]
    project = load_project_dict(data)
    timeline = build_timeline(project, project_dir)
    filters, label = build_audio_graph(timeline, [], mix=project.audio)
    assert label == "aout"
    assert "anullsrc" in filters[0]


def test_parse_loudnorm_stats() -> None:
    stderr = """
[Parsed_loudnorm_0]
{
  "input_i" : "-18.20",
  "input_tp" : "-2.10",
  "input_lra" : "4.00",
  "input_thresh" : "-28.40",
  "output_i" : "-14.00",
  "target_offset" : "0.30"
}
"""
    stats = parse_loudnorm_stats(stderr)
    assert stats is not None
    assert stats["input_i"] == "-18.20"
