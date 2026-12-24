"""CPU image operators used by the art-history look engine."""

from __future__ import annotations

import numpy as np


def as_float(image: np.ndarray) -> np.ndarray:
    if image.dtype == np.uint8:
        return image.astype(np.float32) / 255.0
    return image.astype(np.float32)


def as_u8(image: np.ndarray) -> np.ndarray:
    return np.clip(np.rint(image * 255.0), 0, 255).astype(np.uint8)


def luminance(rgb: np.ndarray) -> np.ndarray:
    return rgb[..., 0] * 0.2126 + rgb[..., 1] * 0.7152 + rgb[..., 2] * 0.0722


def _blur_axis(image: np.ndarray, radius: int, axis: int) -> np.ndarray:
    """Compute edge-padded sliding means in bounded strips.

    Float64 prefixes avoid loss of local detail from subtracting large float32
    summed-area values; each strip bounds temporary prefix memory.
    """
    moved = np.moveaxis(image, axis, 0)
    out = np.empty(moved.shape, dtype=np.float32)
    kernel = 2 * radius + 1
    for start in range(0, moved.shape[1], 128):
        stop = min(start + 128, moved.shape[1])
        strip = moved[:, start:stop]
        pad = [(radius, radius)] + [(0, 0)] * (strip.ndim - 1)
        padded = np.pad(strip, pad, mode="edge")
        prefix = np.empty((padded.shape[0] + 1, *padded.shape[1:]), dtype=np.float64)
        prefix[0] = 0.0
        np.cumsum(padded, axis=0, dtype=np.float64, out=prefix[1:])
        values = prefix[kernel:] - prefix[:-kernel]
        values /= kernel
        out[:, start:stop] = values
    return np.moveaxis(out, 0, axis)


def box_blur(image: np.ndarray, radius: int) -> np.ndarray:
    if radius <= 0:
        return image
    horizontal = _blur_axis(image.astype(np.float32, copy=False), radius, axis=1)
    return _blur_axis(horizontal, radius, axis=0)


