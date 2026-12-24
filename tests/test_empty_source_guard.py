"""Actual decoded-source guards, using visual-only color fixtures."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import numpy as np
import pytest

from framekit import compose
from framekit.cli import main
from framekit.ffmpeg import which_ffmpeg, which_ffprobe
from framekit.probe import probe_media
from helpers import write_project

WIDTH, HEIGHT, FPS = 160, 96, 20


def _run(*args: str) -> bytes:
    return subprocess.run(
        [which_ffmpeg(), "-nostdin", "-v", "error", *args],
        check=True, capture_output=True, timeout=60,
    ).stdout


def _source(path: Path, duration: float, cut: float = 0.3, *, vfr: bool = False) -> None:
    filters = f"drawbox=x=0:y=0:w=iw:h=ih:color=blue:t=fill:enable='gte(t,{cut})'"
    extra = []
    if vfr:
        filters += ",select='not(mod(n,3))+eq(mod(n,5),1)',setpts=PTS+1/TB"
        extra = ["-fps_mode", "vfr"]
    _run(
        "-y", "-f", "lavfi", "-i", f"color=c=red:s={WIDTH}x{HEIGHT}:r={FPS}:d={duration}",
        "-vf", filters, *extra, "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(path),
    )


def _recipe(root: Path, tracks: list[dict], *, duration: float = 2.0, two_pass: bool = False) -> Path:
    return write_project(root, {
        "name": "source_guard",
        "width": WIDTH,
        "height": HEIGHT,
        "fps": FPS,
        "duration": duration,
        "background": "#000000",
        "audio": {"normalize": two_pass, "two_pass": two_pass},
        "tracks": tracks,
    })


def _frames(path: Path) -> np.ndarray:
    raw = _run("-i", str(path), "-map", "0:v:0", "-an", "-pix_fmt", "rgb24", "-f", "rawvideo", "-")
    return np.frombuffer(raw, dtype=np.uint8).reshape(-1, HEIGHT, WIDTH, 3)


def _assert_color(frames: np.ndarray, frame: int, color: list[int]) -> None:
    observed = np.median(frames[frame, 16:32, 16:32], axis=(0, 1)).astype(int)
    assert np.max(np.abs(observed - np.array(color))) < 18


def _card(color: str, duration: float) -> dict:
    return {"type": "color", "color": color, "duration": duration}


@pytest.mark.parametrize("track_type", ["video", "overlay"])
@pytest.mark.parametrize("two_pass", [False, True])
def test_empty_trim_fails_without_replacing_delivery(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], track_type: str, two_pass: bool,
) -> None:
    source = tmp_path / "source.mp4"
    _source(source, 1.0)
    # The source has 20 frames at PTS 0..0.95. The trim begins inside its
    # reported duration, but after its last actual frame.
    empty = {"type": "video", "src": source.name, "in": 0.98, "start": 0.5, "duration": 0.10}
    tracks = [
        {"id": "base", "type": "video", "clips": [_card("#00FF00", 2.0)]},
        {"id": "guarded", "type": track_type, "clips": [empty]},
    ]
    recipe = _recipe(tmp_path, tracks, two_pass=two_pass)
    target = tmp_path / "out.mp4"
    target.write_bytes(b"previous delivery")
    before = {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}

    plan = compose.render_project(recipe, target, dry_run=True)
    assert plan.frame_checks and not plan.work_dir.exists()
    assert "empty_output_stream" in plan.command
    assert {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()} == before

    assert main(["render", str(recipe), "-o", str(target)]) == 1
    assert "empty output" in capsys.readouterr().err.lower()
    assert {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()} == before
    assert not any(p.name.startswith(".framekit-") for p in tmp_path.iterdir())


@pytest.mark.parametrize("two_pass", [False, True])
def test_nonempty_short_source_still_holds_its_last_frame(tmp_path: Path, two_pass: bool) -> None:
    source = tmp_path / "short.mp4"
    _source(source, 0.6)
    recipe = _recipe(tmp_path, [{
        "id": "cards", "type": "video",
        "clips": [
            {"type": "video", "src": source.name, "duration": 1.5},
            _card("#00FF00", 0.5),
        ],
    }], two_pass=two_pass)
    target = tmp_path / "out.mp4"
    graph = compose.render_project(recipe, target)
    assert len(graph.frame_checks) == 1
    assert graph.args[-1].endswith("result.mp4")
    report = probe_media(target)
    assert [s["codec_type"] for s in report["streams"]] == ["video", "audio"]
    frames = _frames(target)
    assert frames.shape[0] == 40
    _assert_color(frames, 3, [255, 0, 0])  # original first segment
    _assert_color(frames, 9, [0, 0, 255])  # original last segment
    _assert_color(frames, 22, [0, 0, 255])  # held last source frame
    _assert_color(frames, 29, [0, 0, 255])  # exact last frame of declared source
    _assert_color(frames, 30, [0, 255, 0])  # next cut retains its declared placement


def test_completely_off_program_source_does_not_get_a_guard(tmp_path: Path) -> None:
    source = tmp_path / "source.mp4"
    _source(source, 1.0)
    recipe = _recipe(tmp_path, [{
        "id": "cards", "type": "video",
        "clips": [
            _card("#00FF00", 1),
            {"type": "video", "src": source.name, "in": 0.98, "start": 3, "duration": 0.10},
        ],
    }], duration=1.0)
    target = tmp_path / "out.mp4"
    graph = compose.render_project(recipe, target)
    assert not graph.frame_checks and not graph.inputs
    _assert_color(_frames(target), 10, [0, 255, 0])


def test_frame_guard_does_not_retime_vfr_source_with_nonzero_pts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = tmp_path / "vfr.mkv"
    _source(source, 1.2, cut=0.6, vfr=True)
    report = subprocess.run(
        [
            which_ffprobe(), "-v", "error", "-select_streams", "v:0",
            "-show_entries", "frame=best_effort_timestamp_time", "-show_frames",
            "-of", "json", str(source),
        ],
        check=True, capture_output=True, timeout=60,
    )
    times = [float(frame["best_effort_timestamp_time"]) for frame in json.loads(report.stdout)["frames"]]
    assert times[0] > 0.5
    assert len(set(np.round(np.diff(times), 3))) > 1

    recipe = _recipe(tmp_path, [{
        "id": "cards", "type": "video",
        "clips": [{"type": "video", "src": source.name, "duration": 1.0}, _card("#00FF00", 1.0)],
    }])
    guarded = tmp_path / "guarded.mp4"
    graph = compose.render_project(recipe, guarded)
    assert graph.frame_checks
    before = _frames(guarded)

    # This control bypasses only the added validation split in this test.
    # The production path and all frame-fitting/PTS filters are unchanged.
    original = compose._fit_span_frames

    def without_checks(graph, label, frame_count, fps, **_kwargs):
        return original(graph, label, frame_count, fps)

    monkeypatch.setattr(compose, "_fit_span_frames", without_checks)
    control = tmp_path / "control.mp4"
    compose.render_project(recipe, control)
    after = _frames(control)
    assert before.shape == after.shape == (40, HEIGHT, WIDTH, 3)
    assert np.max(np.abs(before.astype(int) - after.astype(int))) <= 3
