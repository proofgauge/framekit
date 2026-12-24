"""SRT / VTT / ASS import, timing shift, restyle, and ASS export."""

from __future__ import annotations

import re
from dataclasses import dataclass
from html import unescape
from pathlib import Path

from framekit.errors import AssetError
from framekit.fonts import find_font, font_family_name
from framekit.models import SubtitleStyle

_TS_SRT = re.compile(
    r"(?P<h>\d{1,2}):(?P<m>\d{2}):(?P<s>\d{2})[,.](?P<ms>\d{1,3})"
)
_CUE_SPLIT = re.compile(r"\n\s*\n", re.MULTILINE)
_TS_VTT = re.compile(r"(?:(?P<h>[0-9]{2,}):)?(?P<m>[0-5][0-9]):(?P<s>[0-5][0-9])\.(?P<ms>[0-9]{3})")
_VTT_HEADER = re.compile(r"WEBVTT(?:[ \t][^\r\n]*)?")
_VTT_TIMING = re.compile(
    r"(?P<start>[^ \t]+)[ \t]+-->[ \t]+(?P<end>[^ \t]+)(?:[ \t]+[^ \t:]+:[^ \t]+)*[ \t]*"
)
_VTT_NON_CUE = re.compile(r"NOTE(?:[ \t].*)?|(?:STYLE|REGION)[ \t]*")


@dataclass
class Cue:
    start: float
    end: float
    text: str


def parse_timestamp(value: str) -> float:
    match = _TS_SRT.search(value.strip())
    if not match:
        raise AssetError(f"Invalid subtitle timestamp: {value}")
    hours = int(match.group("h"))
    minutes = int(match.group("m"))
    seconds = int(match.group("s"))
    millis = int(match.group("ms").ljust(3, "0"))
    return hours * 3600 + minutes * 60 + seconds + millis / 1000.0


def format_ass_time(seconds: float) -> str:
    if seconds < 0:
        seconds = 0.0
    total_cs = int(round(seconds * 100))
    cs = total_cs % 100
    total_s = total_cs // 100
    s = total_s % 60
    total_m = total_s // 60
    m = total_m % 60
    h = total_m // 60
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def _parse_vtt_timestamp(value: str) -> float:
    match = _TS_VTT.fullmatch(value)
    if not match:
        raise AssetError("Invalid WebVTT timestamp")
    try:
        hours = int(match.group("h") or "0")
        minutes = int(match.group("m"))
        seconds = int(match.group("s"))
        millis = int(match.group("ms"))
        return hours * 3600 + minutes * 60 + seconds + millis / 1000.0
    except (ValueError, OverflowError) as exc:
        raise AssetError("WebVTT timestamp is too large") from exc


def parse_vtt(text: str) -> list[Cue]:
    """Import WebVTT timing/text, not the browser's layout and styling model."""
    body = text.removeprefix("\ufeff").replace("\x00", "\ufffd")
    body = body.replace("\r\n", "\n").replace("\r", "\n")
    header, _, tail = body.partition("\n")
    if not _VTT_HEADER.fullmatch(header):
        raise AssetError("Invalid WebVTT header")
    if not tail.strip("\n"):
        return []
    if not tail.startswith("\n"):
        # RFC 8216 maps cue times to the media clock; never guess that offset.
        if any(line.startswith("X-TIMESTAMP-MAP=") for line in tail.partition("\n\n")[0].split("\n")):
            raise AssetError("WebVTT HLS timestamp maps are unsupported")
        raise AssetError("WebVTT header must be followed by an empty line")

    cues: list[Cue] = []
    seen_ids: set[str] = set()
    previous_start = 0.0
    for block_number, block in enumerate(re.split(r"\n{2,}", tail.strip("\n")), 1):
        lines = block.split("\n")
        # Timing has priority over keywords: a cue ID can itself be NOTE, STYLE or REGION.
        if "-->" in lines[0]:
            timing_index = 0
        elif len(lines) > 1 and "-->" in lines[1]:
            timing_index = 1
        elif _VTT_NON_CUE.fullmatch(lines[0]):
            if "-->" in block:
                raise AssetError(f"Unexpected WebVTT timing in metadata block {block_number}")
            continue
        else:
            raise AssetError(f"Missing WebVTT cue timing in block {block_number}")
        if timing_index == 1:
            identifier = lines[0]
            if identifier in seen_ids:
                raise AssetError(f"Duplicate WebVTT cue identifier in block {block_number}")
            seen_ids.add(identifier)

        timing = lines[timing_index]
        match = _VTT_TIMING.fullmatch(timing)
        if match is None or timing.count("-->") != 1:
            raise AssetError(f"Invalid WebVTT cue timing in block {block_number}")
        start = _parse_vtt_timestamp(match.group("start"))
        end = _parse_vtt_timestamp(match.group("end"))
        if end <= start or start < previous_start:
            raise AssetError(f"Invalid WebVTT cue time order in block {block_number}")
        previous_start = start
        payload = "\n".join(lines[timing_index + 1:])
        if "-->" in payload:
            raise AssetError(f"Unexpected WebVTT cue timing in payload of block {block_number}")
        # Strip tags before decoding character references exactly once. Literal
        # escaped angle brackets must remain text, not be treated as markup.
        payload = unescape(re.sub(r"<[^>]+>", "", payload))
        payload = payload.replace("\r\n", "\n").replace("\r", "\n")
        if payload:
            cues.append(Cue(start, end, payload))
    return cues


