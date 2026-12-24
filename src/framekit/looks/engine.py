"""Art-history look engine: palette, curve, mark-making, and substrate."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from PIL import Image, ImageFilter

from framekit.errors import FramekitError
from framekit.looks import ops, palettes

LOOK_NAMES = (
    "photoreal",
    "cinema",
    "oil-baroque",
    "church-fresco",
    "church-byzantine",
    "church-stained-glass",
    "church-stained-glass-articulated",
    "renaissance-sanguine",
    "dessin-charcoal",
    "ukiyoe",
    "pointillism",
    "watercolor",
    "illustration",
)

LOOK_ALIASES = {
    "photoreal": "photoreal",
    "cinema": "cinema",
    "cinematic": "cinema",
    "oil-baroque": "oil-baroque",
    "oil_baroque": "oil-baroque",
    "baroque": "oil-baroque",
    "church-fresco": "church-fresco",
    "church_fresco": "church-fresco",
    "fresco": "church-fresco",
    "church-byzantine": "church-byzantine",
    "church_byzantine": "church-byzantine",
    "byzantine": "church-byzantine",
    "church-stained-glass": "church-stained-glass",
    "church_stained_glass": "church-stained-glass",
    "stained-glass": "church-stained-glass",
    "church-stained-glass-articulated": "church-stained-glass-articulated",
    "renaissance-sanguine": "renaissance-sanguine",
    "renaissance_sanguine": "renaissance-sanguine",
    "sanguine": "renaissance-sanguine",
    "dessin-charcoal": "dessin-charcoal",
    "dessin_charcoal": "dessin-charcoal",
    "charcoal": "dessin-charcoal",
    "ukiyoe": "ukiyoe",
    "ukiyo-e": "ukiyoe",
    "pointillism": "pointillism",
    "watercolor": "watercolor",
    "watercolour": "watercolor",
    "illustration": "illustration",
    "cel": "illustration",
}


@dataclass(frozen=True)
class LookContext:
    frame_index: int = 0
    time: float = 0.0
    seed: int = 17
    preview: bool = False


def normalize_look(name: str | None) -> str | None:
    if name is None or name == "" or name == "none":
        return None
    key = name.strip().lower()
    if key not in LOOK_ALIASES:
        known = ", ".join(LOOK_NAMES)
        raise FramekitError(f"Unknown look '{name}'. Choose one of: {known}")
    return LOOK_ALIASES[key]


def list_looks() -> tuple[str, ...]:
    return LOOK_NAMES


def apply_look(rgb: np.ndarray, look: str | None, ctx: LookContext | None = None) -> np.ndarray:
    resolved = normalize_look(look)
    if resolved is None:
        return rgb
    ctx = ctx or LookContext()
    if rgb.ndim != 3 or rgb.shape[2] != 3:
        raise FramekitError("Looks expect an HxWx3 RGB frame")
    handler = _HANDLERS[resolved]
    return handler(rgb, ctx)


def _photoreal(rgb: np.ndarray, ctx: LookContext) -> np.ndarray:
    del ctx
    graded = ops.filmic_curve(rgb)
    return ops.adjust_saturation(graded, 1.02)


def _cinema(rgb: np.ndarray, ctx: LookContext) -> np.ndarray:
    image = ops.as_float(ops.filmic_curve(rgb))
    # Teal shadows, warm highlights, restrained saturation.
    luma = ops.luminance(image)
    shadows = np.clip(1.0 - luma * 1.6, 0.0, 1.0)[..., None]
    highlights = np.clip((luma - 0.55) * 1.8, 0.0, 1.0)[..., None]
    image = image + shadows * np.array([-0.03, 0.01, 0.04], dtype=np.float32)
    image = image + highlights * np.array([0.04, 0.015, -0.03], dtype=np.float32)
    graded = ops.adjust_saturation(ops.as_u8(np.clip(image, 0, 1)), 0.90)
    if not ctx.preview:
        noise = np.random.default_rng(ctx.seed + ctx.frame_index).normal(0, 0.012, graded.shape[:2])
        graded = ops.as_u8(np.clip(ops.as_float(graded) + noise[..., None], 0, 1))
    return ops.s_curve(graded, contrast=1.10)


def _baroque_tone_lut() -> np.ndarray:
    """Smooth the black toe, preserving the previous contrast curve above 0.20."""
    x = np.arange(256, dtype=np.float32) / 255.0
    linear = 0.5 + (x - 0.5) * 1.22
    # At x=.20 both branches have value .134 and slope 1.22. Unlike the
    # former hard clip, the toe is monotonic from zero with a shallow slope.
    toe = 0.12 * x + 2.75 * x * x
    return ops.as_u8(np.where(x < 0.20, toe, linear))


_BAROQUE_TONE = _baroque_tone_lut()


def _oil_baroque(rgb: np.ndarray, ctx: LookContext) -> np.ndarray:
    radius = 2 if ctx.preview else 3
    painted = ops.kuwahara(rgb, radius=radius)
    mapped = ops.quantize_palette(painted, palettes.BAROQUE)
    mixed = ops.as_u8(ops.as_float(painted) * 0.45 + ops.as_float(mapped) * 0.55)
    # Caravaggio chiaroscuro: deepen the ground, keep a warm key.
    image = ops.as_float(mixed)
    luma = ops.luminance(image)
    image = image * (0.55 + 0.55 * luma[..., None])
    image[..., 0] = np.clip(image[..., 0] * 1.06, 0, 1)
    image[..., 2] = np.clip(image[..., 2] * 0.90, 0, 1)
    toned = _BAROQUE_TONE[ops.as_u8(image)]
    texture = ops.paper_texture(*rgb.shape[:2], kind="linen", seed=ctx.seed)
    return ops.multiply_texture(toned, texture, 0.28)


def _church_fresco(rgb: np.ndarray, ctx: LookContext) -> np.ndarray:
    soft = ops.as_u8(ops.box_blur(ops.as_float(rgb), 1 if ctx.preview else 2))
    faded = ops.adjust_saturation(soft, 0.72)
    mapped = ops.quantize_palette(faded, palettes.FRESCO)
    mixed = ops.as_u8(ops.as_float(faded) * 0.40 + ops.as_float(mapped) * 0.60)
    plaster = ops.as_float(mixed) * 0.88 + (palettes.PLASTER.astype(np.float32) / 255.0) * 0.12
    texture = ops.paper_texture(*rgb.shape[:2], kind="plaster", seed=ctx.seed)
    return ops.multiply_texture(ops.as_u8(plaster), texture, 0.32)


def _church_byzantine(rgb: np.ndarray, ctx: LookContext) -> np.ndarray:
    flat = ops.kuwahara(rgb, radius=2 if ctx.preview else 3)
    mapped = ops.quantize_palette(flat, palettes.BYZANTINE)
    image = ops.as_float(mapped)
    luma = ops.luminance(image)
    gold = np.array([0.86, 0.68, 0.28], dtype=np.float32)
    glow = np.clip((luma - 0.45) * 1.4, 0.0, 1.0)[..., None]
    glazed = image * (1.0 - 0.35 * glow) + gold * (0.35 * glow)
    _, _, mag = ops.sobel(luma)
    edges = np.clip(mag * 2.4, 0.0, 1.0)
    inked = ops.overlay_dark_lines(ops.as_u8(glazed), edges, (22, 16, 14), 0.85)
    return ops.s_curve(inked, contrast=1.08, lift=0.02)


def _glass_group_means(rgb: np.ndarray, keys: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Exact RGB means for the bounded-size uint8 glass cells."""
    flat = rgb.reshape(-1, 3).astype(np.float32)
    _, inverse = np.unique(keys.reshape(-1), return_inverse=True)
    counts = np.bincount(inverse)
    means = np.column_stack([
        np.bincount(inverse, weights=flat[:, channel]) / counts
        for channel in range(3)
    ]).astype(np.float32)
    return inverse, means


