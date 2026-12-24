"""Declared asset coverage and mixed-source input routing regressions."""

from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from framekit import compose
from framekit.errors import AssetError, RenderError
from framekit.ffmpeg import which_ffmpeg
from framekit.probe import probe_media
from framekit.validate import validate_project_data
from helpers import write_project

WIDTH, HEIGHT, FPS = 160, 96, 20


def _project(tracks: list[dict], *, duration: float = 1.0) -> dict:
    return {
        "name": "asset_validation",
        "width": WIDTH,
        "height": HEIGHT,
        "fps": FPS,
        "duration": duration,
        "background": "#000000",
        "audio": {"normalize": False, "two_pass": False},
        "tracks": tracks,
    }


@pytest.mark.parametrize("start", [0.0, 2.0])
def test_src_less_color_lut_checked_even_outside_hard_duration(tmp_path: Path, start: float) -> None:
    data = _project([
        {
            "id": "picture",
            "type": "video",
            "clips": [
                {"type": "color", "start": start, "duration": 1, "grade": {"lut": "missing.cube"}},
            ],
        },
    ])
    _, timeline = validate_project_data(data, tmp_path, require_assets=False)
    assert timeline.duration == 1.0
    assert timeline.all_clips()[0].start == start

    lut = tmp_path / "missing.cube"
    with pytest.raises(AssetError, match="Missing assets") as error:
        validate_project_data(data, tmp_path)
    assert str(lut.resolve()) in str(error.value)

    # This gate is a file-existence check, not a LUT syntax/decoding test.
    lut.write_text(
        "LUT_3D_SIZE 2\n0 0 0\n1 0 0\n0 1 0\n1 1 0\n"
        "0 0 1\n1 0 1\n0 1 1\n1 1 1\n",
        encoding="utf-8",
    )
    _, validated = validate_project_data(data, tmp_path)
    assert validated.duration == 1.0


def test_missing_picture_and_src_less_lut_reported_together(tmp_path: Path) -> None:
    data = _project([
        {
            "id": "picture",
            "type": "video",
            "clips": [
                {"type": "color", "duration": 1, "grade": {"lut": "not-there.cube"}},
                {"type": "image", "src": "late.png", "start": 2, "duration": 1},
            ],
        },
    ])
    with pytest.raises(AssetError, match="Missing assets") as error:
        validate_project_data(data, tmp_path)
    assert str((tmp_path / "not-there.cube").resolve()) in str(error.value)
    assert str((tmp_path / "late.png").resolve()) in str(error.value)


@pytest.mark.parametrize("filename", ["late.png", "late-image.cube", "late-color.cube"])
def test_hard_excluded_source_or_lut_cannot_be_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, filename: str
) -> None:
    data = _project([
        {
            "id": "picture",
            "type": "video",
            "clips": [
                {"type": "color", "duration": 1},
                {
                    "type": "image", "src": "late.png", "start": 2, "duration": 1,
                    "grade": {"lut": "late-image.cube"},
                },
                {
                    "type": "color", "start": 4, "duration": 1,
                    "grade": {"lut": "late-color.cube"},
                },
            ],
        },
    ])
    sources = {
        tmp_path / name: ("declared " + name).encode()
        for name in ("late.png", "late-image.cube", "late-color.cube")
    }
    for path, payload in sources.items():
        path.write_bytes(payload)
    recipe = write_project(tmp_path, data)

    def forbidden(*_args, **_kwargs):
        pytest.fail("render attempted after an output/input collision")

    monkeypatch.setattr(compose, "which_ffmpeg", forbidden)
    monkeypatch.setattr(compose, "run_command", forbidden)
    monkeypatch.setattr(compose, "_measure_loudnorm", forbidden)
    with pytest.raises(RenderError, match="overwrite an input"):
        compose.render_project(recipe, tmp_path / filename)

    assert all(path.read_bytes() == payload for path, payload in sources.items())
    assert not list(tmp_path.glob(".framekit-*"))