def sobel(gray: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    kx = np.array([[-1, 0, 1], [-2, 0, 2], [-1, 0, 1]], dtype=np.float32)
    ky = np.array([[-1, -2, -1], [0, 0, 0], [1, 2, 1]], dtype=np.float32)
    padded = np.pad(gray, 1, mode="edge")
    gx = (
        kx[0, 0] * padded[:-2, :-2]
        + kx[0, 1] * padded[:-2, 1:-1]
        + kx[0, 2] * padded[:-2, 2:]
        + kx[1, 0] * padded[1:-1, :-2]
        + kx[1, 1] * padded[1:-1, 1:-1]
        + kx[1, 2] * padded[1:-1, 2:]
        + kx[2, 0] * padded[2:, :-2]
        + kx[2, 1] * padded[2:, 1:-1]
        + kx[2, 2] * padded[2:, 2:]
    )
    gy = (
        ky[0, 0] * padded[:-2, :-2]
        + ky[0, 1] * padded[:-2, 1:-1]
        + ky[0, 2] * padded[:-2, 2:]
        + ky[1, 0] * padded[1:-1, :-2]
        + ky[1, 1] * padded[1:-1, 1:-1]
        + ky[1, 2] * padded[1:-1, 2:]
        + ky[2, 0] * padded[2:, :-2]
        + ky[2, 1] * padded[2:, 1:-1]
        + ky[2, 2] * padded[2:, 2:]
    )
    mag = np.sqrt(gx * gx + gy * gy)
    return gx, gy, mag


def _integral(image: np.ndarray) -> np.ndarray:
    padded = np.pad(image, ((1, 0), (1, 0)) + (((0, 0),) if image.ndim == 3 else ()), mode="constant")
    return np.cumsum(np.cumsum(padded, axis=0), axis=1)


def _window_sum(integral: np.ndarray, radius: int) -> np.ndarray:
    height = integral.shape[0] - 1
    width = integral.shape[1] - 1
    y0 = np.clip(np.arange(height) - radius, 0, height)
    y1 = np.clip(np.arange(height) + radius + 1, 0, height)
    x0 = np.clip(np.arange(width) - radius, 0, width)
    x1 = np.clip(np.arange(width) + radius + 1, 0, width)
    # Broadcast rectangle sums from the integral image.
    top_left = integral[y0[:, None], x0[None, :]]
    top_right = integral[y0[:, None], x1[None, :]]
    bot_left = integral[y1[:, None], x0[None, :]]
    bot_right = integral[y1[:, None], x1[None, :]]
    if integral.ndim == 3:
        top_left = top_left[..., :]
    return bot_right - bot_left - top_right + top_left


def kuwahara(rgb: np.ndarray, radius: int = 3) -> np.ndarray:
    """Painterly edge-preserving smoothing via a four-quadrant Kuwahara filter."""
    if radius < 1:
        return rgb
    image = as_float(rgb)
    gray = luminance(image)
    # Use luminance variance to pick a quadrant, then take that quadrant mean of RGB.
    variants = []
    offsets = ((-radius, -radius), (-radius, 0), (0, -radius), (0, 0))
    padded_g = np.pad(gray, radius, mode="edge")
    padded_c = np.pad(image, ((radius, radius), (radius, radius), (0, 0)), mode="edge")
    height, width = gray.shape
    for oy, ox in offsets:
        g_win = padded_g[radius + oy : radius + oy + height, radius + ox : radius + ox + width]
        # Approximate quadrant stats with a box blur of the shifted field.
        mean = box_blur(g_win, max(1, radius // 2))
        mean_sq = box_blur(g_win * g_win, max(1, radius // 2))
        var = np.maximum(mean_sq - mean * mean, 0.0)
        color = box_blur(
            padded_c[radius + oy : radius + oy + height, radius + ox : radius + ox + width],
            max(1, radius // 2),
        )
        variants.append((var, color))
    stacked_var = np.stack([item[0] for item in variants], axis=0)
    stacked_col = np.stack([item[1] for item in variants], axis=0)
    choice = np.argmin(stacked_var, axis=0)
    picked = np.take_along_axis(stacked_col, choice[None, ..., None], axis=0)[0]
    return as_u8(picked) if rgb.dtype == np.uint8 else picked


def quantize_palette(rgb: np.ndarray, palette: np.ndarray) -> np.ndarray:
    pixels = rgb.reshape(-1, 3).astype(np.int16)
    colors = palette.astype(np.int16)
    # Chunk to keep memory bounded on large frames.
    out = np.empty_like(pixels, dtype=np.uint8)
    step = 65536
    for start in range(0, pixels.shape[0], step):
        chunk = pixels[start : start + step]
        # Promote the bounded chunk before squaring: 255 ** 2 does not fit int16.
        # RGB's maximum squared distance (3 * 255 ** 2) fits int32.
        delta = chunk[:, None, :].astype(np.int32) - colors[None, :, :]
        np.square(delta, out=delta)
        dist = np.sum(delta, axis=2, dtype=np.int32)
        out[start : start + step] = palette[np.argmin(dist, axis=1)]
    return out.reshape(rgb.shape)


def adjust_saturation(rgb: np.ndarray, amount: float) -> np.ndarray:
    image = as_float(rgb)
    gray = luminance(image)[..., None]
    mixed = gray + (image - gray) * amount
    return as_u8(mixed)


def s_curve(rgb: np.ndarray, contrast: float = 1.12, lift: float = 0.0) -> np.ndarray:
    image = as_float(rgb)
    curved = 0.5 + (image - 0.5) * contrast + lift
    return as_u8(np.clip(curved, 0.0, 1.0))


def multiply_texture(rgb: np.ndarray, texture: np.ndarray, amount: float) -> np.ndarray:
    image = as_float(rgb)
    tex = texture.astype(np.float32)
    if tex.ndim == 2:
        tex = tex[..., None]
    modulated = image * (1.0 - amount + amount * tex)
    return as_u8(np.clip(modulated, 0.0, 1.0))


def overlay_dark_lines(rgb: np.ndarray, edges: np.ndarray, color: tuple[int, int, int], strength: float) -> np.ndarray:
    image = as_float(rgb)
    mask = np.clip(edges * strength, 0.0, 1.0)[..., None]
    ink = np.array(color, dtype=np.float32) / 255.0
    mixed = image * (1.0 - mask) + ink * mask
    return as_u8(mixed)


def value_noise(height: int, width: int, scale: int, rng: np.random.Generator) -> np.ndarray:
    grid_h = max(2, height // max(1, scale) + 2)
    grid_w = max(2, width // max(1, scale) + 2)
    grid = rng.random((grid_h, grid_w), dtype=np.float32)
    ys = np.linspace(0, grid_h - 1, height, dtype=np.float32)
    xs = np.linspace(0, grid_w - 1, width, dtype=np.float32)
    y0 = np.floor(ys).astype(np.int32)
    x0 = np.floor(xs).astype(np.int32)
    y1 = np.clip(y0 + 1, 0, grid_h - 1)
    x1 = np.clip(x0 + 1, 0, grid_w - 1)
    wy = (ys - y0)[:, None]
    wx = (xs - x0)[None, :]
    n00 = grid[y0[:, None], x0[None, :]]
    n01 = grid[y0[:, None], x1[None, :]]
    n10 = grid[y1[:, None], x0[None, :]]
    n11 = grid[y1[:, None], x1[None, :]]
    return (n00 * (1 - wx) + n01 * wx) * (1 - wy) + (n10 * (1 - wx) + n11 * wx) * wy


def paper_texture(height: int, width: int, *, kind: str, seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    base = 0.92 + 0.08 * value_noise(height, width, 18, rng)
    fine = 0.96 + 0.04 * rng.random((height, width), dtype=np.float32)
    texture = base * fine
    if kind == "laid":
        lines = 0.97 + 0.03 * np.sin(np.arange(height, dtype=np.float32) * 0.55)[:, None]
        texture *= lines
    elif kind == "linen":
        weave_y = 0.96 + 0.04 * np.sin(np.arange(height, dtype=np.float32) * 0.9)[:, None]
        weave_x = 0.96 + 0.04 * np.sin(np.arange(width, dtype=np.float32) * 0.9)[None, :]
        texture *= weave_y * weave_x
    elif kind == "washi":
        fibers = 0.94 + 0.06 * value_noise(height, width, 7, rng)
        texture *= fibers
    elif kind == "coldpress":
        texture *= 0.93 + 0.07 * value_noise(height, width, 5, rng)
    elif kind == "plaster":
        texture *= 0.94 + 0.06 * value_noise(height, width, 11, rng)
    return np.clip(texture, 0.75, 1.05)


def hatch_mask(gray: np.ndarray, gx: np.ndarray, gy: np.ndarray, *, spacing: int, layers: int) -> np.ndarray:
    height, width = gray.shape
    yy, xx = np.mgrid[0:height, 0:width]
    angle = np.arctan2(gy, gx)
    darkness = 1.0 - gray
    mask = np.zeros((height, width), dtype=np.float32)
    for layer in range(layers):
        theta = angle + layer * (np.pi / 3.0)
        proj = xx * np.cos(theta) + yy * np.sin(theta)
        stripe = (np.mod(proj, spacing) < 1.15).astype(np.float32)
        threshold = 0.22 + layer * 0.18
        mask = np.maximum(mask, stripe * (darkness > threshold).astype(np.float32))
    return np.clip(mask, 0.0, 1.0)


def filmic_curve(rgb: np.ndarray) -> np.ndarray:
    image = as_float(rgb)
    # Mild Hable-like shoulder without crushing midtones.
    x = image * 1.05
    mapped = (x * (2.51 * x + 0.03)) / (x * (2.43 * x + 0.59) + 0.14)
    return as_u8(np.clip(mapped, 0.0, 1.0))
