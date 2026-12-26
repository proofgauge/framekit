"""Check every decoded frame where a track starts after the first output tick."""

import json
import subprocess
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from framekit.compose import render_project
from framekit.ffmpeg import which_ffmpeg

WIDTH, HEIGHT = 96, 64
BLUE, RED, GREEN = (0, 0, 255), (255, 0, 0), (0, 255, 0)


def _check(root: Path, fps: float, track: str, clips: list[dict], expected: list[tuple]) -> None:
    data = {
        "name": "frame_intervals",
        "width": WIDTH,
        "height": HEIGHT,
        "background": "#0000ff",
        "fps": fps,
        "audio": {"normalize": False, "two_pass": False},
        "tracks": [
            {
                "type": "video",
                "id": "base",
                "clips": [{"type": "color", "color": "#0000ff", "duration": len(expected) / fps}],
            },
            {"id": "insets", "type": track, "clips": clips},
        ],
    }
    recipe = root / "project.json"
    recipe.write_text(json.dumps(data), encoding="utf-8")
    video = root / "out.mp4"
    render_project(recipe, video, verify=True)
    raw = subprocess.check_output(
        [
            which_ffmpeg(),
            "-nostdin",
            "-v",
            "error",
            "-i",
            str(video),
            "-an",
            "-pix_fmt",
            "rgb24",
            "-f",
            "rawvideo",
            "-",
        ],
        timeout=30,
    )
    frames = np.frombuffer(raw, np.uint8).reshape(-1, HEIGHT, WIDTH, 3)
    actual = frames[:, HEIGHT // 2, WIDTH // 2].astype(int)
    np.testing.assert_allclose(actual, expected, rtol=0, atol=16)


@pytest.mark.parametrize("fps", [24, 30, 60, 24000 / 1001, 30000 / 1001])
@pytest.mark.parametrize("track", ["video", "overlay"])
def test_gaps_leave_only_the_requested_background_frames(tmp_path, fps, track):
    # The red and green intervals end at different fractional microseconds.
    # Frame 7 and frame 29 must still show the last frame of their respective clips.
    clips = []
    for color, start, count in [("#ff0000", 2, 6), ("#00ff00", 10, 20)]:
        clip = {"type": "color", "color": color}
        if track == "overlay":
            image = tmp_path / f"card{start}.png"
            Image.new("RGB", (WIDTH, HEIGHT), color).save(image)
            clip = {"type": "image", "src": image.name}
        clips.append({**clip, "start": start / fps, "duration": count / fps})
    _check(tmp_path, fps, track, clips, [BLUE] * 2 + [RED] * 6 + [BLUE] * 2 + [GREEN] * 20 + [BLUE])


@pytest.mark.parametrize("track", ["video", "overlay"])
def test_offset_motion_neither_skips_nor_duplicates_source_frames(tmp_path, track):
    # A last-frame hold could hide an earlier slip on a static picture.
    source = tmp_path / "moving.nut"
    colors = [RED, GREEN, RED, GREEN, RED, GREEN]
    frames = np.broadcast_to(
        np.array(colors, np.uint8)[:, None, None, :], (len(colors), HEIGHT, WIDTH, 3)
    )
    subprocess.run(
        [
            which_ffmpeg(),
            "-nostdin",
            "-v",
            "error",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-s",
            f"{WIDTH}x{HEIGHT}",
            "-framerate",
            "24",
            "-i",
            "-",
            "-c:v",
            "ffv1",
            str(source),
        ],
        input=frames.tobytes(),
        timeout=30,
        check=True,
    )
    clips = [{"type": "video", "src": source.name, "start": 2 / 24, "duration": 6 / 24}]
    _check(tmp_path, 24, track, clips, [BLUE, BLUE, *colors, BLUE])
