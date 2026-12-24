"""End-to-end video, audio shift, WebVTT, and staged post-render clock checks."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from framekit import compose
from framekit.ffmpeg import which_ffmpeg
from framekit.probe import probe_media
from helpers import write_project

WIDTH, HEIGHT, FPS, RATE = 320, 180, 20, 48000
END = 2.1
FRAMES = 42


def _recipe(root: Path, *, post: bool, two_pass: bool) -> Path:
    # Reuse the suite's existing, fixed-frequency PCM test fixtures; no new audio.
    captions = root / "current.vtt"
    captions.write_text(
        "WEBVTT\n\nNOTE\n00:00.550 --> 00:00.800\n<b>A &amp; B</b>\n",
        encoding="utf-8",
    )
    data = {
        "name": "combined_clock",
        "width": WIDTH,
        "height": HEIGHT,
        "fps": FPS,
        "duration": 2.13,  # hard bound: floor to 42 frames at 20 fps
        "background": "#000000",
        "audio": {"normalize": two_pass, "two_pass": two_pass, "sample_rate": RATE},
        "subtitles": {
            "src": captions.name,
            "offset": -0.2,
            "style": {"font_size": 24, "margin_v": 8},
        },
        "tracks": [
            {
                "id": "cards", "type": "video",
                "clips": [
                    {"type": "color", "color": "#FF0000", "start": 0.20, "duration": 0.55},
                    {"type": "color", "color": "#0000FF", "start": 1.40, "duration": 0.45},
                ],
            },
            {
                "id": "reference_audio", "type": "audio",
                "clips": [
                    {
                        "type": "audio", "src": "assets/voice.wav", "role": "sfx",
                        "start": 0.10, "offset": -0.35, "in": 0.40,
                        "duration": 1.0, "fade_in": 0.50,
                    },
                    {
                        "type": "audio", "src": "assets/voice.wav", "role": "sfx",
                        "start": 1.20, "offset": 0.20, "duration": 0.45,
                    },
                    {
                        "type": "audio", "src": "assets/bgm.wav", "role": "bgm",
                        "start": 2.11, "duration": 0.50,
                    },
                ],
            },
        ],
    }
    if post:
        # A deterministic low-wetness post pass leaves card colors distinguishable.
        data["weather"] = {"rain": 0.0, "wetness": 0.05}
    return write_project(root, data)


def _clock_assertions(graph: compose.CompiledGraph, root: Path) -> None:
    assert graph.duration == pytest.approx(END)
    assert graph.fps == FPS
    assert float(graph.args[graph.args.index("-t") + 1]) == pytest.approx(END)
    assert str((root / "assets/voice.wav").resolve()) in graph.inputs
    # This source starts within the nominal request, but outside the encoded clock.
    assert str((root / "assets/bgm.wav").resolve()) not in graph.inputs
    filters = graph.filter_complex
    ends = re.findall(r"atrim=0:([0-9.]+)", filters)
    assert ends and all(float(end) == pytest.approx(END) for end in ends)
    assert "atrim=start_sample=12000" in filters
    assert "adelay=1400|1400" in filters
    assert "sidechaincompress" not in filters


def _snapshot(directory: Path) -> dict[Path, bytes]:
    return {path: path.read_bytes() for path in directory.rglob("*") if path.is_file()}


def _decode(path: Path, *args: str) -> bytes:
    return subprocess.run(
        [which_ffmpeg(), "-nostdin", "-v", "error", "-i", str(path), *args, "-"],
        check=True, capture_output=True, timeout=60,
    ).stdout


def test_rounded_clock_survives_real_post_and_delivery(project_dir: Path) -> None:
    recipe = _recipe(project_dir, post=True, two_pass=False)
    output = project_dir / "clock.mp4"
    output.write_bytes(b"previous delivery")
    legacy = project_dir / ".framekit-work" / output.stem
    legacy.mkdir(parents=True)
    (legacy / "subtitles.ass").write_bytes(b"old invalid subtitle sentinel")
    (legacy / "titles.ass").write_bytes(b"old invalid title sentinel")
    before = _snapshot(project_dir)

    plan = compose.render_project(recipe, output, dry_run=True)
    _clock_assertions(plan, project_dir)
    assert plan.subtitles_ass is not None and not plan.subtitles_ass.exists()
    assert not plan.work_dir.exists()
    assert "text overlay pass deferred" in plan.command
    assert _snapshot(project_dir) == before

    graph = compose.render_project(recipe, output)
    _clock_assertions(graph, project_dir)
    assert output.read_bytes() != before[output]
    assert not graph.work_dir.exists()
    after = _snapshot(project_dir)
    assert after.keys() == before.keys()
    assert all(after[path] == value for path, value in before.items() if path != output)

    report = probe_media(output)
    video = next(stream for stream in report["streams"] if stream["codec_type"] == "video")
    audio = next(stream for stream in report["streams"] if stream["codec_type"] == "audio")
    assert (video["width"], video["height"], video["fps"]) == (WIDTH, HEIGHT, FPS)
    assert video["duration"] == pytest.approx(END, abs=0.001)
    assert audio["sample_rate"] == RATE and audio["channels"] == 2

    raw = _decode(output, "-map", "0:v:0", "-an", "-pix_fmt", "rgb24", "-f", "rawvideo")
    assert len(raw) == FRAMES * WIDTH * HEIGHT * 3
    frames = np.frombuffer(raw, dtype=np.uint8).reshape(FRAMES, HEIGHT, WIDTH, 3)

    for index, expected in (
        (0, [0, 0, 0]), (10, [255, 0, 0]), (20, [0, 0, 0]),
        (30, [0, 0, 255]), (40, [0, 0, 0]),
    ):
        # A patch away from the caption is robust to lossy re-encoding.
        observed = np.median(frames[index, 12:32, 12:32], axis=(0, 1))
        assert np.max(np.abs(observed - expected)) < 28

    def white_pixels(index: int) -> int:
        return int(np.count_nonzero(frames[index, HEIGHT // 2:].min(axis=-1) > 200))

    # All three frames have the same red card; only the middle is in the shifted
    # caption interval [.35, .60). This tests libass output, not just ASS text.
    assert white_pixels(5) < 5
    assert white_pixels(9) > 20
    assert white_pixels(13) < 5

    # Inspect the existing signal as decoded PCM, never play audio.
    pcm = np.frombuffer(
        _decode(output, "-map", "0:a:0", "-vn", "-ac", "1", "-ar", str(RATE), "-f", "f32le"),
        dtype="<f4",
    )
    assert len(pcm) / RATE == pytest.approx(END, abs=1 / FPS + 1024 / RATE)

    def rms(start: float, end: float) -> float:
        segment = pcm[round(start * RATE):round(end * RATE)]
        assert len(segment) == round(end * RATE) - round(start * RATE)
        return float(np.sqrt(np.mean(segment**2)))

    steady = rms(0.30, 0.40)
    assert steady > 0.07
    # At output zero, the original fade is already halfway through: restarting
    # it after the shift would give an early/steady ratio around 0.29 instead.
    assert 0.45 < rms(0.05, 0.15) / steady < 0.90
    assert rms(0.90, 1.20) < 0.10 * steady
    assert rms(1.25, 1.35) < 0.10 * steady
    assert rms(1.50, 1.65) > 0.07
    assert rms(1.92, 2.05) < 0.10 * steady


def test_loudness_measurement_and_final_encode_share_rounded_clock(
    project_dir: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The real render above disables loudness normalization for stable PCM
    # assertions. This separate test checks two-pass planning with the same clips.
    recipe = _recipe(project_dir, post=False, two_pass=True)
    output = project_dir / "normalized.mp4"
    output.write_bytes(b"old delivery")
    phases: list[str] = []
    measured: list[tuple[Path, bytes]] = []

    def measure(graph: compose.CompiledGraph) -> dict[str, str]:
        phases.append("measure")
        _clock_assertions(graph, project_dir)
        args = graph.measurement_args
        assert args is not None and args.count("-map") == 1
        assert args[args.index("-map") + 1] == "[aout]"
        filters = args[args.index("-filter_complex") + 1]
        assert "print_format=json" in filters
        assert "[vout]" not in filters and "ass=filename=" not in filters
        ends = re.findall(r"atrim=0:([0-9.]+)", filters)
        assert ends and all(float(end) == pytest.approx(END) for end in ends)
        assert "atrim=start_sample=12000" in filters and "adelay=1400|1400" in filters
        assert output.read_bytes() == b"old delivery"
        assert graph.subtitles_ass is not None
        payload = graph.subtitles_ass.read_bytes()
        assert b"0:00:00.35,0:00:00.60" in payload
        assert b"A & B" in payload
        measured.append((graph.subtitles_ass, payload))
        return {
            "input_i": "-18", "input_tp": "-2", "input_lra": "5",
            "input_thresh": "-28", "target_offset": "0",
        }

    def encode(args: list[str], **_kwargs):
        phases.append("encode")
        assert output.read_bytes() == b"old delivery"
        assert float(args[args.index("-t") + 1]) == pytest.approx(END)
        filters = args[args.index("-filter_complex") + 1]
        assert "measured_I=-18" in filters
        ass, payload = measured[0]
        assert "ass=filename=" + compose.quote_filter_path(ass) in filters
        assert ass.read_bytes() == payload
        staged = Path(args[-1])
        assert staged != output
        staged.write_bytes(b"new delivery")
        return SimpleNamespace(returncode=0, stderr="")

    monkeypatch.setattr(compose, "_measure_loudnorm", measure)
    monkeypatch.setattr(compose, "run_command", encode)
    graph = compose.render_project(recipe, output)
    _clock_assertions(graph, project_dir)
    assert phases == ["measure", "encode"]
    assert graph.subtitles_ass == measured[0][0]
    assert not graph.work_dir.exists()
    assert output.read_bytes() == b"new delivery"
