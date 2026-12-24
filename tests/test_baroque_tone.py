"""Caravaggio-inspired shadow toe: software regression, not artwork reproduction."""

from __future__ import annotations

import base64
from io import BytesIO
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw

from framekit.cli import main
from framekit.looks import ops, palettes
from framekit.looks.engine import _BAROQUE_TONE, LookContext


# Same source and fixed shared helpers; compare the prior tone formula from
# b76bf4d3aa72ceca23f35bdf2c2c741e920c9e49.
def _legacy_baroque(rgb: np.ndarray, ctx: LookContext) -> np.ndarray:
    radius = 2 if ctx.preview else 3
    painted = ops.kuwahara(rgb, radius=radius)
    mapped = ops.quantize_palette(painted, palettes.BAROQUE)
    mixed = ops.as_u8(ops.as_float(painted) * 0.45 + ops.as_float(mapped) * 0.55)
    image = ops.as_float(mixed)
    luma = ops.luminance(image)
    image = image * (0.55 + 0.55 * luma[..., None])
    image[..., 0] = np.clip(image[..., 0] * 1.06, 0, 1)
    image[..., 2] = np.clip(image[..., 2] * 0.90, 0, 1)
    toned = ops.s_curve(ops.as_u8(image), contrast=1.22)
    texture = ops.paper_texture(*rgb.shape[:2], kind="linen", seed=ctx.seed)
    return ops.multiply_texture(toned, texture, 0.28)


def _low_key_plate() -> np.ndarray:
    """An original low-key abstract material study and near-black step wedge."""
    yy, xx = np.mgrid[0:112, 0:160]
    ground = 5 + 10 * xx / 159 + 4 * yy / 111
    canvas = np.stack([ground + 2, ground, ground - 1], axis=2)
    # A subdued red folded surface, with no copied artwork regions or palette samples.
    folds = np.exp(-((xx - 43) / 30) ** 2 - ((yy - 54) / 31) ** 2)
    relief = 0.57 + 0.43 * np.cos(xx * 0.29 + yy * 0.12 + yy * yy / 680)
    canvas += (folds * relief)[..., None] * np.array([79, 22, 16])
    # Softly shaded warm focal oval; deliberately a simple abstract shape.
    radius = np.sqrt(((xx - 115) / 28) ** 2 + ((yy - 42) / 35) ** 2)
    mask = np.clip((1.0 - radius) * 6.0, 0, 1)
    light = np.clip(1.03 - 0.012 * (xx - 100) - 0.004 * (yy - 26), 0.34, 1.0)
    focal = light[..., None] * np.array([220, 172, 120])
    canvas = canvas * (1 - mask[..., None]) + focal * mask[..., None]
    # Controlled near-black wedges, wide enough to sample well inside boundaries.
    for index, level in enumerate((0, 8, 16, 24, 32, 40, 48, 56)):
        color = (0, 0, 0) if level == 0 else (level + 2, level, level - 2)
        canvas[88:, index * 20:(index + 1) * 20] = color
    return np.clip(np.rint(canvas), 0, 255).astype(np.uint8)


def _decoded_rgb(path: Path) -> np.ndarray:
    with Image.open(path) as opened:
        return np.asarray(opened.convert("RGB")).copy()


def _emit_comparison(
    source: np.ndarray, old: np.ndarray, new: np.ndarray, capfd: pytest.CaptureFixture[str],
    metrics: str,
) -> None:
    # All three main panels are actual decoded PNG pixels. The bottom row
    # brightens identical wedge crops only for inspection, not as a look output.
    sheet = Image.new("RGB", (480, 180), (20, 20, 20))
    draw = ImageDraw.Draw(sheet)
    for index, (label, pixels) in enumerate(zip(("Source", "Old tone", "Soft toe"), (source, old, new), strict=True)):
        x = index * 160
        sheet.paste(Image.fromarray(pixels), (x, 0))
        draw.text((x + 4, 114), label, fill=(235, 235, 235))
        boosted = np.clip(pixels[88:].astype(np.uint16) * 6, 0, 255).astype(np.uint8)
        wedge = Image.fromarray(boosted).resize((160, 34), Image.Resampling.NEAREST)
        sheet.paste(wedge, (x, 130))
        draw.text((x + 4, 166), "Wedge x6 (inspection)", fill=(235, 235, 235))
    buffer = BytesIO()
    sheet.save(buffer, format="PNG", optimize=True)
    png = buffer.getvalue()
    with capfd.disabled():
        print("FRAMEKIT_BAROQUE_TOE_METRICS " + metrics)
        if len(png) <= 65536:
            print("FRAMEKIT_BAROQUE_TOE_PNG_BASE64=" + base64.b64encode(png).decode("ascii"))
        else:
            print("FRAMEKIT_BAROQUE_TOE_PNG_OMITTED size_over_65536")


