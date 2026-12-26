"""CPU post pipeline: decode frames, apply look/weather, re-encode."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from contextlib import suppress
from fractions import Fraction
from pathlib import Path
from typing import BinaryIO

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from framekit.delivery import check_output_target, require_output, staged_delivery
from framekit.errors import ProbeError, RenderError
from framekit.ffmpeg import ffprobe_json, run_command, which_ffmpeg
from framekit.looks.engine import LOOK_NAMES, LookContext, apply_look, normalize_look
from framekit.models import WeatherSpec
from framekit.probe import probe_media, sequence_rate
from framekit.weather import WeatherContext, apply_weather, weather_active


def _even(value: int) -> int:
    return value if value % 2 == 0 else value - 1


def _close_pipe(pipe: object | None) -> None:
    if pipe is None:
        return
    close = getattr(pipe, "close", None)
    if callable(close):
        close()


def load_rgb(path: str | Path) -> np.ndarray:
    with Image.open(path) as image:
        return np.asarray(image.convert("RGB"), dtype=np.uint8)


def save_rgb(path: str | Path, rgb: np.ndarray) -> None:
    Image.fromarray(rgb, mode="RGB").save(path)


def process_frame(
    rgb: np.ndarray,
    *,
    look: str | None,
    weather: WeatherSpec | None,
    look_ctx: LookContext,
    weather_ctx: WeatherContext,
) -> np.ndarray:
    out = apply_look(rgb, look, look_ctx)
    if weather is not None and weather_active(weather.rain_amount, weather.wetness):
        out = apply_weather(
            out,
            rain=weather.rain_amount,
            wind_angle=weather.wind_angle,
            wind_strength=weather.wind_strength,
            wetness=weather.wetness,
            ctx=weather_ctx,
        )
    return out


def process_image(
    src: str | Path,
    dest: str | Path,
    *,
    look: str | None = None,
    weather: WeatherSpec | None = None,
    preview: bool = False,
) -> Path:
    source, dest_path = Path(src), Path(dest)
    check_output_target(dest_path, [source])
    rgb = load_rgb(source)
    out = process_frame(
        rgb,
        look=look,
        weather=weather,
        look_ctx=LookContext(preview=preview),
        weather_ctx=WeatherContext(),
    )
    with staged_delivery(dest_path, [source]) as (_, final_stage):
        save_rgb(final_stage, out)
    return dest_path


def _select_video(report: dict, path: Path) -> dict:
    video = next(
        (stream for stream in report["streams"]
         if stream["codec_type"] == "video" and not stream.get("attached_pic")),
        None,
    )
    if video is None:
        raise RenderError(f"No moving video stream in {path}")
    return video


def _video_size_from_stream(video: dict, path: Path) -> tuple[int, int, float]:
    if not video.get("width") or not video.get("height"):
        raise RenderError(f"No video dimensions in {path}")
    width, height = int(video["width"]), int(video["height"])
    # Legacy probes without either rate field keep the historical default.
    if "frame_rate" in video and video["frame_rate"] is None:
        raise RenderError(f"Invalid video frame rate in {path}")
    fps = float(video.get("fps") or 30.0)
    if width <= 0 or height <= 0 or not np.isfinite(fps) or fps <= 0:
        raise RenderError(f"Invalid video dimensions or frame rate in {path}")
    return width, height, fps


def _video_size(path: Path) -> tuple[int, int, float]:
    return _video_size_from_stream(_select_video(probe_media(path, video_details=True), path), path)


def _has_audio(path: Path) -> bool:
    info = ffprobe_json(path)
    return any(stream.get("codec_type") == "audio" for stream in info.get("streams") or [])


def _read_frame(pipe: BinaryIO, size: int) -> bytes | None:
    """Read one whole raw RGB frame; only an empty read at a boundary is EOF."""
    first = pipe.read(size)
    if not first:
        return None
    if len(first) == size:
        return first
    chunks = bytearray(first)
    while len(chunks) < size:
        chunk = pipe.read(size - len(chunks))
        if not chunk:
            raise RenderError(f"Truncated raw video frame ({len(chunks)}/{size} bytes)")
        chunks.extend(chunk)
    return bytes(chunks)


def _log_tail(log: BinaryIO, limit: int = 16384) -> str:
    """Return bounded diagnostics after a child exits, without a stderr pipe."""
    try:
        end = log.seek(0, 2)
        log.seek(max(0, end - limit))
        return log.read(limit).decode("utf-8", "replace").strip()
    except OSError:
        return ""


def _abort_children(*processes: subprocess.Popen[bytes] | None) -> int:
    """Stop and reap every started child, even if its peer failed to spawn."""
    children = [proc for proc in processes if proc is not None]
    # Stop both children before closing a buffered writer; flushing pending
    # bytes to a child that ignores termination could otherwise block cleanup.
    for proc in children:
        with suppress(OSError):
            if proc.poll() is None:
                proc.terminate()
    unreaped = 0
    for proc in children:
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            with suppress(OSError):
                proc.kill()
            try:
                proc.wait(timeout=5)
            except (OSError, subprocess.TimeoutExpired):
                unreaped += 1
        except OSError:
            unreaped += 1
        for pipe in (proc.stdin, proc.stdout, proc.stderr):
            with suppress(OSError, ValueError):
                if pipe is proc.stdin and proc.poll() is None:
                    # In the exceptional unreaped case, do not flush a
                    # BufferedWriter into a potentially live blocked process.
                    _close_pipe(getattr(pipe, "raw", None))
                _close_pipe(pipe)
    return unreaped


def _write_rgb_frame(pipe: BinaryIO, rgb: np.ndarray, width: int, height: int) -> None:
    if rgb.shape != (height, width, 3) or rgb.dtype != np.uint8:
        raise RenderError("Look/weather output is not one RGB24 frame")
    if pipe.write(rgb.tobytes()) != width * height * 3:
        raise RenderError("Incomplete write to look/weather encoder")


def _recover_failed_media(
    exc: BaseException, description: str, *processes: subprocess.Popen[bytes] | None,
) -> None:
    unreaped = _abort_children(*processes)
    failure = RenderError(f"{description}: {exc}") if isinstance(exc, (OSError, ValueError)) else exc
    if unreaped:
        failure.add_note(f"Could not confirm exit of {unreaped} media child process(es)")
    if failure is not exc:
        raise failure from exc


def _process_video_into(
    source: Path,
    dest_path: Path,
    *,
    look: str | None,
    weather: WeatherSpec | None,
    preview: bool,
    seed: int = 17,
) -> Path:
    """Single raw-frame path. Caller owns the isolated destination stage."""
    # Finish all metadata queries before either streaming process starts.
    report = probe_media(source, video_details=True)
    video = _select_video(report, source)
    index = video.get("index")
    if not isinstance(index, int) or index < 0:
        raise RenderError(f"Missing video stream index in {source}")
    if video.get("display_transform"):
        raise RenderError(
            f"Unsupported video display transform in {source}; "
            "normalize orientation into the pixels before applying a video look"
        )
    width, height, fps = _video_size_from_stream(video, source)
    # Keep fractional input timestamps (e.g. 30000/1001) across the raw RGB pipe.
    rate = video.get("frame_rate")
    encoder_rate = rate if rate and "/" in rate else f"{fps:.4f}"
    duration = report.get("duration")
    if duration is None:
        duration = next(
            (stream["duration"] for stream in report["streams"] if stream.get("duration") is not None),
            None,
        )
    if duration is None or not np.isfinite(duration) or duration <= 0:
        raise ProbeError(f"Could not determine a positive duration for {source}")
    has_audio = any(stream.get("codec_type") == "audio" for stream in report["streams"])
    frame_bytes = width * height * 3
    ffmpeg = which_ffmpeg()

    decode_args = [
        ffmpeg,
        "-hide_banner",
        "-loglevel",
        "error",
        # The selected stream and raster must match the metadata used to
        # split the headerless rawvideo pipe into frames.
        "-noautorotate",
        "-i",
        str(source),
        "-map",
        f"0:{index}",
        "-s",
        f"{width}x{height}",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-",
    ]
    encode_args = [
        ffmpeg,
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-s",
        f"{width}x{height}",
        "-r",
        encoder_rate,
        "-i",
        "-",
    ]
    if has_audio:
        encode_args.extend(["-i", str(source), "-map", "0:v", "-map", "1:a", "-c:a", "copy"])
    encode_args.extend(
        [
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast" if preview else "medium",
            "-crf",
            "28" if preview else "18",
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            str(dest_path),
        ]
    )

    # Redirect diagnostics to files owned by the stage so verbose errors
    # cannot fill an unread stderr pipe while video is streaming.
    decoder: subprocess.Popen[bytes] | None = None
    encoder: subprocess.Popen[bytes] | None = None
    frame_index = 0
    with (
        tempfile.TemporaryFile(mode="w+b", dir=dest_path.parent) as decoder_log,
        tempfile.TemporaryFile(mode="w+b", dir=dest_path.parent) as encoder_log,
    ):
        try:
            decoder = subprocess.Popen(decode_args, stdout=subprocess.PIPE, stderr=decoder_log)
            encoder = subprocess.Popen(encode_args, stdin=subprocess.PIPE, stderr=encoder_log)
            if decoder.stdout is None or encoder.stdin is None:
                raise RenderError("Could not open look/weather frame pipes")

            while True:
                buf = _read_frame(decoder.stdout, frame_bytes)
                if buf is None:
                    break
                rgb = np.frombuffer(buf, dtype=np.uint8).reshape((height, width, 3)).copy()
                time = frame_index / max(fps, 1e-3)
                processed = process_frame(
                    rgb,
                    look=look,
                    weather=weather,
                    look_ctx=LookContext(frame_index=frame_index, time=time, seed=seed, preview=preview),
                    weather_ctx=WeatherContext(
                        frame_index=frame_index,
                        time=time,
                        duration=duration,
                        seed=seed + 11,
                    ),
                )
                _write_rgb_frame(encoder.stdin, processed, width, height)
                frame_index += 1

            # Normal EOF: close the frame pipes, allow both children to finish,
            # and require successful exits even if some frames were processed.
            _close_pipe(encoder.stdin)
            _close_pipe(decoder.stdout)
            decoder_status = decoder.wait()
            encoder_status = encoder.wait()
            if decoder_status != 0:
                detail = _log_tail(decoder_log)
                raise RenderError(f"Look/weather decoder failed (exit {decoder_status}): {detail}")
            if encoder_status != 0:
                detail = _log_tail(encoder_log)
                raise RenderError(f"Look/weather encoder failed (exit {encoder_status}): {detail}")
            if frame_index == 0:
                raise RenderError(f"Look/weather pass produced no frames for {source}")
            require_output(dest_path)
        except BaseException as exc:
            _recover_failed_media(exc, "Look/weather frame processing failed", decoder, encoder)
            raise
    return dest_path


def process_video(
    src: str | Path,
    dest: str | Path,
    *,
    look: str | None = None,
    weather: WeatherSpec | None = None,
    preview: bool = False,
    seed: int = 17,
) -> Path:
    source, dest_path = Path(src), Path(dest)
    # Direct video looks use the same destination protection as timeline
    # rendering, while compose can call the core inside its existing stage.
    with staged_delivery(dest_path, [source]) as (_, final_stage):
        _process_video_into(
            source, final_stage, look=look, weather=weather, preview=preview, seed=seed
        )
    return dest_path


def process_image_sequence(
    frames: list[Path],
    dest: str | Path,
    *,
    fps: float | str | Fraction = 24.0,
    look: str | None = None,
    weather: WeatherSpec | None = None,
    preview: bool = False,
    seed: int = 17,
) -> Path:
    if not frames:
        raise RenderError("Image sequence is empty")
    try:
        rate = sequence_rate(fps)
    except ValueError as exc:
        raise RenderError(str(exc)) from exc
    sources, dest_path = [Path(frame) for frame in frames], Path(dest)
    check_output_target(dest_path, sources)
    first = load_rgb(sources[0])
    height, width = first.shape[:2]
    width, height = _even(width), _even(height)
    if width <= 0 or height <= 0:
        raise RenderError("Image sequence requires a first frame at least 2 by 2 pixels")
    ffmpeg = which_ffmpeg()
    duration = float(len(sources) / rate)

    with staged_delivery(dest_path, sources) as (work_dir, final_stage):
        encoder: subprocess.Popen[bytes] | None = None
        with tempfile.TemporaryFile(mode="w+b", dir=work_dir) as encoder_log:
            try:
                encoder = subprocess.Popen(
                    [
                        ffmpeg,
                        "-y",
                        "-hide_banner",
                        "-loglevel",
                        "error",
                        "-f",
                        "rawvideo",
                        "-pix_fmt",
                        "rgb24",
                        "-s",
                        f"{width}x{height}",
                        "-r",
                        str(rate),
                        "-i",
                        "-",
                        "-c:v",
                        "libx264",
                        "-preset",
                        "ultrafast" if preview else "medium",
                        "-crf",
                        "20",
                        "-pix_fmt",
                        "yuv420p",
                        str(final_stage),
                    ],
                    stdin=subprocess.PIPE,
                    stderr=encoder_log,
                )
                if encoder.stdin is None:
                    raise RenderError("Could not open image-sequence encoder pipe")
                for index, frame_path in enumerate(sources):
                    rgb = first if index == 0 else load_rgb(frame_path)
                    if index == 0:
                        del first
                    if rgb.shape[1] != width or rgb.shape[0] != height:
                        rgb = np.asarray(
                            Image.fromarray(rgb).resize((width, height), Image.Resampling.BICUBIC),
                            dtype=np.uint8,
                        )
                    time = float(index / rate)
                    processed = process_frame(
                        rgb,
                        look=look,
                        weather=weather,
                        look_ctx=LookContext(frame_index=index, time=time, seed=seed, preview=preview),
                        weather_ctx=WeatherContext(
                            frame_index=index, time=time, duration=duration, seed=seed + 11,
                        ),
                    )
                    _write_rgb_frame(encoder.stdin, processed, width, height)
                _close_pipe(encoder.stdin)
                status = encoder.wait()
                if status != 0:
                    raise RenderError(f"Image-sequence encode failed (exit {status}): {_log_tail(encoder_log)}")
            except BaseException as exc:
                _recover_failed_media(exc, "Image-sequence processing failed", encoder)
                raise

        # This API delivers one file, not an image pattern or playlist and
        # its segments. Never publish a lone manifest from a private stage.
        if any(path != final_stage for path in work_dir.iterdir()):
            raise RenderError("Image-sequence look requires a single-file output format")
    return dest_path


def render_contact_sheet(
    src: str | Path,
    dest: str | Path,
    *,
    weather: WeatherSpec | None = None,
    tile_width: int = 240,
) -> Path:
    source, dest_path = Path(src), Path(dest)
    check_output_target(dest_path, [source])
    rgb = load_rgb(source)
    height, width = rgb.shape[:2]
    scale = tile_width / max(width, 1)
    tile_height = max(16, int(round(height * scale)))
    thumb = np.asarray(
        Image.fromarray(rgb).resize((tile_width, tile_height), Image.Resampling.BICUBIC),
        dtype=np.uint8,
    )
    labels = ["source", *LOOK_NAMES]
    tiles: list[Image.Image] = [Image.fromarray(thumb)]
    for name in LOOK_NAMES:
        processed = apply_look(thumb, name, LookContext(preview=True))
        if weather is not None:
            processed = apply_weather(
                processed,
                rain=weather.rain_amount,
                wind_angle=weather.wind_angle,
                wind_strength=weather.wind_strength,
                wetness=weather.wetness,
                ctx=WeatherContext(),
            )
        tiles.append(Image.fromarray(processed))

    cols = 4
    rows = (len(tiles) + cols - 1) // cols
    label_h = 22
    sheet = Image.new("RGB", (cols * tile_width, rows * (tile_height + label_h)), (18, 18, 20))
    draw = ImageDraw.Draw(sheet)
    font = ImageFont.load_default()
    for index, tile in enumerate(tiles):
        row, col = divmod(index, cols)
        x = col * tile_width
        y = row * (tile_height + label_h)
        sheet.paste(tile, (x, y))
        draw.text((x + 6, y + tile_height + 4), labels[index], fill=(236, 230, 214), font=font)
    with staged_delivery(dest_path, [source]) as (_, final_stage):
        sheet.save(final_stage)
    return dest_path


def burn_text_overlays(
    src: Path,
    dest: Path,
    *,
    titles_ass: Path | None,
    subtitles_ass: Path | None,
    fontsdir: Path | None,
) -> Path:
    filters: list[str] = []
    from framekit.ffmpeg import quote_filter_path

    if titles_ass is not None:
        opt = f"ass=filename={quote_filter_path(titles_ass)}"
        if fontsdir is not None:
            opt += f":fontsdir={quote_filter_path(fontsdir)}"
        filters.append(opt)
    if subtitles_ass is not None:
        opt = f"ass=filename={quote_filter_path(subtitles_ass)}"
        if fontsdir is not None:
            opt += f":fontsdir={quote_filter_path(fontsdir)}"
        filters.append(opt)
    if not filters:
        # With nothing to burn, preserve the existing video bytes and avoid a
        # whole-file allocation. Same-file aliases already contain those bytes.
        try:
            if not src.is_file():
                raise RenderError(f"Render copy source must be a regular file: {src}")
            if dest.exists() and src.samefile(dest):
                return dest
            with staged_delivery(dest, [src]) as (_, final_stage):
                with src.open("rb") as reader, final_stage.open("wb") as writer:
                    shutil.copyfileobj(reader, writer, length=1024 * 1024)
        except OSError as exc:
            raise RenderError(f"Could not copy render to {dest}") from exc
        return dest
    args = [
        which_ffmpeg(),
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(src),
        "-vf",
        ",".join(filters),
        "-c:v",
        "libx264",
        "-preset",
        "medium",
        "-crf",
        "18",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "copy",
        "-movflags",
        "+faststart",
        str(dest),
    ]
    run_command(args)
    return dest


def needs_post(look: str | None, weather: WeatherSpec | None) -> bool:
    if normalize_look(look):
        return True
    if weather is not None and weather_active(weather.rain_amount, weather.wetness):
        return True
    return False
