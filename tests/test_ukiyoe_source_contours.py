"""Source-anchored ukiyo-e ink experiment, measured against fixed b76bf4d's mask."""

from __future__ import annotations

import base64
import gc
import tracemalloc
from io import BytesIO
from pathlib import Path
from statistics import median
from time import perf_counter

import numpy as np
import pytest
from PIL import Image, ImageDraw

from framekit.cli import main
from framekit.looks import ops, palettes
from framekit.looks.engine import LookContext, _source_ink_edges, apply_look
from test_looks import _plate


def _baseline_mask(mapped: np.ndarray) -> np.ndarray:
    # Exact pre-experiment ink calculation from b76bf4d, not a new style.
    gray = ops.luminance(ops.as_float(mapped))
    _, _, mag = ops.sobel(gray)
    return np.clip((mag - 0.08) * 3.2, 0.0, 1.0)


def _baseline_ukiyoe(rgb: np.ndarray, ctx: LookContext) -> tuple[np.ndarray, np.ndarray]:
    flat = ops.kuwahara(rgb, radius=2 if ctx.preview else 3)
    mapped = ops.quantize_palette(flat, palettes.UKIYOE)
    edges = _baseline_mask(mapped)
    inked = ops.overlay_dark_lines(mapped, edges, (22, 20, 18), 0.95)
    texture = ops.paper_texture(*rgb.shape[:2], kind="washi", seed=ctx.seed)
    washed = ops.as_float(inked) * 0.92 + (palettes.WASHI.astype(np.float32) / 255.0) * 0.08
    return ops.multiply_texture(ops.as_u8(washed), texture, 0.24), edges


def _known_boundary(region: np.ndarray) -> np.ndarray:
    """Two-sided pixel support of the manually specified region's boundary."""
    keep = np.zeros(region.shape, dtype=bool)
    horizontal = region[:, 1:] != region[:, :-1]
    vertical = region[1:, :] != region[:-1, :]
    keep[:, 1:] |= horizontal
    keep[:, :-1] |= horizontal
    keep[1:, :] |= vertical
    keep[:-1, :] |= vertical
    return keep


def _diagnostic_png(panels: list[tuple[str, np.ndarray]], capfd: pytest.CaptureFixture[str]) -> None:
    height, width = panels[0][1].shape[:2]
    sheet = Image.new("RGB", (width * len(panels), height + 20), (20, 20, 20))
    draw = ImageDraw.Draw(sheet)
    for index, (label, panel) in enumerate(panels):
        left = index * width
        sheet.paste(Image.fromarray(panel), (left, 0))
        draw.text((left + 3, height + 2), label, fill=(235, 235, 235))
    buffer = BytesIO()
    sheet.save(buffer, format="PNG", optimize=True)
    png = buffer.getvalue()
    with capfd.disabled():
        if len(png) <= 32768:
            print("FRAMEKIT_UKIYOE_CONTOUR_PNG_BASE64=" + base64.b64encode(png).decode("ascii"))
        else:
            print("FRAMEKIT_UKIYOE_CONTOUR_PNG_OMITTED size_over_32768")


def test_source_ink_exact_signed_differences_and_degenerate_axes() -> None:
    pixels = np.array([[[0, 0, 0], [12, 0, 0], [40, 0, 0], [255, 0, 0]]], dtype=np.uint8)
    mask = _source_ink_edges(pixels)
    assert mask.dtype == np.float32
    np.testing.assert_allclose(mask, [[0.0, 0.2, 1.0, 1.0]], atol=1e-7)
    np.testing.assert_array_equal(_source_ink_edges(pixels[:, ::-1]), mask[:, ::-1])
    np.testing.assert_array_equal(_source_ink_edges(pixels.transpose(1, 0, 2)), mask.T)
    np.testing.assert_array_equal(_source_ink_edges(ops.as_float(pixels)), mask)
    assert _source_ink_edges(np.zeros((1, 1, 3), dtype=np.uint8)).item() == 0


def test_actual_cli_ukiyoe_ink_on_existing_plate(tmp_path: Path, capfd: pytest.CaptureFixture[str]) -> None:
    source = _plate()
    ctx = LookContext()
    old, old_mask = _baseline_ukiyoe(source, ctx)
    new_mask = _source_ink_edges(source)
    src = tmp_path / "source.png"
    old_path = tmp_path / "old-ink.png"
    new_path = tmp_path / "candidate.png"
    Image.fromarray(source).save(src)
    Image.fromarray(old).save(old_path)
    assert main(["look", str(src), "--look", "ukiyoe", "-o", str(new_path)]) == 0
    with Image.open(old_path) as image:
        old_png = np.array(image.convert("RGB"), dtype=np.uint8)
    with Image.open(new_path) as image:
        new_png = np.array(image.convert("RGB"), dtype=np.uint8)
    assert new_png.shape == source.shape
    np.testing.assert_array_equal(new_png, apply_look(source, "ukiyoe", ctx))
    np.testing.assert_array_equal(old_png, old)

    # Fixed object coordinates in the existing plate. The quiet-background
    # region excludes the rectangle plus a four-pixel margin, independent of
    # both looks' outputs. Count ink mask strength >0.2, not dark fill pixels.
    region = np.zeros(source.shape[:2], dtype=bool)
    region[16:40, 20:70] = True
    true_boundary = _known_boundary(region)
    background = np.ones(source.shape[:2], dtype=bool)
    background[12:44, 16:74] = False
    old_false = float((old_mask[background] > 0.2).mean())
    new_false = float((new_mask[background] > 0.2).mean())
    old_true = float((old_mask[true_boundary] > 0.2).mean())
    new_true = float((new_mask[true_boundary] > 0.2).mean())
    with capfd.disabled():
        print(
            "FRAMEKIT_UKIYOE_CONTOUR_METRICS "
            f"old_background_ink={old_false:.6f} new_background_ink={new_false:.6f} "
            f"old_true_boundary={old_true:.6f} new_true_boundary={new_true:.6f}"
        )
    # Emit the same-size source/old/new comparison even if a gate below fails.
    _diagnostic_png([("Source", source), ("Old ink", old_png), ("Candidate", new_png)], capfd)
    assert old_false > 0, "fixture must expose palette-created ink"
    assert new_false <= old_false * 0.25
    assert new_true >= 0.8 and new_true >= old_true
    unchanged = (old_mask == 0) & (new_mask == 0)
    assert unchanged.any()
    np.testing.assert_array_equal(new_png[unchanged], old_png[unchanged])

    # Preserve the earlier reference-inspired broad color separation gate.
    dark = (slice(4, 12), slice(4, 12))
    focal = (slice(22, 34), slice(28, 62))
    blue = new_png[dark].mean(axis=(0, 1))
    warm = new_png[focal].mean(axis=(0, 1))
    assert blue[2] - blue[0] > 20
    assert warm[0] - blue[0] > 70
    assert warm[0] - warm[2] > 20


