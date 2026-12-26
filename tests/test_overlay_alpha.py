"""Decode real composites and inspect the lower track, mask and timing."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from framekit.compose import compile_project, render_project
from framekit.ffmpeg import which_ffmpeg

W, H = 192, 108
BLUE = [0, 0, 255]


def bars(root: Path) -> Path:
    pixels = np.empty((H, W, 4), dtype=np.uint8)
    pixels[:, :, :3] = [255, 0, 0]
    pixels[:, :, 3] = np.repeat([0, 128, 255], W // 3)
    out = root / "red bars.png"
    Image.fromarray(pixels).save(out)
    return out


def project(src: Path, **changes: object) -> Path:
    overlay = {
        "type": "image" if src.suffix == ".png" else "video",
        "src": src.name,
        "start": 0.25,
        "duration": 1.0,
        **{key: value for key, value in changes.items() if value is not None},
    }
    data = {
        "name": "alpha",
        "width": W,
        "height": H,
        "fps": 12,
        "background": "#00ff00",
        "duration": 1.5,
        "audio": {"normalize": False},
        "tracks": [
            {
                "id": "base",
                "type": "video",
                "clips": [{"type": "color", "duration": 1.5, "color": "#0000ff"}],
            },
            {"id": "layer", "type": "overlay", "clips": [overlay]},
        ],
    }
    recipe = src.parent / "overlay.json"
    recipe.write_text(json.dumps(data), encoding="utf-8")
    return recipe


def decode(recipe: Path, *, preview: bool = False) -> np.ndarray:
    output = recipe.with_suffix(".mp4")
    render_project(recipe, output, preview=preview, verify=True)
    raw = subprocess.check_output(
        [
            which_ffmpeg(),
            "-nostdin",
            "-v",
            "error",
            "-i",
            str(output),
            "-an",
            "-pix_fmt",
            "rgb24",
            "-f",
            "rawvideo",
            "-",
        ],
        timeout=30,
    )
    frames = np.frombuffer(raw, np.uint8).reshape(-1, H, W, 3)
    assert len(frames) == 18
    # The overlay owns exactly frames 3..14, including any final held frames.
    assert_blue(frames[[0, 1, 2, 15, 16, 17], H // 2, W // 2])
    return frames[3:15]


def assert_blue(values):
    np.testing.assert_allclose(values, np.broadcast_to(BLUE, values.shape), atol=14)


def check_bars(frames, opacity):
    alpha = opacity * np.array([0, 128, 255])
    colors = np.column_stack([alpha, np.zeros(3), 255 - alpha])
    actual = frames[:, H // 2, [W // 6, W // 2, W * 5 // 6]]
    np.testing.assert_allclose(actual, np.broadcast_to(colors, actual.shape), atol=15)


@pytest.mark.parametrize("opacity", [0.0, 0.5, 1.0])
@pytest.mark.parametrize("preview", [False, True])
def test_overlay_opacity_multiplies_the_source_mask(tmp_path, preview, opacity):
    frames = decode(project(bars(tmp_path), opacity=opacity), preview=preview)
    check_bars(frames, opacity)


@pytest.mark.parametrize("grade", [None, {"brightness": 0.15, "sharpen": 0.1, "vignette": 0.25}])
def test_contain_has_clear_margins_even_for_opaque_images(tmp_path, grade):
    src = tmp_path / "square.png"
    Image.new("RGB", (64, 64), "red").save(src)
    frames = decode(project(src, fit="contain", grade=grade))
    assert_blue(frames[:, H // 2, [12, W - 12]])
    assert frames[:, H // 2, W // 2, 0].min() > 230


@pytest.mark.parametrize("grade", [None, {"exposure": -0.25, "saturation": 0.9}])
def test_animated_camera_and_color_filters_keep_mask_aligned(tmp_path, grade):
    camera = {"type": "pan", "from": {"zoom": 2, "x": 0.25}, "to": {"zoom": 2, "x": 0.75}}
    frames = decode(project(bars(tmp_path), camera=camera, grade=grade))
    center = frames[:, H // 2, W // 2].astype(int)
    assert_blue(center[0])
    assert center[-1, 0] > 180 and center[-1, 2] < 30
    assert np.all(np.diff(center[:, 0]) >= -12)
    assert 90 <= center[6, 2] <= 155


@pytest.mark.parametrize(
    ("ext", "encoder", "fmt"),
    [
        ("webm", "libvpx-vp9", "yuva420p"),
        ("mov", "prores_ks", "yuva444p10le"),
    ],
)
def test_short_alpha_video_holds_both_pixels_and_transparency(tmp_path, ext, encoder, fmt):
    ffmpeg = which_ffmpeg()
    encoders = subprocess.check_output([ffmpeg, "-hide_banner", "-encoders"], text=True)
    if encoder not in encoders:
        pytest.skip(f"FFmpeg does not provide {encoder}")
    src = tmp_path / f"transition.{ext}"
    options = ["-auto-alt-ref", "0", "-lossless", "1"] if ext == "webm" else ["-profile:v", "4444"]
    subprocess.run(
        [
            ffmpeg,
            "-nostdin",
            "-v",
            "error",
            "-loop",
            "1",
            "-framerate",
            "12",
            "-i",
            str(bars(tmp_path)),
            "-frames:v",
            "6",
            "-c:v",
            encoder,
            "-pix_fmt",
            fmt,
            *options,
            str(src),
        ],
        check=True,
        timeout=30,
    )
    recipe = project(src)
    plan = compile_project(recipe, work_dir=tmp_path)
    assert ("libvpx-vp9" in plan.inputs) == (ext == "webm")
    check_bars(decode(recipe), 1)


def test_asset_free_plan_does_not_probe_a_video(tmp_path):
    path = tmp_path / "not ready.webm"
    path.write_bytes(b"pending")
    plan = compile_project(project(path), work_dir=tmp_path, require_assets=False)
    assert "libvpx-vp9" not in plan.inputs


def test_opaque_vp9_keeps_default_decoder(tmp_path):
    ffmpeg = which_ffmpeg()
    encoders = subprocess.check_output([ffmpeg, "-hide_banner", "-encoders"], text=True)
    if "libvpx-vp9" not in encoders:
        pytest.skip("FFmpeg does not provide libvpx-vp9")
    src = tmp_path / "opaque.webm"
    subprocess.run(
        [
            ffmpeg,
            "-nostdin",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=red:s=192x108:r=12",
            "-frames:v",
            "12",
            "-c:v",
            "libvpx-vp9",
            "-pix_fmt",
            "yuv420p",
            str(src),
        ],
        check=True,
        timeout=30,
    )
    recipe = project(src, opacity=0.5)
    plan = compile_project(recipe, work_dir=tmp_path)
    assert "libvpx-vp9" not in plan.inputs
    center = decode(recipe)[:, H // 2, W // 2]
    np.testing.assert_allclose(center, np.broadcast_to([128, 0, 127], center.shape), atol=15)
