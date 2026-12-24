"""WebVTT imports timed text without interpreting browser layout or metadata blocks."""

from pathlib import Path

import pytest

from framekit.errors import AssetError
from framekit.subtitles import Cue, load_cues, parse_srt, parse_vtt, shift_cues, write_ass


def test_webvtt_optional_hours_and_tab_settings(tmp_path: Path) -> None:
    vtt = (
        "\ufeffWEBVTT Synthetic example\r\n\r\n"
        "NOTE ignored comment\r\n"
        "Timing details belong outside this comment\r\nNot a caption\r\n\r\n"
        "STYLE\r\n::cue { color: lime; }\r\n\r\n"
        "REGION\r\nid:foot width:40% lines:3\r\n\r\n"
        "NOTEworthy\r\n"
        "00:01.000\t-->\t00:02.500\talign:start\tposition:40%\r\n"
        "<b>First</b>\r\nSecond line\r\n\r\n"
        "00:02.000 --> 00:03.000 line:90%\r\nOverlap\r\n\r\n"
        "long hours\r\n123:04:05.006 --> 123:04:06.007\r\nLater\r\n"
    )
    path = tmp_path / "sample.vtt"
    path.write_bytes(vtt.encode("utf-8"))
    expected = [
        Cue(1.0, 2.5, "First\nSecond line"),
        Cue(2.0, 3.0, "Overlap"),
        Cue(123 * 3600 + 4 * 60 + 5.006, 123 * 3600 + 4 * 60 + 6.007, "Later"),
    ]
    assert load_cues(path) == expected
    assert parse_vtt(vtt) == expected
    # Existing callers used parse_srt directly for a VTT text body.
    assert parse_srt(vtt) == expected


@pytest.mark.parametrize(
    "timing",
    [
        "00:60.000 --> 01:01.000",
        "00:00.000 --> 00:60.000",
        "1:00:00.000 --> 01:00:01.000",
        "00:01,000 --> 00:02.000",
        "00:01.00 --> 00:02.000",
        "00:01.0000 --> 00:02.000",
        "00:01.000junk --> 00:02.000",
        "00:01.000-->00:02.000",
        "00:02.000 --> 00:01.000",
        "00:01.000 --> 00:01.000",
        "00:01.000 --> 00:02.000 trailing",
        "00:01.000 --> 00:02.000 --> 00:03.000",
        "٠٠:٠١.٠٠٠ --> 00:02.000",
    ],
)
def test_malformed_vtt_timing_rejected(timing: str) -> None:
    with pytest.raises(AssetError, match="WebVTT"):
        parse_vtt(f"WEBVTT\n\noptional cue id\n{timing}\nText\n")


@pytest.mark.parametrize(
    "vtt",
    [
        "WEBVTT-invalid\n\n00:01.000 --> 00:02.000\nText\n",
        "WEBVTT\n00:01.000 --> 00:02.000\nText\n",
        "WEBVTT\n \n00:01.000 --> 00:02.000\nText\n",
        "WEBVTT\n\norphan identifier\n",
        "WEBVTT\n\n00:03.000 --> 00:04.000\nLater\n\n00:01.000 --> 00:02.000\nEarlier\n",
        "WEBVTT\n\nid\n00:01.000 --> 00:02.000\nOne\n\nid\n00:02.000 --> 00:03.000\nTwo\n",
        "WEBVTT\n\n00:01.000 --> 00:02.000\nOne\n00:02.000 --> 00:03.000\nTwo\n",
    ],
)
def test_malformed_vtt_blocks_rejected(vtt: str) -> None:
    with pytest.raises(AssetError, match="WebVTT"):
        parse_vtt(vtt)


@pytest.mark.parametrize("identifier", ["NOTE", "NOTE comment", "STYLE", "REGION", " \t", "\u00a0"])
def test_vtt_cue_id_can_look_like_metadata_or_whitespace(identifier: str) -> None:
    vtt = f"WEBVTT\n\n{identifier}\n00:01.000 --> 00:02.000\nRetained\n"
    assert parse_vtt(vtt) == [Cue(1.0, 2.0, "Retained")]


