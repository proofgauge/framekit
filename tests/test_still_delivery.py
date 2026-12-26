"""Compare a held PNG/JPEG with frame-for-frame input looping."""

import json
import subprocess

import pytest
from PIL import Image

from framekit.compose import compile_project, render_project
from framekit.ffmpeg import which_ffmpeg


def recipe(root, clips, *, track="video", rate=24):
    tracks = [{"id": "photos", "type": track, "clips": clips}]
    if track == "overlay":
        tracks.insert(
            0, {"id": "base", "type": "video", "clips": [{"type": "color", "duration": 1.5}]}
        )
    path = root / "timeline.json"
    path.write_text(
        json.dumps(
            {
                "width": 192,
                "height": 108,
                "fps": rate,
                "tracks": tracks,
                "audio": {"normalize": False},
            }
        ),
        encoding="utf-8",
    )
    return path


def decode(path):
    return subprocess.check_output(
        [
            which_ffmpeg(),
            "-nostdin",
            "-v",
            "error",
            "-i",
            str(path),
            "-an",
            "-pix_fmt",
            "rgb24",
            "-f",
            "rawvideo",
            "-",
        ],
        timeout=30,
    )


@pytest.mark.parametrize("rate", [24, 30000 / 1001])
@pytest.mark.parametrize("track", ["video", "overlay"])
def test_still_hold_matches_looped_frames_through_fade_or_overlay(tmp_path, rate, track):
    photo = Image.new("RGB", (96, 64), "red")
    photo.paste("white", (3, 27, 44, 42))
    photo.save(tmp_path / "photo.jpg")
    Image.new("RGBA", (72, 96), (0, 0, 255, 160)).save(tmp_path / "card.png")
    first = {"type": "image", "src": "photo.jpg", "duration": 0.75}
    if track == "video":
        first["transition_out"] = {"type": "xfade", "duration": 0.25}
    else:
        first["start"] = 0.125
    second = {"type": "image", "src": "card.png", "duration": 0.5, "fit": "contain"}
    path = recipe(tmp_path, [first, second], track=track, rate=rate)
    target = tmp_path / "held.mp4"
    plan = render_project(path, target, verify=True)
    assert "-loop" not in plan.inputs
    assert len(plan.frame_checks) == 2

    # Force the original demuxer loop while keeping the entire graph and encoder fixed.
    baseline = tmp_path / "looped.mp4"
    args = compile_project(path, output=baseline, work_dir=tmp_path).args
    looped = []
    for arg in args:
        if arg == "-framerate":
            looped.extend(["-loop", "1"])
        looped.append(arg)
    assert looped.count("-loop") == 2
    subprocess.run(looped, capture_output=True, timeout=30, check=True)
    actual = decode(target)
    assert len(actual) == round(rate * (1.5 if track == "overlay" else 1)) * 192 * 108 * 3
    assert actual == decode(baseline)


@pytest.mark.parametrize("kind", ["camera", "grain", "apng", "unknown", "missing", "sequence"])
def test_do_not_freeze_or_assume_unidentified_images(tmp_path, kind):
    path = tmp_path / ("still%02d.png" if kind == "sequence" else "still.png")
    clip = {"type": "image", "src": path.name, "duration": 0.5}
    first = Image.new("RGB", (64, 48), "green")
    if kind == "camera":
        clip["camera"] = {"type": "kenburns"}
    if kind == "grain":
        clip["grade"] = {"grain": 0.2}
    if kind == "apng":
        first.save(
            path, save_all=True, append_images=[Image.new("RGB", (64, 48), "blue")], duration=100
        )
    elif kind == "unknown":
        path.write_bytes(b"not a png")
    elif kind != "missing":
        first.save(path)
    plan = compile_project(recipe(tmp_path, [clip]), work_dir=tmp_path, require_assets=False)
    assert "-loop" in plan.inputs
