"""FFmpeg / ffprobe process helpers and filtergraph escaping."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

from framekit.errors import ProbeError, RenderError


def which_ffmpeg() -> str:
    path = shutil.which("ffmpeg")
    if not path:
        raise RenderError("ffmpeg was not found on PATH. Install FFmpeg and retry.")
    return path


def which_ffprobe() -> str:
    path = shutil.which("ffprobe")
    if not path:
        raise ProbeError("ffprobe was not found on PATH. Install FFmpeg and retry.")
    return path


def run_command(
    args: list[str],
    *,
    check: bool = True,
    capture: bool = True,
) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        args,
        check=False,
        capture_output=capture,
        text=True,
    )
    if check and result.returncode != 0:
        stderr = (result.stderr or "").strip()
        stdout = (result.stdout or "").strip()
        detail = stderr or stdout or f"exit code {result.returncode}"
        raise RenderError(f"Command failed: {' '.join(args[:4])} …\n{detail}")
    return result


def ffprobe_json(path: str | Path) -> dict[str, Any]:
    media = Path(path)
    if not media.exists():
        raise ProbeError(f"Media file not found: {media}")
    result = run_command(
        [
            which_ffprobe(),
            "-v",
            "error",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            str(media),
        ],
        check=False,
    )
    if result.returncode != 0:
        raise ProbeError(result.stderr.strip() or f"ffprobe failed for {media}")
    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise ProbeError(f"ffprobe returned invalid JSON for {media}") from exc


def probe_duration(path: str | Path) -> float:
    info = ffprobe_json(path)
    fmt = info.get("format") or {}
    if fmt.get("duration") not in (None, "N/A"):
        return float(fmt["duration"])
    for stream in info.get("streams") or []:
        if stream.get("duration") not in (None, "N/A"):
            return float(stream["duration"])
    raise ProbeError(f"Could not determine duration for {path}")


def probe_video_size(path: str | Path) -> tuple[int, int] | None:
    info = ffprobe_json(path)
    for stream in info.get("streams") or []:
        if stream.get("codec_type") == "video":
            width = stream.get("width")
            height = stream.get("height")
            if width and height:
                return int(width), int(height)
    return None


def escape_filter_value(value: str) -> str:
    """Escape a value for use inside an FFmpeg filtergraph option."""
    escaped = (
        value.replace("\\", "\\\\")
        .replace(":", "\\:")
        .replace("'", "\\'")
        .replace("[", "\\[")
        .replace("]", "\\]")
        .replace(",", "\\,")
        .replace(";", "\\;")
    )
    return escaped


def escape_drawtext(value: str) -> str:
    return (
        value.replace("\\", "\\\\")
        .replace(":", "\\:")
        .replace("'", "\\'")
        .replace("%", "\\%")
    )


def quote_filter_path(path: str | Path) -> str:
    return f"'{escape_filter_value(str(path))}'"


def format_command(args: list[str]) -> str:
    """Render a shell-friendly command line for --dry-run output."""
    parts: list[str] = []
    for arg in args:
        if not arg or any(ch in arg for ch in ' \t\n"\'\\$&|;<>()[]{}'):
            parts.append("'" + arg.replace("'", "'\"'\"'") + "'")
        else:
            parts.append(arg)
    return " ".join(parts)