def parse_srt(text: str) -> list[Cue]:
    cues: list[Cue] = []
    body = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    header, _, tail = body.removeprefix("\ufeff").partition("\n")
    if _VTT_HEADER.fullmatch(header) and (not tail or tail.startswith(("\n", "X-TIMESTAMP-MAP="))):
        return parse_vtt(text)
    for block in _CUE_SPLIT.split(body):
        lines = [line for line in block.split("\n") if line.strip() != ""]
        if not lines:
            continue
        if "-->" not in lines[0] and len(lines) > 1:
            lines = lines[1:]
        if not lines or "-->" not in lines[0]:
            continue
        start_raw, end_raw = [part.strip() for part in lines[0].split("-->")]
        end_raw = end_raw.split(" ")[0]
        payload = "\n".join(lines[1:]).strip()
        payload = re.sub(r"<[^>]+>", "", payload)
        if not payload:
            continue
        cues.append(Cue(parse_timestamp(start_raw), parse_timestamp(end_raw), payload))
    return cues


def parse_ass_events(text: str) -> list[Cue]:
    cues: list[Cue] = []
    in_events = False
    format_fields: list[str] = []
    for raw in text.replace("\r\n", "\n").split("\n"):
        line = raw.strip()
        if line.lower() == "[events]":
            in_events = True
            continue
        if line.startswith("[") and line.endswith("]") and line.lower() != "[events]":
            in_events = False
            continue
        if not in_events:
            continue
        if line.lower().startswith("format:"):
            format_fields = [part.strip().lower() for part in line.split(":", 1)[1].split(",")]
            continue
        if not line.lower().startswith("dialogue:"):
            continue
        payload = line.split(":", 1)[1].lstrip()
        if format_fields:
            parts = payload.split(",", len(format_fields) - 1)
            mapping = {format_fields[i]: parts[i] if i < len(parts) else "" for i in range(len(format_fields))}
            start = _ass_time_to_seconds(mapping.get("start", "0:00:00.00"))
            end = _ass_time_to_seconds(mapping.get("end", "0:00:00.00"))
            text_value = mapping.get("text", "")
        else:
            parts = payload.split(",", 9)
            if len(parts) < 10:
                continue
            start = _ass_time_to_seconds(parts[1])
            end = _ass_time_to_seconds(parts[2])
            text_value = parts[9]
        text_value = text_value.replace("\\N", "\n").replace("\\n", "\n")
        text_value = re.sub(r"\{[^}]*\}", "", text_value)
        cues.append(Cue(start, end, text_value))
    return cues


def _ass_time_to_seconds(value: str) -> float:
    bits = value.strip().split(":")
    if len(bits) != 3:
        raise AssetError(f"Invalid ASS timestamp: {value}")
    hours = int(bits[0])
    minutes = int(bits[1])
    seconds = float(bits[2])
    return hours * 3600 + minutes * 60 + seconds


def load_cues(path: str | Path) -> list[Cue]:
    file_path = Path(path)
    if not file_path.exists():
        raise AssetError(f"Subtitle file not found: {file_path}")
    text = file_path.read_text(encoding="utf-8-sig")
    suffix = file_path.suffix.lower()
    if suffix == ".ass":
        return parse_ass_events(text)
    if suffix == ".vtt":
        return parse_vtt(text)
    if suffix == ".srt":
        return parse_srt(text)
    raise AssetError(f"Unsupported subtitle format: {file_path.suffix}")


def shift_cues(cues: list[Cue], offset: float) -> list[Cue]:
    shifted: list[Cue] = []
    for cue in cues:
        start = cue.start + offset
        end = cue.end + offset
        if end <= 0:
            continue
        shifted.append(Cue(max(0.0, start), max(0.0, end), cue.text))
    return shifted


def _ass_color(hex_color: str) -> str:
    value = hex_color.strip().lstrip("#")
    if len(value) == 6:
        r, g, b = value[0:2], value[2:4], value[4:6]
        a = "00"
    elif len(value) == 8:
        r, g, b, a_rgb = value[0:2], value[2:4], value[4:6], value[6:8]
        # ASS alpha is inverted (00 = opaque).
        a = f"{255 - int(a_rgb, 16):02X}"
    else:
        r, g, b, a = "FF", "FF", "FF", "00"
    return f"&H{a}{b}{g}{r}".upper()


def _alignment(align: str) -> int:
    return {"left": 1, "center": 2, "right": 3}.get(align, 2)


def write_ass(
    cues: list[Cue],
    dest: str | Path,
    *,
    width: int,
    height: int,
    style: SubtitleStyle | None = None,
    font_path: Path | None = None,
    title: str = "framekit",
) -> Path:
    style = style or SubtitleStyle()
    font_path = font_path or find_font(style.font)
    family = font_family_name(font_path) if style.font is None else (style.font or font_family_name(font_path))
    primary = _ass_color(style.color)
    outline = _ass_color(style.outline)
    align = _alignment(style.align)
    dest_path = Path(dest)
    lines = [
        "[Script Info]",
        f"Title: {title}",
        "ScriptType: v4.00+",
        "WrapStyle: 0",
        "ScaledBorderAndShadow: yes",
        f"PlayResX: {width}",
        f"PlayResY: {height}",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, "
        "BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, "
        "BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        (
            f"Style: Default,{family},{style.font_size},{primary},&H000000FF,{outline},"
            f"&H64000000,0,0,0,0,100,100,0,0,1,{style.outline_width:.2f},0,{align},"
            f"48,48,{style.margin_v},1"
        ),
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    for cue in cues:
        text = cue.text.replace("\n", "\\N")
        lines.append(
            f"Dialogue: 0,{format_ass_time(cue.start)},{format_ass_time(cue.end)},"
            f"Default,,0,0,0,,{text}"
        )
    dest_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return dest_path