def test_real_mixed_inputs_keep_indices_after_exclusion(project_dir: Path) -> None:
    # Solid image fixtures for raster identity; reuse the existing suite's
    # fixed-frequency PCM fixtures as input, without creating new audio.
    for name, rgb in (
        ("red.png", (255, 0, 0)),
        ("blue.png", (0, 0, 255)),
        ("late-image.png", (255, 255, 0)),
        ("late-overlay.png", (255, 255, 255)),
    ):
        Image.new("RGB", (WIDTH, HEIGHT), rgb).save(project_dir / name)

    data = _project([
        {
            "id": "picture",
            "type": "video",
            "clips": [
                {"type": "color", "color": "#00FF00", "duration": 0.25},
                {"type": "image", "src": "red.png", "start": 0.25, "duration": 1.0},
                {"type": "image", "src": "late-image.png", "start": 2.11, "duration": 0.3},
            ],
        },
        {
            "id": "overlay",
            "type": "overlay",
            "clips": [
                {"type": "image", "src": "blue.png", "start": 0.6, "duration": 0.4},
                {"type": "image", "src": "late-overlay.png", "start": 2.11, "duration": 0.3},
            ],
        },
        {
            "id": "sound",
            "type": "audio",
            "clips": [
                {
                    "type": "audio", "src": "assets/bgm.wav", "role": "bgm",
                    "start": 0, "offset": -2, "duration": 1,
                },
                {
                    "type": "audio", "src": "assets/voice.wav", "role": "sfx",
                    "start": 0.1, "offset": -0.35, "in": 0.4, "duration": 1,
                },
                {
                    "type": "audio", "src": "assets/bgm.wav", "role": "bgm",
                    "start": 1.75, "offset": 0.36, "duration": 0.5,
                },
                {
                    "type": "audio", "src": "assets/voice.wav", "role": "sfx",
                    "start": 1.25, "offset": 0.15, "duration": 0.45,
                },
            ],
        },
    ], duration=2.13)
    recipe = write_project(project_dir, data)
    before = {
        project_dir / name: (project_dir / name).read_bytes()
        for name in (
            "red.png", "blue.png", "late-image.png", "late-overlay.png",
            "assets/voice.wav", "assets/bgm.wav",
        )
    }
    output = project_dir / "mixed.mp4"
    graph = compose.render_project(recipe, output)

    # Quantizing 2.13 seconds down to 42 frames excludes the nominally
    # in-range 2.11-second input. Colors are filter sources, not file inputs.
    input_paths = [
        graph.inputs[index + 1]
        for index, token in enumerate(graph.inputs) if token == "-i"
    ]
    assert input_paths == [
        str((project_dir / "red.png").resolve()),
        str((project_dir / "blue.png").resolve()),
        str((project_dir / "assets/voice.wav").resolve()),
        str((project_dir / "assets/voice.wav").resolve()),
    ]
    assert graph.duration == pytest.approx(2.1)
    assert graph.args[-3] == "-t"
    assert float(graph.args[-2]) == pytest.approx(2.1)
    assert "[0:v]" in graph.filter_complex and "[1:v]" in graph.filter_complex
    assert "[2:a]atrim" in graph.filter_complex and "[3:a]atrim" in graph.filter_complex
    assert "atrim=start_sample=12000" in graph.filter_complex
    assert "adelay=1400|1400" in graph.filter_complex
    assert "sidechaincompress" not in graph.filter_complex
    assert not graph.work_dir.exists()
    assert all(path.read_bytes() == payload for path, payload in before.items())

    report = probe_media(output)
    video = next(stream for stream in report["streams"] if stream["codec_type"] == "video")
    audio = next(stream for stream in report["streams"] if stream["codec_type"] == "audio")
    assert (video["width"], video["height"], video["fps"]) == (WIDTH, HEIGHT, FPS)
    assert video["duration"] == pytest.approx(2.1, abs=0.001)
    assert (audio["sample_rate"], audio["channels"]) == (48000, 2)

    raw = subprocess.run(
        [
            which_ffmpeg(), "-nostdin", "-v", "error", "-i", str(output),
            "-map", "0:v:0", "-an", "-pix_fmt", "rgb24", "-f", "rawvideo", "-",
        ],
        check=True, capture_output=True, timeout=60,
    ).stdout
    assert len(raw) == 42 * WIDTH * HEIGHT * 3
    frames = np.frombuffer(raw, dtype=np.uint8).reshape(42, HEIGHT, WIDTH, 3)
    for index, expected in (
        (1, [0, 255, 0]), (7, [255, 0, 0]), (14, [0, 0, 255]),
        (22, [255, 0, 0]), (30, [0, 0, 0]), (41, [0, 0, 0]),
    ):
        observed = np.median(frames[index, 12:32, 12:32], axis=(0, 1))
        assert np.max(np.abs(observed - expected)) < 18
