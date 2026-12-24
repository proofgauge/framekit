"""Real FFmpeg comparison of audio-only measurement against the former full graph."""

from __future__ import annotations

import math
from pathlib import Path

import pytest

from framekit import compose
from framekit.audio import loudnorm_measure_suffix, parse_loudnorm_stats
from framekit.validate import validate_project_file
from helpers import write_project


def _filter(args: list[str]) -> str:
    return args[args.index("-filter_complex") + 1]


def test_audio_only_measurement_matches_legacy_full_graph(project_dir: Path) -> None:
    # Existing fixed-frequency PCM fixtures only; no additional media sources.
    recipe = write_project(project_dir, {
        "name": "measurement_equivalence",
        "width": 320,
        "height": 180,
        "fps": 20,
        "duration": 3.43,
        "subtitles": {"src": "assets/captions.srt"},
        "tracks": [
            {"id": "picture", "type": "video", "clips": [
                {"type": "image", "src": "assets/photo_a.png", "duration": 1.7},
                {"type": "image", "src": "assets/photo_b.png", "duration": 1.7},
            ]},
            {"id": "bed", "type": "audio", "clips": [
                {"type": "audio", "src": "assets/bgm.wav", "role": "bgm",
                 "start": 0, "duration": 3.4},
                # Within the requested duration but outside the encoded clock.
                {"type": "audio", "src": "assets/bgm.wav", "role": "bgm",
                 "start": 3.41, "duration": 0.5},
            ]},
            {"id": "voice", "type": "audio", "clips": [
                {"type": "audio", "src": "assets/voice.wav", "role": "voice",
                 "start": 0.1, "offset": -0.35, "in": 0.4, "duration": 2.0,
                 "fade_in": 0.5, "fade_out": 0.2},
                {"type": "audio", "src": "assets/voice.wav", "role": "sfx",
                 "start": 2.0, "duration": 0.6, "fade_out": 0.1},
            ]},
        ],
    })
    _, timeline = validate_project_file(recipe, require_assets=True)
    work = project_dir / "compiled"
    work.mkdir()
    output = work / "unused.mp4"
    proposed = compose.compile_timeline(
        timeline, output=output, work_dir=work, prepare_loudnorm=True,
    )
    # The reference is the previous measurement algorithm, using the same
    # final composition clock, audio mix, video graph and already-made ASS.
    # Map the validation-only visual outputs too, so the full graph is linked.
    legacy = compose.compile_timeline(
        timeline, output=output, work_dir=work,
        loudnorm_suffix=loudnorm_measure_suffix(), materialize_sidecars=False,
    )
    legacy_args = [
        legacy.args[0], "-y", "-hide_banner", *compose._frame_check_flags(legacy.frame_checks),
        *legacy.inputs, "-filter_complex", legacy.filter_complex,
        "-map", f"[{legacy.video_label}]", "-map", f"[{legacy.audio_label}]",
        *compose._frame_check_maps(legacy.frame_checks), "-f", "null", "-",
    ]
    assert len(proposed.frame_checks) == len(legacy.frame_checks) == 2
    assert proposed.duration == legacy.duration == pytest.approx(3.4)
    args = proposed.measurement_args
    assert args is not None
    paths = [args[index + 1] for index, arg in enumerate(args) if arg == "-i"]
    assets = project_dir / "assets"
    assert paths == [
        str((assets / "bgm.wav").resolve()),
        str((assets / "voice.wav").resolve()),
        str((assets / "voice.wav").resolve()),
    ]
    assert args.count("-map") == 1
    assert "-abort_on" not in args
    assert all(f"[{label}]" not in args for label in proposed.frame_checks)
    assert args[args.index("-map") + 1] == "[aout]"
    assert args[-3:] == ["-f", "null", "-"]
    filters = _filter(args)
    assert all(f"[{index}:a]" in filters for index in range(3))
    assert "[3:a]" not in filters and "[vout]" not in filters
    assert "[vcheck" not in filters
    assert "ass=filename=" not in filters and "ass=filename=" in legacy.filter_complex
    assert "sidechaincompress=" in filters
    assert "atrim=start_sample=12000" in filters and "adelay=2000|2000" in filters
    assert "afade=t=in:" in filters and "afade=t=out:" in filters
    assert "atrim=0:3.4000" in filters and "aresample=48000" in filters
    assert proposed.args[proposed.args.index("-ar") + 1] == "48000"
    assert proposed.args[proposed.args.index("-ac") + 1] == "2"

    old_result = compose.run_command(legacy_args, check=False)
    assert old_result.returncode == 0, old_result.stderr
    old_stats = parse_loudnorm_stats(old_result.stderr)
    new_stats = compose._measure_loudnorm(proposed)
    assert old_stats and new_stats and old_stats.keys() == new_stats.keys()
    for key in old_stats:
        before, after = float(old_stats[key]), float(new_stats[key])
        assert math.isfinite(before) and math.isfinite(after), key
        assert after == pytest.approx(before, abs=0.01), key
    assert not output.exists()