def _glass_colors(means: np.ndarray) -> np.ndarray:
    palette = palettes.STAINED_GLASS.astype(np.float32)
    distances = np.sum((means[:, None, :] - palette[None, :, :]) ** 2, axis=2)
    return palettes.STAINED_GLASS[np.argmin(distances, axis=1)]


def _glass_cell_palette(rgb: np.ndarray, keys: np.ndarray) -> np.ndarray:
    """Group RGB samples once instead of scanning the frame for every pane."""
    if rgb.dtype != np.uint8:
        # Keep the prior floating-input reduction behavior for direct callers.
        flat = rgb.reshape(-1, 3).astype(np.float32)
        key_flat = keys.reshape(-1)
        palette = palettes.STAINED_GLASS.astype(np.float32)
        out = np.zeros_like(flat)
        for key in np.unique(key_flat):
            mask = key_flat == key
            mean = flat[mask].mean(axis=0)
            out[mask] = palette[np.argmin(np.sum((palette - mean) ** 2, axis=1))]
        return out.reshape(rgb.shape).astype(np.uint8)

    inverse, means = _glass_group_means(rgb, keys)
    return _glass_colors(means)[inverse].reshape(rgb.shape)


def _glass_warp(
    height: int, width: int, ctx: LookContext
) -> tuple[int, np.ndarray, np.ndarray]:
    cell = 10 if ctx.preview else 14
    rng = np.random.default_rng(ctx.seed)
    yy, xx = np.mgrid[0:height, 0:width]
    warp_x = xx + (ops.value_noise(height, width, 22, rng) - 0.5) * cell * 0.8
    warp_y = yy + (ops.value_noise(height, width, 22, np.random.default_rng(ctx.seed + 3)) - 0.5) * cell * 0.8
    return cell, warp_x, warp_y


