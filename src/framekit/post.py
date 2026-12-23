"""CPU post pipeline: decode frames, apply look/weather, re-encode."""

from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from framekit.errors import RenderError
from framekit.ffmpeg import ffprobe_json, probe_duration, run_command, which_ffmpeg
from framekit.looks.engine import LOOK_NAMES, LookContext, apply_look, normalize_look
from framekit.models import WeatherSpec
from framekit.probe import probe_media
from framekit.weather import WeatherContext, apply_weather, weather_active


def _even(value: int) -> int:
    return value if value % 2 == 0 else value - 1


def _close_pipe(pipe: object | None) -> None:
    if pipe is None:
        return
    close = getattr(pipe, "close", None)
    if callable(close):
        close()


def _finish_process(proc: subprocess.Popen[bytes]) -> None:
    _close_pipe(proc.stdin)
    _close_pipe(proc.stdout)
    _close_pipe(proc.stderr)
    proc.wait()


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
    rgb = load_rgb(src)
    out = process_frame(
        rgb,
        look=look,
        weather=weather,
        look_ctx=LookContext(preview=preview),
        weather_ctx=WeatherContext(),
    )
    dest_path = Path(dest)
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    save_rgb(dest_path, out)
    return dest_path


def _video_size(path: Path) -> tuple[int, int, float]:
    report = probe_media(path)
    video = next((stream for stream in report["streams"] if stream["codec_type"] == "video"), None)
    if video is None or not video.get("width") or not video.get("height"):
        raise RenderError(f"No video stream in {path}")
    fps = float(video.get("fps") or 30.0)
    return int(video["width"]), int(video["height"]), fps


def _has_audio(path: Path) -> bool:
    info = ffprobe_json(path)
    return any(stream.get("codec_type") == "audio" for stream in info.get("streams") or [])


def process_video(
    src: str | Path,
    dest: str | Path,
    *,
    look: str | None = None,
    weather: WeatherSpec | None = None,
    preview: bool = False,
    seed: int = 17,
) -> Path:
    source = Path(src)
    dest_path = Path(dest)
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    width, height, fps = _video_size(source)
    duration = probe_duration(source)
    frame_bytes = width * height * 3
    ffmpeg = which_ffmpeg()

    decoder = subprocess.Popen(
        [
            ffmpeg,
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(source),
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-",
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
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
        f"{fps:.4f}",
        "-i",
        "-",
    ]
    if _has_audio(source):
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
    encoder = subprocess.Popen(encode_args, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    assert decoder.stdout is not None
    assert encoder.stdin is not None

    frame_index = 0
    try:
        while True:
            buf = decoder.stdout.read(frame_bytes)
            if not buf or len(buf) < frame_bytes:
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
            encoder.stdin.write(processed.tobytes())
            frame_index += 1
    finally:
        # Close encoder stdin first so FFmpeg can finish; reading stderr before
        # that deadlocks because the encoder is still waiting for more frames.
        _close_pipe(encoder.stdin)
        _close_pipe(decoder.stdout)
        decoder_err = decoder.stderr.read() if decoder.stderr else b""
        encoder_err = encoder.stderr.read() if encoder.stderr else b""
        _finish_process(decoder)
        _finish_process(encoder)

    if decoder.returncode not in (0, None) and frame_index == 0:
        err = decoder_err.decode("utf-8", "replace")
        raise RenderError(err or f"Failed to decode {source}")
    if encoder.returncode != 0:
        err = encoder_err.decode("utf-8", "replace")
        raise RenderError(err or "Look/weather encode failed")
    if frame_index == 0 or not dest_path.exists():
        raise RenderError(f"Look/weather pass produced no frames for {source}")
    return dest_path


def process_image_sequence(
    frames: list[Path],
    dest: str | Path,
    *,
    fps: float = 24.0,
    look: str | None = None,
    weather: WeatherSpec | None = None,
    preview: bool = False,
    seed: int = 17,
) -> Path:
    if not frames:
        raise RenderError("Image sequence is empty")
    first = load_rgb(frames[0])
    height, width = first.shape[:2]
    width, height = _even(width), _even(height)
    dest_path = Path(dest)
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg = which_ffmpeg()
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
            f"{fps:.4f}",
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
            str(dest_path),
        ],
        stdin=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    assert encoder.stdin is not None
    duration = len(frames) / max(fps, 1e-3)
    try:
        for index, frame_path in enumerate(frames):
            rgb = load_rgb(frame_path)
            if rgb.shape[1] != width or rgb.shape[0] != height:
                rgb = np.asarray(
                    Image.fromarray(rgb).resize((width, height), Image.Resampling.BICUBIC),
                    dtype=np.uint8,
                )
            time = index / max(fps, 1e-3)
            processed = process_frame(
                rgb,
                look=look,
                weather=weather,
                look_ctx=LookContext(frame_index=index, time=time, seed=seed, preview=preview),
                weather_ctx=WeatherContext(frame_index=index, time=time, duration=duration, seed=seed + 11),
            )
            encoder.stdin.write(processed.tobytes())
    finally:
        encoder_err = b""
        _close_pipe(encoder.stdin)
        if encoder.stderr is not None:
            encoder_err = encoder.stderr.read()
        _finish_process(encoder)
    if encoder.returncode != 0:
        err = encoder_err.decode("utf-8", "replace")
        raise RenderError(err or "Image-sequence encode failed")
    return dest_path


def render_contact_sheet(
    src: str | Path,
    dest: str | Path,
    *,
    weather: WeatherSpec | None = None,
    tile_width: int = 240,
) -> Path:
    rgb = load_rgb(src)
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
    dest_path = Path(dest)
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(dest_path)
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
        dest.write_bytes(src.read_bytes())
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
