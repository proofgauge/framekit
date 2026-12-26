"""Visual timing regressions using solid-color cards; no source media or audible test audio."""

from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np
import pytest

from framekit.compose import compile_timeline
from framekit.errors import CompileError
from framekit.ffmpeg import which_ffmpeg
from framekit.models import load_project_dict
from framekit.probe import probe_media
from framekit.timeline import build_timeline, sequential_xfade_plan
from framekit.validate import validate_project_data
from helpers import write_project

WIDTH, HEIGHT, FPS = 160, 96, 20


def _card(color: str, duration: float, **kwargs) -> dict:
    return {"type": "color", "color": color, "duration": duration, **kwargs}


def _track(clips: list[dict], name: str = "cards") -> dict:
    return {"id": name, "type": "video", "clips": clips}


def _project(tracks: list[dict], duration: float | None = None) -> dict:
    data = {
        "name": "timing_cards",
        "width": WIDTH,
        "height": HEIGHT,
        "fps": FPS,
        "background": "#000000",
        "audio": {"normalize": False, "two_pass": False},
        "tracks": tracks,
    }
    if duration is not None:
        data["duration"] = duration
    return data


def _compile(data: dict, root: Path):
    timeline = build_timeline(load_project_dict(data), root, probe_media=False)
    return timeline, compile_timeline(timeline, output=root / "out.mp4", work_dir=root)


def _fade(seconds: float) -> dict:
    return {"type": "xfade", "name": "fade", "duration": seconds}


def test_initial_middle_and_trailing_gaps_use_the_project_clock(tmp_path: Path) -> None:
    data = _project([_track([
        _card("#FF0000", 1, start=1),
        _card("#0000FF", 1, start=3),
    ])], duration=5)
    timeline, compiled = _compile(data, tmp_path)
    assert timeline.duration == compiled.duration == 5
    assert "color=c=0x000000:s=160x96:d=5.000000" in compiled.filter_complex
    assert "gte(n,20)*lt(n,40)" in compiled.filter_complex
    assert "gte(n,60)*lt(n,80)" in compiled.filter_complex
    assert "settb=1/20.0000,setpts=N+20[" in compiled.filter_complex
    assert "settb=1/20.0000,setpts=N+60[" in compiled.filter_complex
    assert "repeatlast=0" in compiled.filter_complex


def test_explicit_contact_does_not_shorten_a_cut(tmp_path: Path) -> None:
    data = _project([_track([
        _card("#FF0000", 1, start=0, transition_out=_fade(0.4)),
        _card("#0000FF", 1, start=1),
    ])])
    timeline, compiled = _compile(data, tmp_path)
    assert timeline.duration == 2
    assert sequential_xfade_plan(timeline.tracks[0].clips)[0][1] == 0
    assert "xfade=transition=" not in compiled.filter_complex
    assert "concat=n=2:v=1:a=0" in compiled.filter_complex
    assert "gte(n,0)*lt(n,40)" in compiled.filter_complex


def test_implicit_xfade_keeps_the_resolved_overlap(tmp_path: Path) -> None:
    data = _project([_track([
        _card("#FF0000", 1, transition_out=_fade(0.4)),
        _card("#0000FF", 1),
    ])])
    timeline, compiled = _compile(data, tmp_path)
    assert timeline.tracks[0].clips[1].start == pytest.approx(0.6)
    assert timeline.duration == pytest.approx(1.6)
    assert "xfade=transition=fade:duration=0.400000:offset=0.600000" in compiled.filter_complex
    assert "gte(n,0)*lt(n,32)" in compiled.filter_complex


def test_short_incoming_implicit_clip_is_placed_after_clamped_fade(tmp_path: Path) -> None:
    data = _project([_track([
        _card("#FF0000", 3, transition_out=_fade(1)),
        _card("#0000FF", 0.3),
    ])])
    timeline, compiled = _compile(data, tmp_path)
    assert timeline.tracks[0].clips[1].start == pytest.approx(2.74)
    assert timeline.duration == pytest.approx(3.04)
    assert sequential_xfade_plan(timeline.tracks[0].clips)[0][1] == pytest.approx(0.26)
    assert "xfade=transition=fade:duration=0.250000:offset=2.750000" in compiled.filter_complex