def _glass_grid_keys(cell: int, warp_x: np.ndarray, warp_y: np.ndarray) -> np.ndarray:
    cid_x = np.floor(warp_x / cell).astype(np.int32)
    cid_y = np.floor(warp_y / cell).astype(np.int32)
    return cid_y * (warp_x.shape[1] // cell + 8) + cid_x


def _glass_borders(keys: np.ndarray) -> np.ndarray:
    border = np.zeros(keys.shape, dtype=np.float32)
    border[:, 1:] = np.maximum(border[:, 1:], (keys[:, 1:] != keys[:, :-1]).astype(np.float32))
    border[1:, :] = np.maximum(border[1:, :], (keys[1:, :] != keys[:-1, :]).astype(np.float32))
    return np.clip(ops.box_blur(border, 1) * 1.6, 0, 1)


def _church_stained_glass(rgb: np.ndarray, ctx: LookContext) -> np.ndarray:
    height, width = rgb.shape[:2]
    cell, warp_x, warp_y = _glass_warp(height, width, ctx)
    keys = _glass_grid_keys(cell, warp_x, warp_y)
    del warp_x, warp_y
    mosaic = _glass_cell_palette(rgb, keys)
    leaded = ops.overlay_dark_lines(mosaic, _glass_borders(keys), (16, 16, 18), 1.0)
    # Jewel transmission: lift saturation slightly.
    return ops.adjust_saturation(leaded, 1.12)


def _glass_lowpass(rgb: np.ndarray) -> np.ndarray:
    # Finite-radius integer blur: small painted strokes should not become panes.
    return np.asarray(Image.fromarray(rgb).filter(ImageFilter.BoxBlur(2)))


def _glass_guided_keys(
    low: np.ndarray, cell: int, warp_x: np.ndarray, warp_y: np.ndarray
) -> np.ndarray:
    """One local, deterministic source-guided assignment; no persistent state."""
    height, width = low.shape[:2]
    keys = np.empty((height, width), dtype=np.int32)
    stride = width // cell + 8
    neighbors = [
        (dy, dx) for dy in (-1, 0, 1) for dx in (-1, 0, 1) if (dy, dx) != (0, 0)
    ]
    # Grid IDs -2 onward include every one-cell neighbor of the warped grid.
    # Sample each seed once instead of gathering a full image for each offset.
    sx = np.clip((np.arange(stride) - 2) * cell + cell // 2, 0, width - 1)
    sy = np.clip((np.arange(height // cell + 8) - 2) * cell + cell // 2, 0, height - 1)
    seeds = low[sy[:, None], sx[None, :]].astype(np.float32).reshape(-1, 3)
    seed_origin = 2 * stride + 2
    color_scale = np.float32(3.0 / (255.0**2))

    def color_cost(pixels: np.ndarray, seed: np.ndarray) -> np.ndarray:
        # Exact integer component differences before normalization make
        # a uniform one-code-value brightness shift geometrically stable.
        delta = pixels - seed
        np.square(delta, out=delta)
        return np.sum(delta, axis=1) * color_scale

    for top in range(0, height, 128):
        rows = slice(top, min(height, top + 128))
        x = warp_x[rows].astype(np.float32).reshape(-1)
        y = warp_y[rows].astype(np.float32).reshape(-1)
        bx = np.floor(warp_x[rows] / cell).astype(np.int32).reshape(-1)
        by = np.floor(warp_y[rows] / cell).astype(np.int32).reshape(-1)
        base = by * stride + bx
        seed_ids = base + seed_origin
        pixels = low[rows].astype(np.float32).reshape(-1, 3)
        cx = (bx.astype(np.float32) + 0.5) * cell
        cy = (by.astype(np.float32) + 0.5) * cell
        # Each axis has only three different distances in the nine candidates.
        x_cost = {dx: ((x - (cx + dx * cell)) / cell) ** 2 for dx in (-1, 0, 1)}
        y_cost = {dy: ((y - (cy + dy * cell)) / cell) ** 2 for dy in (-1, 0, 1)}
        best_cost = x_cost[0] + y_cost[0] + color_cost(pixels, seeds[seed_ids])
        best_key = keys[rows].reshape(-1)
        best_key[:] = base
        for dy, dx in neighbors:
            shift = dy * stride + dx
            spatial = x_cost[dx] + y_cost[dy]
            # The color cost is non-negative. A candidate that cannot win on
            # its spatial cost alone cannot win after adding that cost either.
            # This exact bound keeps most neighbor gathers near real boundaries.
            possible = np.flatnonzero(spatial < best_cost)
            if not possible.size:
                continue
            candidate = spatial[possible] + color_cost(pixels[possible], seeds[seed_ids[possible] + shift])
            wins = candidate < best_cost[possible]
            selected = possible[wins]
            best_cost[selected] = candidate[wins]
            best_key[selected] = base[selected] + shift
    return keys


def _church_stained_glass_articulated(rgb: np.ndarray, ctx: LookContext) -> np.ndarray:
    """Experimental source-aware pane boundaries and painted/transmitted detail."""
    if rgb.dtype != np.uint8:
        return _church_stained_glass(rgb, ctx)
    height, width = rgb.shape[:2]
    low = _glass_lowpass(rgb)
    cell, warp_x, warp_y = _glass_warp(height, width, ctx)
    keys = _glass_guided_keys(low, cell, warp_x, warp_y)
    del warp_x, warp_y
    inverse, means = _glass_group_means(rgb, keys)
    ids = inverse.reshape(height, width)
    colors = _glass_colors(means)
    mean_luma = ops.luminance(means / 255.0)
    borders = _glass_borders(keys)
    out = np.empty_like(rgb)
    # Reuse the same cell means for the palette and light modulation. Keep
    # per-pixel RGB floats bounded to one row block.
    for top in range(0, height, 128):
        rows = slice(top, min(height, top + 128))
        pane = ids[rows]
        base = ops.as_float(colors[pane])
        low_luma = ops.luminance(ops.as_float(low[rows]))
        source_luma = ops.luminance(ops.as_float(rgb[rows]))
        gain = np.clip(1.0 + 0.65 * (low_luma - mean_luma[pane]), 0.85, 1.15)
        paint = np.clip((low_luma - source_luma - 0.025) * 1.4, 0.0, 0.30)
        paint *= 1.0 - borders[rows]
        shaded = ops.as_u8(base * (gain * (1.0 - paint))[..., None])
        leaded = ops.overlay_dark_lines(shaded, borders[rows], (16, 16, 18), 1.0)
        out[rows] = ops.adjust_saturation(leaded, 1.12)
    return out


def _renaissance_sanguine(rgb: np.ndarray, ctx: LookContext) -> np.ndarray:
    gray = ops.luminance(ops.as_float(rgb))
    gx, gy, mag = ops.sobel(gray)
    spacing = 5 if ctx.preview else 4
    hatch = ops.hatch_mask(gray, gx, gy, spacing=spacing, layers=3)
    paper = palettes.LAID_PAPER.astype(np.float32) / 255.0
    chalk = np.array([0.62, 0.28, 0.22], dtype=np.float32)
    tone = np.clip(1.0 - gray, 0.0, 1.0)
    image = paper * (1.0 - 0.35 * tone[..., None]) + chalk * (0.35 * tone[..., None])
    image = image * (1.0 - 0.75 * hatch[..., None]) + chalk * 0.55 * hatch[..., None]
    contours = np.clip(mag * 2.0, 0.0, 1.0)
    image = image * (1.0 - 0.55 * contours[..., None])
    texture = ops.paper_texture(*rgb.shape[:2], kind="laid", seed=ctx.seed)
    return ops.multiply_texture(ops.as_u8(image), texture, 0.30)


def _dessin_charcoal(rgb: np.ndarray, ctx: LookContext) -> np.ndarray:
    gray = ops.luminance(ops.as_float(rgb))
    gx, gy, mag = ops.sobel(gray)
    hatch = ops.hatch_mask(gray, gx, gy, spacing=4 if ctx.preview else 3, layers=3)
    paper = palettes.DRAWING_PAPER.astype(np.float32) / 255.0
    tone = np.clip((1.0 - gray) ** 1.05, 0.0, 1.0)
    image = paper * (1.0 - 0.55 * tone[..., None])
    image = image * (1.0 - 0.80 * hatch[..., None])
    contours = np.clip((mag - 0.12) * 3.0, 0.0, 1.0)
    image = image * (1.0 - 0.85 * contours[..., None])
    texture = ops.paper_texture(*rgb.shape[:2], kind="laid", seed=ctx.seed + 9)
    drawn = ops.multiply_texture(ops.as_u8(image), texture, 0.26)
    return drawn


def _source_ink_edges(rgb: np.ndarray) -> np.ndarray:
    """Anchor ink to source color boundaries, not palette classification edges."""
    source = rgb if rgb.dtype == np.uint8 else ops.as_u8(ops.as_float(rgb))
    strength = np.zeros(source.shape[:2], dtype=np.int16)
    # A source boundary supports ink on its two adjacent pixels. Maximum
    # per-channel contrast also preserves boundaries of similar luminance.
    for a, b, left, right in (
        (source[:, 1:], source[:, :-1], strength[:, 1:], strength[:, :-1]),
        (source[1:, :], source[:-1, :], strength[1:, :], strength[:-1, :]),
    ):
        if not a.size:
            continue
        delta = np.subtract(a, b, dtype=np.int16)
        np.abs(delta, out=delta)
        magnitude = delta[..., 0]
        np.maximum(magnitude, delta[..., 1], out=magnitude)
        np.maximum(magnitude, delta[..., 2], out=magnitude)
        np.maximum(left, magnitude, out=left)
        np.maximum(right, magnitude, out=right)
        del magnitude, delta
    # Fixed 8-bit channel-difference threshold and strength ramp.
    edges = strength.astype(np.float32)
    edges -= 12.0
    edges /= 80.0
    return np.clip(edges, 0.0, 1.0, out=edges)


def _ukiyoe(rgb: np.ndarray, ctx: LookContext) -> np.ndarray:
    flat = ops.kuwahara(rgb, radius=2 if ctx.preview else 3)
    mapped = ops.quantize_palette(flat, palettes.UKIYOE)
    edges = _source_ink_edges(rgb)
    inked = ops.overlay_dark_lines(mapped, edges, (22, 20, 18), 0.95)
    texture = ops.paper_texture(*rgb.shape[:2], kind="washi", seed=ctx.seed)
    washed = ops.as_float(inked) * 0.92 + (palettes.WASHI.astype(np.float32) / 255.0) * 0.08
    return ops.multiply_texture(ops.as_u8(washed), texture, 0.24)


def _pointillism(rgb: np.ndarray, ctx: LookContext) -> np.ndarray:
    height, width = rgb.shape[:2]
    step = 5 if ctx.preview else 4
    rng = np.random.default_rng(ctx.seed)
    canvas = np.broadcast_to(np.array([236, 226, 204], dtype=np.uint8), rgb.shape).copy()
    radius = 2 if ctx.preview else 2
    for y in range(step // 2, height, step):
        for x in range(step // 2, width, step):
            jy = int(np.clip(y + rng.integers(-1, 2), 0, height - 1))
            jx = int(np.clip(x + rng.integers(-1, 2), 0, width - 1))
            color = rgb[jy, jx].astype(np.int16)
            # Divisionist neighbor: a faint complementary fleck.
            complement = np.clip(255 - color, 0, 255)
            y0, y1 = max(0, jy - radius), min(height, jy + radius + 1)
            x0, x1 = max(0, jx - radius), min(width, jx + radius + 1)
            canvas[y0:y1, x0:x1] = color.astype(np.uint8)
            if rng.random() < 0.35:
                cy = int(np.clip(jy + rng.integers(-2, 3), 0, height - 1))
                cx = int(np.clip(jx + rng.integers(-2, 3), 0, width - 1))
                canvas[cy, cx] = ((color + complement) // 2).astype(np.uint8)
    return canvas


def _watercolor(rgb: np.ndarray, ctx: LookContext) -> np.ndarray:
    image = ops.as_float(rgb)
    wash = ops.box_blur(image, 2 if ctx.preview else 3)
    wash = ops.box_blur(wash, 1)
    gray = ops.luminance(wash)
    _, _, mag = ops.sobel(gray)
    # Wet-edge pigment pooling: darken where the wash meets a contour.
    edge = np.clip(mag * 1.8, 0.0, 1.0)[..., None]
    pooled = wash * (1.0 - 0.28 * edge)
    paper = palettes.WATERCOLOR_PAPER.astype(np.float32) / 255.0
    lifted = pooled * 0.82 + paper * 0.18
    texture = ops.paper_texture(*rgb.shape[:2], kind="coldpress", seed=ctx.seed)
    return ops.multiply_texture(ops.as_u8(np.clip(lifted, 0, 1)), texture, 0.30)


def _illustration(rgb: np.ndarray, ctx: LookContext) -> np.ndarray:
    del ctx
    image = ops.as_float(rgb)
    levels = 5
    quantized = np.round(image * (levels - 1)) / (levels - 1)
    gray = ops.luminance(quantized)
    _, _, mag = ops.sobel(gray)
    edges = np.clip((mag - 0.10) * 3.4, 0.0, 1.0)
    cel = ops.adjust_saturation(ops.as_u8(quantized), 1.08)
    return ops.overlay_dark_lines(cel, edges, (18, 16, 16), 0.95)


_HANDLERS = {
    "photoreal": _photoreal,
    "cinema": _cinema,
    "oil-baroque": _oil_baroque,
    "church-fresco": _church_fresco,
    "church-byzantine": _church_byzantine,
    "church-stained-glass": _church_stained_glass,
    "church-stained-glass-articulated": _church_stained_glass_articulated,
    "renaissance-sanguine": _renaissance_sanguine,
    "dessin-charcoal": _dessin_charcoal,
    "ukiyoe": _ukiyoe,
    "pointillism": _pointillism,
    "watercolor": _watercolor,
    "illustration": _illustration,
}
