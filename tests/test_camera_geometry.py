"""Real FFmpeg pixel checks of the camera viewport and source-aspect fit."""

from __future__ import annotations

import base64
import io
import subprocess
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from framekit import compose
from framekit.ffmpeg import ffprobe_json, which_ffmpeg
from framekit.probe import probe_media
from helpers import write_project

W, H, FPS = 160, 96, 10
RED, GREEN, BLUE, YELLOW, BLACK = (
    (255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 0), (0, 0, 0)
)


def _run(*args: str) -> bytes:
    return subprocess.run(
        [which_ffmpeg(), "-nostdin", "-v", "error", *args],
        check=True, capture_output=True, timeout=60,
    ).stdout


def _render(root: Path, source: Path, *, kind: str = "image", fit: str = "cover",
            camera: dict | None = None) -> np.ndarray:
    clip = {"type": kind, "src": source.name, "duration": 1.0, "fit": fit}
    if camera is not None:
        clip["camera"] = camera
    # Exercise the actual floor-to-even raster, not just a graph string.
    recipe = write_project(root, {
        "name": "camera_geometry", "width": W + 1, "height": H + 1,
        "fps": FPS, "duration": 1.0, "background": "#000000",
        "audio": {"normalize": False, "two_pass": False},
        "tracks": [{"id": "picture", "type": "video", "clips": [clip]}],
    })
    target = root / "out.mp4"
    graph = compose.render_project(recipe, target)
    stream = probe_media(target)["streams"][0]
    assert (graph.width, graph.height) == (W, H)
    assert (stream["width"], stream["height"], stream["fps"]) == (W, H, FPS)
    raw = _run("-i", str(target), "-map", "0:v:0", "-an", "-pix_fmt", "rgb24", "-f", "rawvideo", "-")
    frames = np.frombuffer(raw, dtype=np.uint8).reshape(-1, H, W, 3)
    assert frames.shape == (FPS, H, W, 3)
    return frames


def _quadrants(path: Path) -> None:
    pixels = np.empty((H * 2, W * 2, 3), dtype=np.uint8)
    pixels[:H, :W] = RED
    pixels[:H, W:] = GREEN
    pixels[H:, :W] = BLUE
    pixels[H:, W:] = YELLOW
    Image.fromarray(pixels).save(path)