@pytest.mark.parametrize("clips", [
    [_card("#FF0000", 2), _card("#0000FF", 2, start=1)],
    [_card("#FF0000", 2, transition_out=_fade(0.4)), _card("#0000FF", 2, start=1)],
    [_card("#FF0000", 1, start=2), _card("#0000FF", 1, start=1)],
    [
        _card("#FF0000", 3, transition_out=_fade(1)),
        _card("#0000FF", 2, start=2, transition_out=_fade(1.5)),
        _card("#00FF00", 2, start=2.5),
    ],
])
def test_inconsistent_visual_placement_fails_validation(tmp_path: Path, clips: list[dict]) -> None:
    with pytest.raises(CompileError):
        validate_project_data(_project([_track(clips)]), tmp_path, require_assets=False)


def test_subframe_card_that_occupies_no_frame_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(CompileError, match="no output frames"):
        _compile(_project([_track([_card("#FF0000", 0.01)])]), tmp_path)


def _pixel(path: Path, time: float) -> np.ndarray:
    # Decode only one video frame; audio is not generated or played by this test.
    result = subprocess.run(
        [
            which_ffmpeg(), "-v", "error", "-ss", str(time), "-i", str(path),
            "-an", "-frames:v", "1", "-pix_fmt", "rgb24", "-f", "rawvideo", "-",
        ],
        check=True,
        capture_output=True,
    )
    frame = np.frombuffer(result.stdout, dtype=np.uint8).reshape(HEIGHT, WIDTH, 3)
    return frame[HEIGHT // 2, WIDTH // 2].astype(int)


@pytest.mark.parametrize("layered", [False, True])
def test_rendered_card_intervals_and_lower_track_visibility(tmp_path: Path, layered: bool) -> None:
    from framekit.cli import main

    upper = _track([
        _card("#0000FF", 1, start=1),
        _card("#00FF00", 1, start=3),
    ], name="upper")
    tracks = [_track([_card("#FF0000", 5)], name="lower"), upper] if layered else [upper]
    recipe = write_project(tmp_path, _project(tracks, duration=5))
    out = tmp_path / "cards.mp4"
    assert main(["render", str(recipe), "-o", str(out)]) == 0
    gap = np.array([255, 0, 0] if layered else [0, 0, 0])
    expected = [
        (0.5, gap), (1.5, np.array([0, 0, 255])), (2.5, gap),
        (3.5, np.array([0, 255, 0])), (4.5, gap),
    ]
    for time, color in expected:
        assert np.max(np.abs(_pixel(out, time) - color)) < 18
    report = probe_media(out)
    assert report["duration"] == pytest.approx(5, abs=1 / FPS + 0.03)


def test_rendered_implicit_fade_still_transitions(tmp_path: Path) -> None:
    from framekit.cli import main

    recipe = write_project(tmp_path, _project([_track([
        _card("#FF0000", 1, transition_out=_fade(0.4)),
        _card("#0000FF", 1),
    ])]))
    out = tmp_path / "fade.mp4"
    assert main(["render", str(recipe), "-o", str(out)]) == 0
    assert np.max(np.abs(_pixel(out, 0.3) - np.array([255, 0, 0]))) < 18
    blended = _pixel(out, 0.8)
    assert blended[0] > 30 and blended[2] > 30
    assert np.max(np.abs(_pixel(out, 1.3) - np.array([0, 0, 255]))) < 18
    assert probe_media(out)["duration"] == pytest.approx(1.6, abs=1 / FPS + 0.03)


def test_computed_end_rounded_but_explicit_end_is_hard_limit(tmp_path: Path) -> None:
    tracks = [_track([_card("#FF0000", 2.13)])]
    planned, computed = _compile(_project(tracks), tmp_path)
    assert planned.duration == pytest.approx(2.13)
    assert computed.duration == pytest.approx(2.15)
    assert "trim=end_frame=43" in computed.filter_complex
    _, hard = _compile(_project(tracks, duration=2.13), tmp_path)
    assert hard.duration == pytest.approx(2.1)
    assert hard.duration <= 2.13
    assert "trim=end_frame=42" in hard.filter_complex
    assert hard.args[hard.args.index("-t") + 1] == "2.100000"
    with pytest.raises(CompileError, match="no output frames"):
        _compile(_project(tracks, duration=0.01), tmp_path)


def test_continuous_cuts_use_one_composite_run(tmp_path: Path) -> None:
    tracks = [_track([
        _card("#FF0000", 0.5), _card("#0000FF", 0.5), _card("#00FF00", 0.5),
    ])]
    timeline, compiled = _compile(_project(tracks), tmp_path)
    assert timeline.duration == 1.5
    graph = compiled.filter_complex
    assert graph.count("concat=n=3:v=1:a=0") == 1
    assert graph.count("overlay=x=0:y=0:enable=") == 1
    assert "gte(n,0)*lt(n,30)" in graph
    assert graph.count("trim=end_frame=10") == 3

    from framekit.cli import main

    recipe = write_project(tmp_path, _project(tracks))
    out = tmp_path / "cuts.mp4"
    assert main(["render", str(recipe), "-o", str(out)]) == 0
    for time, color in (
        (0.25, [255, 0, 0]), (0.75, [0, 0, 255]), (1.25, [0, 255, 0]),
    ):
        assert np.max(np.abs(_pixel(out, time) - np.array(color))) < 18
    assert probe_media(out)["duration"] == pytest.approx(1.5, abs=1 / FPS + 0.03)


def test_hard_frame_grid_is_shared_by_audio_and_video(tmp_path: Path) -> None:
    tracks = [
        _track([_card("#FF0000", 1)]),
        {
            "id": "reference_audio", "type": "audio",
            "clips": [{"type": "audio", "src": "existing.wav", "duration": 2.13}],
        },
    ]
    timeline = build_timeline(
        load_project_dict(_project(tracks, duration=2.13)),
        tmp_path, probe_media=False, require_assets=False,
    )
    compiled = compile_timeline(timeline, output=tmp_path / "out.mp4", work_dir=tmp_path)
    assert timeline.duration == pytest.approx(2.13)
    assert compiled.duration == pytest.approx(2.1)
    assert "atrim=0:2.1000" in compiled.filter_complex
    assert "atrim=0:2.1300" not in compiled.filter_complex


def test_outside_hard_limit_visual_input_is_not_added(tmp_path: Path) -> None:
    data = _project([_track([
        _card("#FF0000", 1),
        {"type": "image", "src": "not-rendered.png", "start": 3, "duration": 1},
    ])], duration=2)
    timeline = build_timeline(
        load_project_dict(data), tmp_path, probe_media=False, require_assets=False,
    )
    compiled = compile_timeline(timeline, output=tmp_path / "out.mp4", work_dir=tmp_path)
    assert len(timeline.all_clips()) == 2
    assert not compiled.inputs
    assert compiled.filter_complex.count("overlay=x=0:y=0:enable=") == 1


def test_overlay_uses_same_half_open_frame_interval(tmp_path: Path) -> None:
    from PIL import Image

    from framekit.cli import main

    Image.new("RGB", (WIDTH, HEIGHT), (0, 0, 255)).save(tmp_path / "blue.png")
    tracks = [
        _track([_card("#FF0000", 3)]),
        {
            "id": "overlay", "type": "overlay",
            "clips": [{"type": "image", "src": "blue.png", "start": 1, "duration": 1}],
        },
    ]
    data = _project(tracks)
    _, compiled = _compile(data, tmp_path)
    graph = compiled.filter_complex
    assert "gte(n,20)*lt(n,40)" in graph
    assert "settb=1/20.0000,setpts=N+20[" in graph
    assert "between(t," not in graph
    recipe = write_project(tmp_path, data)
    out = tmp_path / "overlay.mp4"
    assert main(["render", str(recipe), "-o", str(out)]) == 0
    for time, color in ((0.95, [255, 0, 0]), (1.95, [0, 0, 255]), (2.05, [255, 0, 0])):
        assert np.max(np.abs(_pixel(out, time) - np.array(color))) < 18


def test_mixed_cut_then_fade_uses_absolute_offset_in_the_run(tmp_path: Path) -> None:
    data = _project([_track([
        _card("#FF0000", 1),
        _card("#00FF00", 1, transition_out=_fade(0.4)),
        _card("#0000FF", 1),
    ])])
    timeline, compiled = _compile(data, tmp_path)
    assert timeline.duration == pytest.approx(2.6)
    graph = compiled.filter_complex
    assert graph.count("concat=n=2:v=1:a=0") == 1
    assert "xfade=transition=fade:duration=0.400000:offset=1.600000" in graph
    assert graph.count("overlay=x=0:y=0:enable=") == 1


def _moving_camera() -> dict:
    return {
        "type": "kenburns",
        "from": {"x": 0.5, "y": 0.5, "zoom": 1.0},
        "to": {"x": 0.5, "y": 0.5, "zoom": 1.15},
        "easing": "linear",
    }


def test_only_moving_video_resamples_before_zoompan(tmp_path: Path) -> None:
    moving = _moving_camera()
    for kind, filename in (("video", "existing.mp4"), ("image", "existing.png")):
        data = _project([_track([
            {"type": kind, "src": filename, "duration": 2, "camera": moving},
        ])])
        timeline = build_timeline(
            load_project_dict(data), tmp_path, probe_media=False, require_assets=False,
        )
        compiled = compile_timeline(timeline, output=tmp_path / "out.mp4", work_dir=tmp_path)
        chain = next(part for part in compiled.filter_complex.split(";") if "zoompan=" in part)
        before, _after = chain.split("zoompan=", 1)
        if kind == "video":
            assert "trim=start=0.0000:duration=2.0000,setpts=PTS-STARTPTS,fps=20.0000," in before
        else:
            assert ",fps=20.0000," not in before

    data = _project([_track([
        {"type": "video", "src": "existing.mp4", "duration": 2, "camera": {"type": "static"}},
    ])])
    timeline = build_timeline(
        load_project_dict(data), tmp_path, probe_media=False, require_assets=False,
    )
    compiled = compile_timeline(timeline, output=tmp_path / "out.mp4", work_dir=tmp_path)
    assert "zoompan=" not in compiled.filter_complex


@pytest.mark.parametrize(("source_fps", "output_fps"), [(15, 30), (60, 20)])
def test_moving_camera_preserves_source_time_at_different_frame_rates(
    tmp_path: Path, source_fps: int, output_fps: int,
) -> None:
    from framekit.cli import main

    # Pure visual test source: a two-second red/blue card, no audio.
    source = tmp_path / "source.mp4"
    subprocess.run(
        [
            which_ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i",
            f"color=c=red:s={WIDTH}x{HEIGHT}:r={source_fps}:d=2",
            "-vf", "drawbox=x=0:y=0:w=iw:h=ih:color=blue:t=fill:enable='gte(t,1)'",
            "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(source),
        ],
        check=True, capture_output=True,
    )
    data = _project([_track([
        {"type": "video", "src": source.name, "duration": 2, "camera": _moving_camera()},
    ])])
    data["fps"] = output_fps
    recipe = write_project(tmp_path, data)
    out = tmp_path / "moving.mp4"
    assert main(["render", str(recipe), "-o", str(out)]) == 0
    # The source cut at one second must not move with the camera's frame rate.
    assert np.max(np.abs(_pixel(out, 0.75) - np.array([255, 0, 0]))) < 18
    assert np.max(np.abs(_pixel(out, 1.25) - np.array([0, 0, 255]))) < 18
    assert probe_media(out)["duration"] == pytest.approx(2, abs=1 / output_fps + 0.03)


def test_fractional_fps_mixed_cut_fade_run(tmp_path: Path) -> None:
    """Four no-audio cards exercise cut/xfade/cut on one noninteger-rate frame clock."""
    from framekit.cli import main

    data = _project([_track([
        _card("#FF0000", 1),
        _card("#0000FF", 1, transition_out=_fade(0.3)),
        _card("#00FF00", 1),
        _card("#FFFF00", 0.7),
    ])])
    data["fps"] = 29.97
    timeline, compiled = _compile(data, tmp_path)
    assert timeline.duration == pytest.approx(3.4)
    assert compiled.duration == pytest.approx(102 / 29.97)
    graph = compiled.filter_complex
    assert graph.count("overlay=x=0:y=0:enable=") == 1
    assert graph.count("concat=n=2:v=1:a=0") == 2
    assert "xfade=transition=fade:duration=0.300300:offset=1.701702" in graph
    recipe = write_project(tmp_path, data)
    out = tmp_path / "fractional.mp4"
    assert main(["render", str(recipe), "-o", str(out)]) == 0
    for time, color in (
        (0.4, [255, 0, 0]), (1.4, [0, 0, 255]),
        (2.3, [0, 255, 0]), (3.1, [255, 255, 0]),
    ):
        assert np.max(np.abs(_pixel(out, time) - np.array(color))) < 18
    blended = _pixel(out, 1.85)
    assert blended[1] > 30 and blended[2] > 30
    assert probe_media(out)["duration"] == pytest.approx(102 / 29.97, abs=1 / 29.97 + 0.03)
