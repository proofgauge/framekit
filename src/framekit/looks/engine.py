"""Art-history look engine: palette, curve, mark-making, and substrate."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from framekit.errors import FramekitError
from framekit.looks import ops, palettes

LOOK_NAMES = (
    "photoreal",
    "cinema",
    "oil-baroque",
    "church-fresco",
    "church-byzantine",
    "church-stained-glass",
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
    toned = ops.s_curve(ops.as_u8(image), contrast=1.22)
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


def _glass_cell_palette(rgb: np.ndarray, keys: np.ndarray) -> np.ndarray:
    """Group RGB samples once instead of scanning the frame for every pane."""
    flat = rgb.reshape(-1, 3).astype(np.float32)
    key_flat = keys.reshape(-1)
    palette = palettes.STAINED_GLASS.astype(np.float32)
    if rgb.dtype != np.uint8:
        # Keep the prior floating-input reduction behavior for direct callers.
        out = np.zeros_like(flat)
        for key in np.unique(key_flat):
            mask = key_flat == key
            mean = flat[mask].mean(axis=0)
            out[mask] = palette[np.argmin(np.sum((palette - mean) ** 2, axis=1))]
        return out.reshape(rgb.shape).astype(np.uint8)

    _, inverse = np.unique(key_flat, return_inverse=True)
    counts = np.bincount(inverse)
    # UInt8 sums for the bounded-size glass cells are exactly representable;
    # retain float32 means and the original first-palette tie behavior.
    means = np.column_stack([
        np.bincount(inverse, weights=flat[:, channel]) / counts
        for channel in range(3)
    ]).astype(np.float32)
    distances = np.sum((means[:, None, :] - palette[None, :, :]) ** 2, axis=2)
    colors = palettes.STAINED_GLASS[np.argmin(distances, axis=1)]
    return colors[inverse].reshape(rgb.shape)


def _church_stained_glass(rgb: np.ndarray, ctx: LookContext) -> np.ndarray:
    height, width = rgb.shape[:2]
    cell = 10 if ctx.preview else 14
    rng = np.random.default_rng(ctx.seed)
    yy, xx = np.mgrid[0:height, 0:width]
    warp_x = xx + (ops.value_noise(height, width, 22, rng) - 0.5) * cell * 0.8
    warp_y = yy + (ops.value_noise(height, width, 22, np.random.default_rng(ctx.seed + 3)) - 0.5) * cell * 0.8
    cid_x = np.floor(warp_x / cell).astype(np.int32)
    cid_y = np.floor(warp_y / cell).astype(np.int32)
    keys = cid_y * (width // cell + 8) + cid_x
    mosaic = _glass_cell_palette(rgb, keys)
    # Lead came: cell borders.
    border = np.zeros((height, width), dtype=np.float32)
    border[:, 1:] = np.maximum(border[:, 1:], (keys[:, 1:] != keys[:, :-1]).astype(np.float32))
    border[1:, :] = np.maximum(border[1:, :], (keys[1:, :] != keys[:-1, :]).astype(np.float32))
    border = ops.box_blur(border, 1)
    leaded = ops.overlay_dark_lines(mosaic, np.clip(border * 1.6, 0, 1), (16, 16, 18), 1.0)
    # Jewel transmission: lift saturation slightly.
    return ops.adjust_saturation(leaded, 1.12)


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


def _ukiyoe(rgb: np.ndarray, ctx: LookContext) -> np.ndarray:
    flat = ops.kuwahara(rgb, radius=2 if ctx.preview else 3)
    mapped = ops.quantize_palette(flat, palettes.UKIYOE)
    gray = ops.luminance(ops.as_float(mapped))
    _, _, mag = ops.sobel(gray)
    edges = np.clip((mag - 0.08) * 3.2, 0.0, 1.0)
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
    "renaissance-sanguine": _renaissance_sanguine,
    "dessin-charcoal": _dessin_charcoal,
    "ukiyoe": _ukiyoe,
    "pointillism": _pointillism,
    "watercolor": _watercolor,
    "illustration": _illustration,
}
