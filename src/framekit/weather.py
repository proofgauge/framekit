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


def apply_wetness(rgb: np.ndarray, wetness: float) -> np.ndarray:
    """Darken albedo, raise contrast, and add a restrained specular lift."""
    amount = float(np.clip(wetness, 0.0, 1.0))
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
    intensity = float(np.clip(rain, 0.0, 1.0))
    layer = np.zeros((height, width), dtype=np.float32)
    if intensity <= 1e-4:
        return layer
    rng = np.random.default_rng(ctx.seed + ctx.frame_index * 17)
    count = int(40 + intensity * (180 if min(height, width) < 400 else 420))
    angle = np.deg2rad(wind_angle)
    # 0 deg falls straight down; positive wind leans to the right.
    dx = float(np.sin(angle) * (0.35 + 0.65 * wind_strength))
    dy = float(np.cos(angle))
    length = 8.0 + 18.0 * intensity + 10.0 * wind_strength
    drift = ctx.time * (40.0 + 80.0 * wind_strength)
    for _ in range(count):
        x = float(rng.uniform(-20, width + 20) + dx * drift)
        y = float((rng.uniform(-30, height + 30) + dy * drift * 1.6) % (height + 40) - 20)
        alpha = float(0.18 + 0.45 * intensity * rng.uniform(0.6, 1.0))
        _draw_streak(layer, x, y, dx, dy, length * rng.uniform(0.7, 1.2), alpha)
    return layer


def apply_rain(
    rgb: np.ndarray,
    *,
    rain: float,
    wind_angle: float,
    wind_strength: float,
    ctx: WeatherContext,
) -> np.ndarray:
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
    rain_amount = float(np.clip(rain, 0.0, 1.0))
    wet = float(np.clip(wetness, 0.0, 1.0))
    if rain_amount > 0 and wet <= 1e-4:
        wet = rain_amount * 0.45
    if rain_amount > 0:
        # Progressive soak: the plate gets wetter as rain continues.
        progress = 0.55 + 0.45 * min(1.0, ctx.time / max(ctx.duration, 1e-3))
        wet = min(1.0, wet * progress + rain_amount * 0.15 * progress)
    out = apply_wetness(rgb, wet)
    out = apply_rain(
        out,
        rain=rain_amount,
        wind_angle=wind_angle,
        wind_strength=float(np.clip(wind_strength, 0.0, 1.0)),
        ctx=ctx,
    )
    return out


def weather_active(rain: float, wetness: float) -> bool:
    return rain > 1e-4 or wetness > 1e-4
