from pathlib import Path

from framekit.models import SubtitleStyle
from framekit.subtitles import load_cues, parse_srt, shift_cues, write_ass

SRT = """1
00:00:01,000 --> 00:00:02,500
Hello

2
00:00:03,000 --> 00:00:04,000
World
"""

VTT = """WEBVTT

00:00:01.000 --> 00:00:02.500
Hello
"""


def test_parse_srt_and_vtt() -> None:
    srt = parse_srt(SRT)
    assert len(srt) == 2
    assert srt[0].text == "Hello"
    assert srt[0].start == 1.0
    vtt = parse_srt(VTT)
    assert vtt[0].end == 2.5


def test_shift_and_ass_export(tmp_path: Path) -> None:
    cues = shift_cues(parse_srt(SRT), 0.5)
    assert cues[0].start == 1.5
    dest = write_ass(cues, tmp_path / "out.ass", width=1280, height=720, style=SubtitleStyle())
    text = dest.read_text(encoding="utf-8")
    assert "PlayResX: 1280" in text
    assert "Hello" in text


def test_load_example_captions(assets_dir: Path) -> None:
    cues = load_cues(assets_dir / "captions.srt")
    assert len(cues) == 2
    vtt = load_cues(assets_dir / "captions.vtt")
    assert vtt[0].text.startswith("CPU-only")