def test_held_out_isoluminant_boundary_thin_line_and_quiet_noise() -> None:
    # These two substantially different hues have approximate RGB luma only
    # 1.4/255 apart. Their boundary should not vanish for an ink mask driven
    # by color difference rather than just luma.
    colors = np.array([[180, 40, 40], [40, 75, 125]], dtype=np.uint8)
    assert abs(float(np.diff(ops.luminance(ops.as_float(colors)))[0])) < 0.01
    region = np.zeros((64, 96), dtype=bool)
    region[:, 48:] = True
    source = colors[region.astype(np.uint8)]
    known = _known_boundary(region)
    mask = _source_ink_edges(source)
    assert (mask[known] > 0.2).mean() >= 0.95
    assert np.count_nonzero(mask[~known]) == 0

    # Deliberately thin diagonal color stroke, not a copied artwork contour.
    line = np.zeros((64, 96), dtype=bool)
    rows = np.arange(6, 58)
    line[rows, 12 + rows] = True
    source = colors[line.astype(np.uint8)]
    known_line = _known_boundary(line)
    mask = _source_ink_edges(source)
    assert (mask[known_line] > 0.2).mean() >= 0.95
    assert np.count_nonzero(mask[~known_line]) == 0

    rng = np.random.default_rng(17)
    noise = rng.integers(-5, 6, size=(64, 96, 3), dtype=np.int16)
    noisy_flat = (np.full((64, 96, 3), 128, dtype=np.int16) + noise).astype(np.uint8)
    assert np.count_nonzero(_source_ink_edges(noisy_flat)) == 0

    # Same position, greater source contrast produces stronger ink.
    two_edges = np.full((8, 12, 3), 30, dtype=np.uint8)
    two_edges[:, 4:8] = 70
    two_edges[:, 8:] = 200
    strengths = _source_ink_edges(two_edges)
    assert 0 < strengths[4, 3] < strengths[4, 7] == 1


@pytest.mark.parametrize("preview", [False, True])
def test_ukiyoe_determinism_unchanged_uninked_pixels_and_dtype(preview: bool) -> None:
    source = _plate()
    ctx = LookContext(seed=17, preview=preview)
    old, old_mask = _baseline_ukiyoe(source, ctx)
    new_mask = _source_ink_edges(source)
    candidate = apply_look(source, "ukiyoe", ctx)
    assert candidate.shape == source.shape and candidate.dtype == np.uint8
    unchanged = (old_mask == 0) & (new_mask == 0)
    assert unchanged.any()
    np.testing.assert_array_equal(candidate[unchanged], old[unchanged])
    np.testing.assert_array_equal(
        candidate, apply_look(source, "ukiyoe", LookContext(frame_index=37, time=1.2, seed=17, preview=preview))
    )


def _measure_mask(call) -> tuple[float, int]:
    # Warm-up, then median of three single mask-stage calls. No wall-clock CI
    # time assertion: neighboring runner load may vary. For allocations report
    # tracemalloc's tracked peak, not the process's operating-system peak RSS.
    call()
    timings = []
    for _ in range(3):
        start = perf_counter()
        result = call()
        timings.append(perf_counter() - start)
        del result
    gc.collect()
    peak = -1
    if not tracemalloc.is_tracing():
        tracemalloc.start()
        try:
            result = call()
            _, peak = tracemalloc.get_traced_memory()
            del result
        finally:
            tracemalloc.stop()
    return median(timings) * 1000, peak


def test_report_1080p_mask_stage_cost(capfd: pytest.CaptureFixture[str]) -> None:
    small = _plate()
    mapped = ops.quantize_palette(ops.kuwahara(small, radius=3), palettes.UKIYOE)
    # Same-size synthetic tiles, precomputed outside timing. This diagnoses
    # the changed ink-mask stage, not end-to-end render speed.
    source_1080 = np.tile(small, (17, 20, 1))[:1080].copy()
    mapped_1080 = np.tile(mapped, (17, 20, 1))[:1080].copy()
    old_ms, old_peak = _measure_mask(lambda: _baseline_mask(mapped_1080))
    new_ms, new_peak = _measure_mask(lambda: _source_ink_edges(source_1080))
    with capfd.disabled():
        print(
            "FRAMEKIT_UKIYOE_MASK_COST_1080 "
            f"old_ms_median={old_ms:.3f} new_ms_median={new_ms:.3f} "
            f"old_traced_peak_bytes={old_peak} new_traced_peak_bytes={new_peak}"
        )
