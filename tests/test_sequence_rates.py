"""Sequence delivery must use one timing source for pixels and file metadata."""

import json
import shutil
import subprocess
from fractions import Fraction

import pytest
from PIL import Image

from framekit import post
from framekit.cli import build_parser
from framekit.errors import RenderError
from framekit.probe import sequence_rate


@pytest.mark.parametrize("value", ["0/0", "1/0", "-1", "NaN", "inf", "1e999999999", True, 0])
def test_invalid_rate_leaves_destination_untouched(tmp_path, value):
    result = tmp_path / "existing.mp4"
    result.write_bytes(b"original")
    with pytest.raises(RenderError, match="frame rate"):
        post.process_image_sequence([tmp_path / "missing.png"], result, fps=value)
    assert result.read_bytes() == b"original"


def test_cli_keeps_video_ratios_and_decimal_rates_distinct():
    parser = build_parser()
    for value, expected in [("30000/1001", Fraction(30000, 1001)), ("29.97", Fraction(2997, 100))]:
        args = parser.parse_args(["look", "frame.png", "-o", "video.mp4", "--fps", value])
        assert args.fps == expected
    assert sequence_rate(24000 / 1001) == Fraction(24000, 1001)


@pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="needs FFmpeg")
@pytest.mark.parametrize("rate", ["24000/1001", Fraction(30000, 1001), 24.0])
def test_sequence_export_matches_effect_clock(tmp_path, rate, monkeypatch):
    img = tmp_path / "frame.png"
    Image.new("RGB", (64, 36), "red").save(img)
    times = []
    original = post.process_frame

    def observe(rgb, **kwargs):
        look = kwargs["look_ctx"]
        weather = kwargs["weather_ctx"]
        times.append((look.time, weather.time, weather.duration))
        return original(rgb, **kwargs)

    monkeypatch.setattr(post, "process_frame", observe)
    out = post.process_image_sequence([img] * 12, tmp_path / "test.mp4", fps=rate)
    expected = Fraction(rate)
    assert times == [
        (float(i / expected), float(i / expected), float(12 / expected)) for i in range(12)
    ]
    stream = json.loads(
        subprocess.check_output(
            ["ffprobe", "-v", "error", "-show_streams", "-count_frames", "-of", "json", str(out)]
        )
    )["streams"][0]
    assert Fraction(stream["avg_frame_rate"]) == expected
    assert int(stream["nb_read_frames"]) == 12
    assert int(stream["duration_ts"]) * Fraction(stream["time_base"]) == 12 / expected
