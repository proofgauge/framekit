"""Human-readable and JSON media probing."""

from __future__ import annotations

import math
from decimal import Decimal, InvalidOperation
from fractions import Fraction
from pathlib import Path
from typing import Any

from framekit.ffmpeg import ffprobe_json


def probe_media(path: str | Path, *, video_details: bool = False) -> dict[str, Any]:
    """Probe media; request detailed video fields for fixed-raster decoding."""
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
            # ffprobe often reports a truthy "0/0" for a missing average.
            rate = _frame_rate(stream.get("avg_frame_rate")) or _frame_rate(stream.get("r_frame_rate"))
            entry.update(
                {
                    "width": stream.get("width"),
                    "height": stream.get("height"),
                    "pix_fmt": stream.get("pix_fmt"),
                    "fps": float(rate) if rate is not None else None,
                }
            )
            if video_details:
                if "avg_frame_rate" in stream or "r_frame_rate" in stream:
                    entry["frame_rate"] = str(rate) if rate is not None else None
                entry.update(
                    {
                        "attached_pic": bool((stream.get("disposition") or {}).get("attached_pic")),
                        "display_transform": _has_display_transform(stream),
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


def _has_display_transform(stream: dict[str, Any]) -> bool:
    # A rotation angle alone cannot identify flips, scale or translation.
    # Accept only a known identity matrix (FFmpeg 16.16 / 2.30 fixed point).
    identity = (65536, 0, 0, 0, 65536, 0, 0, 0, 1073741824)
    for side in stream.get("side_data_list") or []:
        if side.get("side_data_type") == "Display Matrix":
            try:
                matrix = tuple(
                    int(value)
                    for line in side["displaymatrix"].splitlines() if line.strip()
                    for value in line.split(":", 1)[1].split()
                )
                if matrix != identity or float(side.get("rotation", 0)) % 360 != 0:
                    return True
            except (AttributeError, IndexError, KeyError, TypeError, ValueError):
                return True
    for name, value in (stream.get("tags") or {}).items():
        if name.lower() == "rotate":
            try:
                if float(value) % 360 != 0:
                    return True
            except (TypeError, ValueError):
                return True
    return False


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


def _frame_rate(value: Any) -> Fraction | None:
    """Accept a positive rate only. A missing or unusable rate permits the next source."""
    if isinstance(value, bool) or not isinstance(value, (int, float, str, Fraction)):
        return None
    try:
        text = str(value).strip()
        if len(text) > 128:
            return None
        # Bound exponents before Fraction expands a power of ten.
        if "e" in text.lower():
            decimal = Decimal(text)
            if not decimal.is_finite() or not -324 <= decimal.adjusted() <= 308:
                return None
            rate = Fraction(decimal)
        else:
            rate = Fraction(text)
        fps = float(rate)
    except (InvalidOperation, ValueError, ZeroDivisionError, OverflowError):
        return None
    return rate if 0 < fps and math.isfinite(fps) else None


def sequence_rate(value: float | str | Fraction) -> Fraction:
    """Resolve the rate used by both the sequence clock and the encoder."""
    rate = _frame_rate(value)
    if rate is not None and isinstance(value, float):
        # Recover common video ratios from the Python float API.
        rate = rate.limit_denominator(1_000_000)
    if rate is None or rate <= 0 or max(rate.numerator, rate.denominator) > 2_147_483_647:
        raise ValueError("Image-sequence frame rate must be positive and finite and fit an FFmpeg fraction")
    return rate


def _parse_fps(value: Any) -> float | None:
    rate = _frame_rate(value)
    return float(rate) if rate is not None else None
