"""An audio-only first pass must not hide an empty visual source on delivery."""

from __future__ import annotations

import math
from pathlib import Path

import pytest

from framekit import compose
from framekit.audio import parse_loudnorm_stats
from framekit.errors import RenderError
from helpers import write_project


def test_audio_measurement_success_does_not_publish_an_empty_visual_trim(
    project_dir: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Existing suite fixtures: clip.mp4 is a two-second 24fps visual-only plate
    # (last frame PTS 1.9583...), bgm.wav is a fixed-frequency PCM test signal.
    # A trim beginning at 1.98 is inside the container but has no decoded frame.
    visual = (project_dir / "assets/clip.mp4").resolve()
    audio = (project_dir / "assets/bgm.wav").resolve()
    recipe = write_project(project_dir, {
        "name": "audio_measure_guard",
        "width": 160,
        "height": 96,
        "fps": 20,
        "duration": 3.4,
        "audio": {"normalize": True, "two_pass": True},
        "tracks": [
            {
                "id": "base", "type": "video",
                "clips": [{"type": "color", "color": "#00FF00", "duration": 3.4}],
            },
            {
                "id": "visual", "type": "overlay",
                "clips": [
                    {
                        "type": "video", "src": "assets/clip.mp4",
                        "in": 1.98, "start": 0.5, "duration": 0.1,
                    },
                ],
            },
            {
                "id": "measurement", "type": "audio",
                "clips": [
                    {"type": "audio", "src": "assets/bgm.wav", "role": "sfx", "duration": 3.4},
                ],
            },
        ],
    })
    output = project_dir / "guarded.mp4"
    output.write_bytes(b"previous delivery")
    before = {p: p.read_bytes() for p in project_dir.rglob("*") if p.is_file()}
    phases: list[str] = []
    original_run = compose.run_command

    def observe(args, **kwargs):
        assert output.read_bytes() == before[output]
        filter_graph = args[args.index("-filter_complex") + 1]
        paths = [args[i + 1] for i, token in enumerate(args) if token == "-i"]
        if args[-3:] == ["-f", "null", "-"]:
            phases.append("audio-measure")
            assert paths == [str(audio)]
            assert args.count("-map") == 1 and args[args.index("-map") + 1] == "[aout]"
            assert "[vout]" not in filter_graph and "[vcheck" not in filter_graph
            assert "print_format=json" in filter_graph
            assert "atrim=0:3.4000" in filter_graph
            result = original_run(args, **kwargs)
            assert result.returncode == 0, result.stderr
            stats = parse_loudnorm_stats(result.stderr)
            assert stats is not None and all(math.isfinite(float(item)) for item in stats.values())
            return result

        phases.append("final-guard")
        assert phases == ["audio-measure", "final-guard"]
        assert paths == [str(visual), str(audio)]
        assert args[args.index("-abort_on") + 1] == "empty_output_stream"
        assert "[vcheck" in filter_graph and "measured_I=" in filter_graph
        assert float(args[-2]) == pytest.approx(3.4)
        assert Path(args[-1]) != output
        result = original_run(args, **kwargs)
        assert result.returncode != 0
        return result

    monkeypatch.setattr(compose, "run_command", observe)
    plan = compose.render_project(recipe, output, dry_run=True)
    assert plan.measurement_args is not None and plan.frame_checks
    assert not phases and not plan.work_dir.exists()
    assert {p: p.read_bytes() for p in project_dir.rglob("*") if p.is_file()} == before

    with pytest.raises(RenderError, match="(?i)empty output"):
        compose.render_project(recipe, output)

    assert phases == ["audio-measure", "final-guard"]
    assert {p: p.read_bytes() for p in project_dir.rglob("*") if p.is_file()} == before
    assert not list(project_dir.glob(".framekit-*"))