def _bands(path: Path, width: int, height: int, *, vertical: bool) -> None:
    pixels = np.empty((height, width, 3), dtype=np.uint8)
    if vertical:
        pixels[:height // 4] = RED
        pixels[height // 4:height * 3 // 4] = GREEN
        pixels[height * 3 // 4:] = BLUE
    else:
        pixels[:, :width // 4] = RED
        pixels[:, width // 4:width * 3 // 4] = GREEN
        pixels[:, width * 3 // 4:] = BLUE
    Image.fromarray(pixels).save(path)


def _patch(frame: np.ndarray, x: int, y: int, color: tuple[int, int, int]) -> None:
    value = np.median(frame[y - 3:y + 4, x - 3:x + 4], axis=(0, 1)).astype(int)
    assert np.max(np.abs(value - np.array(color))) < 24, (x, y, value, color)


def _field(frame: np.ndarray, color: tuple[int, int, int]) -> None:
    # A center-only sample is insufficient to rule out a full-frame stretch.
    for x in (W // 6, W // 2, W * 5 // 6):
        for y in (H // 6, H // 2, H * 5 // 6):
            _patch(frame, x, y, color)


def _diagnostic(capsys: pytest.CaptureFixture[str], name: str, frames: list[np.ndarray]) -> None:
    # Tiny decoded contact sheet for independent review of the CPU test result.
    sheet = Image.new("RGB", (80 * len(frames), 48))
    for index, frame in enumerate(frames):
        sheet.paste(Image.fromarray(frame).resize((80, 48), Image.Resampling.BOX), (80 * index, 0))
    buffer = io.BytesIO()
    sheet.save(buffer, format="PNG")
    with capsys.disabled():
        print("FRAMEKIT_CAMERA_GEOMETRY", name, base64.b64encode(buffer.getvalue()).decode(), flush=True)


def test_camera_keyframes_visit_four_quadrants(tmp_path: Path, capsys) -> None:
    source = tmp_path / "quadrants.png"
    _quadrants(source)
    frames = _render(tmp_path, source, camera={
        "type": "pan", "easing": "linear",
        "keyframes": [
            {"t": 0.0, "x": 0.25, "y": 0.25, "zoom": 2, "easing": "linear"},
            {"t": 1 / 3, "x": 0.75, "y": 0.25, "zoom": 2, "easing": "linear"},
            {"t": 2 / 3, "x": 0.75, "y": 0.75, "zoom": 2, "easing": "linear"},
            {"t": 1.0, "x": 0.25, "y": 0.75, "zoom": 2, "easing": "linear"},
        ],
    })
    _diagnostic(capsys, "keyframes", [frames[i] for i in (0, 3, 6, 9)])
    for index, color in zip((0, 3, 6, 9), (RED, GREEN, YELLOW, BLUE), strict=True):
        _field(frames[index], color)
    # The transition between keyframes must expose both neighboring regions.
    _patch(frames[1], 18, H // 2, RED)
    _patch(frames[1], W - 18, H // 2, GREEN)


@pytest.mark.parametrize("keyframes", [False, True])
def test_constant_nonidentity_camera_retains_its_crop(tmp_path: Path, capsys, keyframes: bool) -> None:
    source = tmp_path / "quadrants.png"
    _quadrants(source)
    pose = {"x": 0.75, "y": 0.25, "zoom": 2.0}
    camera = {"type": "kenburns", "from": pose, "to": pose}
    if keyframes:
        camera["keyframes"] = [{"t": 0.0, **pose}, {"t": 1.0, **pose}]
    frames = _render(tmp_path, source, camera=camera)
    _diagnostic(capsys, f"constant-{keyframes}", [frames[0], frames[-1]])
    _field(frames[0], GREEN)
    _field(frames[-1], GREEN)


def test_explicit_static_camera_bypasses_pose(tmp_path: Path) -> None:
    source = tmp_path / "quadrants.png"
    _quadrants(source)
    pose = {"x": 0.75, "y": 0.25, "zoom": 2.0}
    frames = _render(tmp_path, source, camera={"type": "static", "from": pose, "to": pose})
    _patch(frames[0], W // 4, H // 4, RED)
    _patch(frames[0], W * 3 // 4, H // 4, GREEN)
    _patch(frames[0], W // 4, H * 3 // 4, BLUE)
    _patch(frames[0], W * 3 // 4, H * 3 // 4, YELLOW)


@pytest.mark.parametrize("portrait", [False, True])
@pytest.mark.parametrize("fit", ["cover", "contain"])
def test_square_pixel_source_fit(tmp_path: Path, capsys, portrait: bool, fit: str) -> None:
    source = tmp_path / "bands.png"
    width, height = (120, 240) if portrait else (480, 120)
    _bands(source, width, height, vertical=portrait)
    # Contain never applies camera motion: retain the whole source and bars.
    camera = {"type": "zoom", "from": {"zoom": 1.0}, "to": {"zoom": 2.0}} if fit == "contain" else None
    image = _render(tmp_path, source, fit=fit, camera=camera)[-1]
    _diagnostic(capsys, f"square-{portrait}-{fit}", [image])
    if fit == "cover":
        _field(image, GREEN)
    elif portrait:
        _patch(image, W // 2, 8, RED)
        _patch(image, W // 2, H // 2, GREEN)
        _patch(image, W // 2, H - 8, BLUE)
        _patch(image, 16, H // 2, BLACK)
        _patch(image, W - 16, H // 2, BLACK)
    else:
        _patch(image, 8, H // 2, RED)
        _patch(image, W // 2, H // 2, GREEN)
        _patch(image, W - 8, H // 2, BLUE)
        _patch(image, W // 2, 8, BLACK)
        _patch(image, W // 2, H - 8, BLACK)


@pytest.mark.parametrize("fit,moving", [("cover", False), ("contain", False), ("cover", True)])
def test_anamorphic_source_fit_uses_display_aspect(tmp_path: Path, capsys, fit: str, moving: bool) -> None:
    source = tmp_path / "bands.png"
    _bands(source, W, H, vertical=True)
    video = tmp_path / "anamorphic.mp4"
    # 160x96 stored pixels, but SAR 1:2 makes the displayed source 80x96.
    # The synthetic test plate is visual-only; encode no audio stream.
    _run("-y", "-loop", "1", "-framerate", str(FPS), "-i", str(source), "-t", "1",
         "-vf", "setsar=1/2", "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(video))
    assert ffprobe_json(video)["streams"][0]["sample_aspect_ratio"] == "1:2"
    camera = {"type": "zoom", "from": {"zoom": 1.0}, "to": {"zoom": 1.25}} if moving else None
    frames = _render(tmp_path, video, kind="video", fit=fit, camera=camera)
    _diagnostic(capsys, f"anamorphic-{fit}-{moving}", [frames[0], frames[-1]])
    if fit == "cover":
        _field(frames[0], GREEN)
    else:
        _patch(frames[0], W // 2, 8, RED)
        _patch(frames[0], W // 2, H // 2, GREEN)
        _patch(frames[0], W // 2, H - 8, BLUE)
        _patch(frames[0], 20, H // 2, BLACK)
        _patch(frames[0], W - 20, H // 2, BLACK)
