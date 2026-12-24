"""Atmospheric weather pass: wind-angled rain and progressive wetness."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from framekit.looks.ops import as_float, as_u8, luminance


@dataclass(frozen=True)
class WeatherContext:
    frame_index: int = 0
    time: float = 0.0
    duration: float = 1.0
    seed: int = 23


def _finite_weather_value(name: str, value: float) -> float:
    number = float(value)
    if not np.isfinite(number):
        raise ValueError(f"Weather {name} must be finite")
    return number


def apply_wetness(rgb: np.ndarray, wetness: float) -> np.ndarray:
    """Darken albedo, raise contrast, and add a restrained specular lift."""
    amount = float(np.clip(_finite_weather_value("wetness", wetness), 0.0, 1.0))
    if amount <= 1e-4:
        return rgb
    image = as_float(rgb)
    # Wet surfaces absorb light and look denser.
    image = image * (1.0 - 0.16 * amount)
    mean = image.mean(axis=(0, 1), keepdims=True)
    image = mean + (image - mean) * (1.0 + 0.28 * amount)
    luma = luminance(np.clip(image, 0, 1))
    spec = np.clip((luma - 0.62) / 0.38, 0.0, 1.0) ** 2
    image = image + spec[..., None] * (0.22 * amount)
    # Slight cool saturation typical of rain-soaked footage.
    gray = luminance(np.clip(image, 0, 1))[..., None]
    image = gray + (image - gray) * (1.0 + 0.08 * amount)
    return as_u8(np.clip(image, 0.0, 1.0))


def _draw_streak(
    canvas: np.ndarray,
    x: float,
    y: float,
    dx: float,
    dy: float,
    length: float,
    alpha: float,
) -> None:
    height, width = canvas.shape[:2]
    steps = max(2, int(length))
    for step in range(steps):
        t = step / (steps - 1)
        px = int(round(x + dx * length * t))
        py = int(round(y + dy * length * t))
        if 0 <= px < width and 0 <= py < height:
            fade = alpha * (0.35 + 0.65 * (1.0 - t))
            canvas[py, px] = min(1.0, canvas[py, px] + fade)
            if px + 1 < width:
                canvas[py, px + 1] = min(1.0, canvas[py, px + 1] + fade * 0.35)


def rain_layer(
    height: int,
    width: int,
    *,
    rain: float,
    wind_angle: float,
    wind_strength: float,
    ctx: WeatherContext,
) -> np.ndarray:
    intensity = float(np.clip(_finite_weather_value("rain", rain), 0.0, 1.0))
    layer = np.zeros((height, width), dtype=np.float32)
    if intensity <= 1e-4:
        return layer
    # Rebuild the same small particle table on every call. A particle's identity,
    # initial position and appearance depend on the seed, never the frame number.
    # This permits random-access rendering and the same time at a different FPS.
    time = _finite_weather_value("time", ctx.time)
    strength = float(np.clip(_finite_weather_value("wind_strength", wind_strength), 0.0, 1.0))
    rng = np.random.default_rng(ctx.seed)
    count = int(40 + intensity * (180 if min(height, width) < 400 else 420))
    particles = rng.random((count, 5))
    angle = np.deg2rad(_finite_weather_value("wind_angle", wind_angle))
    # Retain the existing lean controls, with movement aligned to the streak.
    dx = float(np.sin(angle) * (0.35 + 0.65 * strength))
    dy = float(np.cos(angle))
    length = 8.0 + 18.0 * intensity + 10.0 * strength
    lengths = length * (0.7 + 0.5 * particles[:, 3])
    alpha = 0.18 + 0.45 * intensity * (0.6 + 0.4 * particles[:, 2])
    speeds = (64.0 + 128.0 * strength) * (0.75 + 0.5 * particles[:, 4])

    # Wrap on both axes in a domain padded beyond the longest possible streak.
    # A streak leaves the visible canvas completely before its identity wraps
    # to the opposite outer margin. This prevents edge pops and gradual loss of
    # the entire rain field as horizontal drift accumulates on a long timeline.
    margin = int(np.ceil(1.2 * length)) + 3
    span_x = width + 2 * margin
    span_y = height + 2 * margin
    xs = np.remainder(particles[:, 0] * span_x + dx * speeds * time, span_x) - margin
    ys = np.remainder(particles[:, 1] * span_y + dy * speeds * time, span_y) - margin
    for x, y, streak_length, opacity in zip(xs, ys, lengths, alpha, strict=True):
        _draw_streak(layer, float(x), float(y), dx, dy, float(streak_length), float(opacity))
    return layer


def apply_rain(
    rgb: np.ndarray,
    *,
    rain: float,
    wind_angle: float,
    wind_strength: float,
    ctx: WeatherContext,
) -> np.ndarray:
    rain = _finite_weather_value("rain", rain)
    if rain <= 1e-4:
        return rgb
    layer = rain_layer(
        rgb.shape[0],
        rgb.shape[1],
        rain=rain,
        wind_angle=wind_angle,
        wind_strength=wind_strength,
        ctx=ctx,
    )
    image = as_float(rgb)
    streak = layer[..., None] * np.array([0.78, 0.84, 0.92], dtype=np.float32)
    mixed = np.clip(image + streak * 0.85, 0.0, 1.0)
    return as_u8(mixed)


def apply_weather(
    rgb: np.ndarray,
    *,
    rain: float = 0.0,
    wind_angle: float = 14.0,
    wind_strength: float = 0.35,
    wetness: float = 0.0,
    ctx: WeatherContext | None = None,
) -> np.ndarray:
    ctx = ctx or WeatherContext()
    rain_amount = float(np.clip(_finite_weather_value("rain", rain), 0.0, 1.0))
    wet = float(np.clip(_finite_weather_value("wetness", wetness), 0.0, 1.0))
    if rain_amount > 0 and wet <= 1e-4:
        wet = rain_amount * 0.45
    if rain_amount > 0:
        # Progressive soak: the plate gets wetter as rain continues.
        time = _finite_weather_value("time", ctx.time)
        duration = _finite_weather_value("duration", ctx.duration)
        progress = 0.55 + 0.45 * min(1.0, time / max(duration, 1e-3))
        wet = min(1.0, wet * progress + rain_amount * 0.15 * progress)
    out = apply_wetness(rgb, wet)
    out = apply_rain(
        out,
        rain=rain_amount,
        wind_angle=wind_angle,
        wind_strength=wind_strength,
        ctx=ctx,
    )
    return out


def weather_active(rain: float, wetness: float) -> bool:
    rain = _finite_weather_value("rain", rain)
    wetness = _finite_weather_value("wetness", wetness)
    return rain > 1e-4 or wetness > 1e-4