def test_baroque_lut_is_monotone_and_keeps_previous_mid_high_byte_mapping() -> None:
    samples = np.arange(256, dtype=np.uint8)
    previous = ops.s_curve(samples, contrast=1.22)
    assert _BAROQUE_TONE.shape == (256,) and _BAROQUE_TONE.dtype == np.uint8
    assert _BAROQUE_TONE[0] == 0
    assert np.all(np.diff(_BAROQUE_TONE.astype(np.int16)) >= 0)
    assert np.array_equal(_BAROQUE_TONE[51:], previous[51:])
    assert np.all(_BAROQUE_TONE[:51] >= previous[:51])
    assert _BAROQUE_TONE[16] > previous[16]


@pytest.mark.parametrize("preview", [False, True])
def test_baroque_preserves_focal_contrast_and_separates_near_black_steps(
    tmp_path: Path, capfd: pytest.CaptureFixture[str], preview: bool,
) -> None:
    source_path, old_path, new_path = (tmp_path / name for name in ("source.png", "old.png", "new.png"))
    Image.fromarray(_low_key_plate()).save(source_path)
    source = _decoded_rgb(source_path)
    Image.fromarray(_legacy_baroque(source, LookContext(preview=preview))).save(old_path)
    args = ["look", str(source_path), "--look", "oil-baroque", "-o", str(new_path)]
    if preview:
        args.append("--preview")
    assert main(args) == 0
    old, new = _decoded_rgb(old_path), _decoded_rgb(new_path)
    assert old.shape == new.shape == source.shape
    # Rec.709 RGB-weighted code-value proxy, not calibrated luminance.
    weights = np.array([0.2126, 0.7152, 0.0722])
    old_luma, new_luma = old @ weights, new @ weights
    old_steps = np.array([old_luma[96:106, x + 6:x + 14].mean() for x in range(0, 160, 20)])
    new_steps = np.array([new_luma[96:106, x + 6:x + 14].mean() for x in range(0, 160, 20)])
    old_distinct = len(np.unique(np.rint(old_steps[:5])))
    new_distinct = len(np.unique(np.rint(new_steps[:5])))
    focal = (slice(29, 42), slice(105, 117))
    ground = (slice(5, 14), slice(65, 88))
    old_contrast = float(old_luma[focal].mean() - old_luma[ground].mean())
    new_contrast = float(new_luma[focal].mean() - new_luma[ground].mean())
    focal_change = float(abs(new_luma[focal].mean() - old_luma[focal].mean()))
    if not preview:
        _emit_comparison(
            source, old, new, capfd,
            f"old_steps={old_steps.round(2).tolist()} new_steps={new_steps.round(2).tolist()} "
            f"first5_distinct={old_distinct}->{new_distinct} "
            f"focal_ground={old_contrast:.2f}->{new_contrast:.2f} focal_change={focal_change:.2f}",
        )
    # Demand more visible low-level gradation, without a raised, gray backdrop.
    assert new_distinct >= old_distinct + 2
    assert new_steps[0] <= 3
    assert np.all(np.diff(new_steps) >= 0)
    assert np.max(new_steps - old_steps) <= 12
    # Retain the focal separation and warm focal identity; no invented relighting.
    assert old_contrast > 70 and new_contrast >= 0.90 * old_contrast
    assert focal_change <= 2
    assert new[focal][..., 0].mean() - new[focal][..., 2].mean() > 30
    assert set(tmp_path.iterdir()) == {source_path, old_path, new_path}
