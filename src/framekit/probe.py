"""Human-readable and JSON media probing."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from framekit.ffmpeg import ffprobe_json


def probe_media(path: str | Path) -> dict[str, Any]:
    info = ffprobe_json(path)
    streams = []
    for stream in info.get("streams") or []:
        entry = {
            "index": stream.get("index"),
            "codec_type": stream.get("codec_type"),
            "codec_name": stream.get("codec_name"),
            "duration": _maybe_float(stream.get("duration")),
        }
        if stream.get("codec_type") == "video":
            entry.update(
                {
                    "width": stream.get("width"),
                    "height": stream.get("height"),
                    "pix_fmt": stream.get("pix_fmt"),
                    "fps": _parse_fps(stream.get("avg_frame_rate") or stream.get("r_frame_rate")),
                }
            )
        if stream.get("codec_type") == "audio":
            entry.update(
                {
                    "sample_rate": _maybe_int(stream.get("sample_rate")),
                    "channels": stream.get("channels"),
                    "channel_layout": stream.get("channel_layout"),
                }
            )
        streams.append(entry)
    fmt = info.get("format") or {}
    return {
        "path": str(Path(path)),
        "format": fmt.get("format_name"),
        "duration": _maybe_float(fmt.get("duration")),
        "size": _maybe_int(fmt.get("size")),
        "bit_rate": _maybe_int(fmt.get("bit_rate")),
        "streams": streams,
    }


def format_probe(report: dict[str, Any]) -> str:
    lines = [
        f"path: {report['path']}",
        f"format: {report.get('format')}",
        f"duration: {report.get('duration')}",
        f"size: {report.get('size')}",
    ]
    for stream in report.get("streams") or []:
        kind = stream.get("codec_type")
        if kind == "video":
            lines.append(
                "video: "
                f"{stream.get('codec_name')} {stream.get('width')}x{stream.get('height')} "
                f"{stream.get('fps')} fps {stream.get('pix_fmt')}"
            )
        elif kind == "audio":
            lines.append(
                "audio: "
                f"{stream.get('codec_name')} {stream.get('sample_rate')} Hz "
                f"{stream.get('channels')} ch"
            )
        else:
            lines.append(f"{kind}: {stream.get('codec_name')}")
    return "\n".join(lines)


def _maybe_float(value: Any) -> float | None:
    if value in (None, "N/A"):
        return None
    return float(value)


def _maybe_int(value: Any) -> int | None:
    if value in (None, "N/A"):
        return None
    return int(value)


def _parse_fps(value: Any) -> float | None:
    if not value or value in {"0/0", "N/A"}:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str) and "/" in value:
        num, den = value.split("/", 1)
        if float(den) == 0:
            return None
        return float(num) / float(den)
    return float(value)
