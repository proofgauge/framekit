"""Inspect the staged MP4 before replacing a previously approved render."""

from __future__ import annotations

import json
import math
import subprocess
import tempfile
from fractions import Fraction
from pathlib import Path

from framekit.errors import RenderError
from framekit.ffmpeg import which_ffprobe


def _streams(path: Path) -> list[dict]:
    # Count decoded frames. Reading nb_frames alone would trust the header.
    fields = (
        "codec_type,codec_name,width,height,avg_frame_rate,nb_read_frames,"
        "duration,sample_rate,channels,start_time"
    )
    command = [
        which_ffprobe(),
        "-v",
        "error",
        "-count_frames",
        "-show_entries",
        f"stream={fields}",
        "-of",
        "json",
        str(path),
    ]
    with tempfile.TemporaryFile() as errors:
        result = subprocess.run(command, stdout=subprocess.PIPE, stderr=errors, check=False)
        # A damaged stream can still yield a JSON result with exit code zero.
        if result.returncode or errors.tell():
            errors.seek(0)
            detail = errors.read(2048).decode(errors="replace").strip()
            raise RenderError(f"Output could not be decoded cleanly. {detail}")
    try:
        streams = json.loads(result.stdout)["streams"]
        if not isinstance(streams, list) or not all(isinstance(s, dict) for s in streams):
            raise TypeError
        return streams
    except (KeyError, TypeError, ValueError) as exc:
        raise RenderError("No usable decoded stream report for the output") from exc


def _timing(stream: dict, expected: float, tolerance: float) -> None:
    duration = float(stream["duration"])
    start = float(stream["start_time"])
    kind = stream["codec_type"]
    if not math.isfinite(start) or abs(start) > tolerance:
        raise RenderError(f"Output {kind} has an unexpected start time of {start:g} seconds")
    if not math.isfinite(duration) or duration <= 0 or abs(duration - expected) > tolerance:
        raise RenderError(f"Output {kind} lasts {duration:g} seconds, expected {expected:g}")


def verify_render(
    path: Path, *, width: int, height: int, fps: float, duration: float, sample_rate: int
) -> None:
    """Decode the staged render and check it against the compiled program clock."""
    try:
        streams = _streams(path)
        video = [s for s in streams if s.get("codec_type") == "video"]
        audio = [s for s in streams if s.get("codec_type") == "audio"]
        if len(streams) != 2 or len(video) != 1 or len(audio) != 1:
            raise RenderError("Expected one video stream and one audio stream in the output")
        v, a = video[0], audio[0]
        if v["codec_name"] != "h264" or (v["width"], v["height"]) != (width, height):
            raise RenderError(f"Expected {width}x{height} H.264 video in the output")
        frames = round(duration * fps)
        actual = int(v["nb_read_frames"])
        if actual != frames:
            raise RenderError(f"Decoded {actual} video frames, expected {frames}")
        rate = float(Fraction(v["avg_frame_rate"]))
        if not math.isclose(rate, fps, rel_tol=1e-5, abs_tol=1e-6):
            raise RenderError(f"Output video rate is {rate:g} fps, expected {fps:g}")
        if a["codec_name"] != "aac" or a["channels"] != 2 or int(a["sample_rate"]) != sample_rate:
            raise RenderError(f"Expected stereo AAC at {sample_rate} Hz in the output")
        audio_frames = int(a["nb_read_frames"])
        # The AAC-LC encoder in this pipeline emits 1,024 samples per access unit.
        # The final packet may include padding, or be trimmed by an MP4 edit.
        if (
            audio_frames < 1
            or abs(audio_frames * 1024 - duration * sample_rate) > 1024 + 0.002 * sample_rate
        ):
            raise RenderError(
                f"Decoded {audio_frames} AAC frames for a {duration:g}-second program"
            )
        # MP4 timestamp rounding and one AAC access unit of padding.
        _timing(v, duration, 0.002)
        _timing(a, duration, 1024 / sample_rate + 0.002)
    except (OSError, KeyError, ValueError, TypeError, ArithmeticError) as exc:
        raise RenderError(
            "Cannot verify output. Check FFprobe and the encoded stream metadata."
        ) from exc