def test_webvtt_only_empty_lines_separate_blocks() -> None:
    vtt = (
        "WEBVTT\n\n"
        "00:01.000 --> 00:02.000\nFirst\n\u00a0\n \t \nLast\n\n"
        "00:02.000 --> 00:03.000\n\u00a0\n"
    )
    assert parse_vtt(vtt) == [
        Cue(1.0, 2.0, "First\n\u00a0\n \t \nLast"),
        Cue(2.0, 3.0, "\u00a0"),
    ]


def test_vtt_character_references_decoded_once_after_tags() -> None:
    vtt = (
        "WEBVTT\tSynthetic --> header\r\r"
        "00:01.000 --> 00:02.000\r"
        "<b>A &amp; B &lt;i&gt; &amp;lt; &#x41;</b>\r"
        "X&#13;&#10;Y&#13;Z&NewLine;Last \x00\r"
    )
    expected = [Cue(1.0, 2.0, "A & B <i> &lt; A\nX\nY\nZ\nLast \ufffd")]
    assert parse_vtt(vtt) == expected
    assert parse_srt(vtt) == expected


@pytest.mark.parametrize("keyword", ["NOTE", "STYLE", "REGION"])
def test_vtt_arrow_in_metadata_body_rejected(keyword: str) -> None:
    with pytest.raises(AssetError, match="WebVTT timing in metadata"):
        parse_vtt(f"WEBVTT\n\n{keyword}\nNo timed cue\nExtra --> text\n")


def test_vtt_hls_timestamp_map_rejected(tmp_path: Path) -> None:
    vtt = (
        "WEBVTT\nX-TIMESTAMP-MAP=LOCAL:00:00:00.000,MPEGTS:900000\n\n"
        "00:01.000 --> 00:02.000\nText\n"
    )
    path = tmp_path / "mapped.vtt"
    path.write_text(vtt, encoding="utf-8")
    for parse in (parse_vtt, parse_srt):
        with pytest.raises(AssetError, match="HLS timestamp maps are unsupported"):
            parse(vtt)
    with pytest.raises(AssetError, match="HLS timestamp maps are unsupported"):
        load_cues(path)


@pytest.mark.parametrize("identifier", ["WEBVTTfoo", "WEBVTT", "WEBVTT example"])
def test_legacy_srt_identifier_not_mistaken_for_vtt_header(identifier: str) -> None:
    srt = f"{identifier}\n01:02:03,25 --> 01:02:04,500\nText &amp;\n"
    assert parse_srt(srt) == [Cue(3723.25, 3724.5, "Text &amp;")]


def test_vtt_suffix_requires_header(tmp_path: Path) -> None:
    path = tmp_path / "missing.vtt"
    path.write_text("00:01.000 --> 00:02.000\nText", encoding="utf-8")
    with pytest.raises(AssetError, match="WebVTT header"):
        load_cues(path)


def test_vtt_shift_and_ass_export_uses_resolved_times(tmp_path: Path) -> None:
    cues = parse_vtt(
        "WEBVTT\n\n00:00.100 --> 00:00.500\nEarly\n\n"
        "00:00.750 --> 00:02.500\nKept\nTwo lines\n\n"
        "01:00:00.000 --> 01:00:01.250\nHour\n"
    )
    shifted = shift_cues(cues, -1.0)
    expected = [Cue(0.0, 1.5, "Kept\nTwo lines"), Cue(3599.0, 3600.25, "Hour")]
    assert shifted == expected
    ass = write_ass(shifted, tmp_path / "shifted.ass", width=320, height=180)
    events = [line for line in ass.read_text(encoding="utf-8").splitlines() if line.startswith("Dialogue:")]
    assert events == [
        r"Dialogue: 0,0:00:00.00,0:00:01.50,Default,,0,0,0,,Kept\NTwo lines",
        "Dialogue: 0,0:59:59.00,1:00:00.25,Default,,0,0,0,,Hour",
    ]


def test_srt_comma_hours_and_existing_short_fraction_unchanged(tmp_path: Path) -> None:
    srt = "1\n01:02:03,25 --> 01:02:04,500\nText\n"
    expected = [Cue(3723.25, 3724.5, "Text")]
    path = tmp_path / "legacy.srt"
    path.write_text(srt, encoding="utf-8")
    assert parse_srt(srt) == expected
    assert load_cues(path) == expected
