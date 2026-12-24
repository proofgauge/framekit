"""Opt-in source-aware glass experiment, with a synthetic reference scene."""

from __future__ import annotations

import base64
import io
import json
import statistics
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw

from framekit.looks import engine, ops
from framekit.validate import validate_project_data

LEGACY = "church-stained-glass"
EXPERIMENT = "church-stained-glass-articulated"


def _scene(
    width: int = 320, height: int = 240, shift: int = 0,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """A tilted, curved blue shape, warm field, dark curved mark and smooth light."""
    yy, xx = np.mgrid[0:height, 0:width]
    dx, dy = xx - (0.52 * width + shift), yy - 0.48 * height
    u, v = 0.92 * dx + 0.39 * dy, -0.39 * dx + 0.92 * dy
    subject = (u / (0.30 * width)) ** 2 + (v / (0.28 * height)) ** 2 <= 1
    rgb = np.empty((height, width, 3), dtype=np.uint8)
    rgb[:] = (190, 115, 45)
    light = np.clip((dx / (0.60 * width)) + 0.5, 0.0, 1.0) * 85.0
    blue = np.array([28, 70, 150], dtype=np.float32) + light[..., None]
    rgb[subject] = np.rint(blue[subject]).astype(np.uint8)
    curve = 0.48 * height + 0.055 * height * np.sin(dx / (0.13 * width))
    paint = subject & (np.abs(dx) < 0.15 * width) & (yy == np.rint(curve))
    rgb[paint] = np.rint(rgb[paint].astype(np.float32) * 0.25).astype(np.uint8)
    return rgb, subject, paint


def _keys(rgb: np.ndarray, ctx: engine.LookContext) -> tuple[np.ndarray, np.ndarray]:
    cell, wx, wy = engine._glass_warp(*rgb.shape[:2], ctx)
    return (
        engine._glass_grid_keys(cell, wx, wy),
        engine._glass_guided_keys(engine._glass_lowpass(rgb), cell, wx, wy),
    )


def _direct_guided_keys(
    low: np.ndarray, cell: int, warp_x: np.ndarray, warp_y: np.ndarray
) -> np.ndarray:
    """Unpruned initial experimental assignment, retained only as a test oracle."""
    height, width = low.shape[:2]
    keys = np.empty((height, width), dtype=np.int32)
    stride = width // cell + 8
    neighbors = [(0, 0)] + [
        (dy, dx) for dy in (-1, 0, 1) for dx in (-1, 0, 1) if (dy, dx) != (0, 0)
    ]
    for top in range(0, height, 128):
        rows = slice(top, min(height, top + 128))
        x = warp_x[rows].astype(np.float32)
        y = warp_y[rows].astype(np.float32)
        bx = np.floor(warp_x[rows] / cell).astype(np.int32)
        by = np.floor(warp_y[rows] / cell).astype(np.int32)
        pixels = low[rows].astype(np.float32)
        best_cost = np.full(x.shape, np.inf, dtype=np.float32)
        best_key = keys[rows]
        for dy, dx in neighbors:
            kx, ky = bx + dx, by + dy
            cx = (kx.astype(np.float32) + 0.5) * cell
            cy = (ky.astype(np.float32) + 0.5) * cell
            sx = np.clip(cx.astype(np.intp), 0, width - 1)
            sy = np.clip(cy.astype(np.intp), 0, height - 1)
            # Exact integer component differences before normalization make
            # a uniform one-code-value brightness shift geometrically stable.
            delta = pixels - low[sy, sx].astype(np.float32)
            color_cost = np.sum(delta * delta, axis=2) * np.float32(3.0 / (255.0**2))
            spatial_cost = ((x - cx) / cell) ** 2 + ((y - cy) / cell) ** 2
            cost = spatial_cost + color_cost
            wins = cost < best_cost
            best_cost[wins] = cost[wins]
            best_key[wins] = (ky * stride + kx)[wins]
    return keys



@pytest.mark.parametrize("preview", [False, True])
def test_pruned_guided_keys_match_initial_experiment(preview: bool) -> None:
    ctx = engine.LookContext(seed=17, preview=preview)
    scene, _, _ = _scene(127, 91)
    random_plate = np.random.default_rng(31).integers(0, 256, (135, 149, 3), dtype=np.uint8)
    for rgb in (scene, random_plate):
        low = engine._glass_lowpass(rgb)
        cell, wx, wy = engine._glass_warp(*rgb.shape[:2], ctx)
        assert np.array_equal(
            engine._glass_guided_keys(low, cell, wx, wy),
            _direct_guided_keys(low, cell, wx, wy),
        )


def _edges(labels: np.ndarray) -> np.ndarray:
    edge = np.zeros(labels.shape, dtype=bool)
    edge[:, 1:] |= labels[:, 1:] != labels[:, :-1]
    edge[1:, :] |= labels[1:, :] != labels[:-1, :]
    return edge


def _dilate(mask: np.ndarray, radius: int) -> np.ndarray:
    h, w = mask.shape
    padded = np.pad(mask, radius)
    out = np.zeros_like(mask)
    for dy in range(2 * radius + 1):
        for dx in range(2 * radius + 1):
            out |= padded[dy:dy + h, dx:dx + w]
    return out


def _impurity(keys: np.ndarray, subject: np.ndarray) -> float:
    _, ids = np.unique(keys.reshape(-1), return_inverse=True)
    counts = np.bincount(ids)
    foreground = np.bincount(ids, weights=subject.reshape(-1))
    return float(np.minimum(foreground, counts - foreground).sum() / subject.size)


def _light_slope(
    source: np.ndarray, output: np.ndarray, keys: np.ndarray, clean: np.ndarray,
) -> float:
    # Demean within each pane, so a mere palette change cannot score light detail.
    _, ids = np.unique(keys[clean], return_inverse=True)
    count = np.bincount(ids)
    s = ops.luminance(ops.as_float(source))[clean]
    o = ops.luminance(ops.as_float(output))[clean]
    s = s - (np.bincount(ids, weights=s) / count)[ids]
    o = o - (np.bincount(ids, weights=o) / count)[ids]
    return float(np.dot(s, o) / max(1e-9, np.dot(s, s)))


def _mark_contrast(
    old: np.ndarray, new: np.ndarray, old_keys: np.ndarray, new_keys: np.ndarray,
    subject: np.ndarray, paint: np.ndarray,
) -> tuple[int, float, float]:
    old_free = ~_dilate(_edges(old_keys), 1)
    new_free = ~_dilate(_edges(new_keys), 1)
    y, x = np.where(paint)
    above, below = y - 3, y + 3
    keep = (
        subject[above, x] & subject[below, x]
        & old_free[y, x] & old_free[above, x] & old_free[below, x]
        & new_free[y, x] & new_free[above, x] & new_free[below, x]
        & (old_keys[y, x] == old_keys[above, x]) & (old_keys[y, x] == old_keys[below, x])
        & (new_keys[y, x] == new_keys[above, x]) & (new_keys[y, x] == new_keys[below, x])
    )
    y, x, above, below = y[keep], x[keep], above[keep], below[keep]
    if not len(y):
        return 0, 0.0, 0.0

    def contrast(rgb: np.ndarray) -> float:
        lum = ops.luminance(ops.as_float(rgb))
        return float(np.mean((lum[above, x] + lum[below, x]) / 2.0 - lum[y, x]))

    return len(y), contrast(old), contrast(new)


def _png_strip(
    plates: list[np.ndarray], crop: tuple[int, int, int, int] | None = None,
) -> str:
    tiles = []
    for rgb in plates:
        tile = Image.fromarray(rgb)
        if crop is not None:
            tile = tile.crop(crop)
        h = round(tile.height * 240 / tile.width)
        tiles.append(tile.resize((240, h), Image.Resampling.BICUBIC))
    sheet = Image.new("RGB", (720, tiles[0].height + 18), (24, 24, 24))
    draw = ImageDraw.Draw(sheet)
    for i, (label, tile) in enumerate(zip(("Source", "Legacy", "Experimental"), tiles, strict=True)):
        draw.text((i * 240 + 5, 3), label, fill=(245, 245, 245))
        sheet.paste(tile, (i * 240, 18))
    buffer = io.BytesIO()
    sheet.save(buffer, format="PNG", optimize=True)
    encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
    assert len(encoded) <= 160_000
    return encoded


def test_articulated_quality_gate_and_comparison(capfd: pytest.CaptureFixture) -> None:
    rgb, subject, paint = _scene()
    ctx = engine.LookContext(seed=17)
    old_keys, new_keys = _keys(rgb, ctx)
    old = engine.apply_look(rgb, LEGACY, ctx)
    new = engine.apply_look(rgb, EXPERIMENT, ctx)
    old_lead, new_lead = _edges(old_keys), _edges(new_keys)
    silhouette = _edges(subject)
    old_edge = float(_dilate(old_lead, 2)[silhouette].mean())
    new_edge = float(_dilate(new_lead, 2)[silhouette].mean())
    impurity_old, impurity_new = _impurity(old_keys, subject), _impurity(new_keys, subject)
    lead_ratio = float(new_lead.mean() / old_lead.mean())
    interior = subject & ~_dilate(silhouette, 3) & ~_dilate(paint, 4)
    old_slope = _light_slope(rgb, old, old_keys, interior & ~_dilate(old_lead, 1))
    new_slope = _light_slope(rgb, new, new_keys, interior & ~_dilate(new_lead, 1))
    marks, old_mark, new_mark = _mark_contrast(old, new, old_keys, new_keys, subject, paint)
    clip_old = float(np.mean((old == 0) | (old == 255)))
    clip_new = float(np.mean((new == 0) | (new == 255)))
    mark_lead_delta = float(new_lead[paint].mean() - old_lead[paint].mean())
    metrics = {
        "edge_recall_old": old_edge, "edge_recall_new": new_edge,
        "pane_impurity_old": impurity_old, "pane_impurity_new": impurity_new,
        "lead_density_ratio": lead_ratio, "light_slope_old": old_slope,
        "light_slope_new": new_slope, "mark_samples": marks,
        "mark_contrast_old": old_mark, "mark_contrast_new": new_mark,
        "mark_lead_delta": mark_lead_delta, "clipping_old": clip_old, "clipping_new": clip_new,
    }
    with capfd.disabled():
        print("FRAMEKIT_GLASS_ARTICULATION_METRICS " + json.dumps(metrics))
        print("FRAMEKIT_GLASS_ARTICULATION_FULL_PNG " + _png_strip([rgb, old, new]))
        print("FRAMEKIT_GLASS_ARTICULATION_CROP_PNG " + _png_strip([rgb, old, new], (55, 70, 225, 170)))
    # Fixed pre-run gates. Do not pass by simply adding more lead lines.
    assert new_edge - old_edge >= 0.20
    assert impurity_new < impurity_old
    assert lead_ratio <= 1.15
    assert marks >= 8 and new_mark >= old_mark + 0.05
    assert mark_lead_delta <= 0.15
    assert new_slope >= old_slope + 0.04 and new_slope < 0.50
    assert clip_new <= clip_old + 0.03


@pytest.mark.parametrize("preview", [False, True])
def test_legacy_geometry_and_flat_control_unchanged(preview: bool) -> None:
    rgb, _, _ = _scene(96, 72)
    ctx = engine.LookContext(seed=23, preview=preview)
    # The previous implementation's exact seed/warp/grid/lead formula.
    h, w = rgb.shape[:2]
    c = 10 if preview else 14
    yy, xx = np.mgrid[0:h, 0:w]
    px = xx + (ops.value_noise(h, w, 22, np.random.default_rng(23)) - 0.5) * c * 0.8
    py = yy + (ops.value_noise(h, w, 22, np.random.default_rng(26)) - 0.5) * c * 0.8
    keys = np.floor(py / c).astype(np.int32) * (w // c + 8) + np.floor(px / c).astype(np.int32)
    mosaic = engine._glass_cell_palette(rgb, keys)
    border = np.zeros((h, w), dtype=np.float32)
    border[:, 1:] = (keys[:, 1:] != keys[:, :-1]).astype(np.float32)
    border[1:, :] = np.maximum(border[1:, :], (keys[1:, :] != keys[:-1, :]).astype(np.float32))
    expected = ops.adjust_saturation(
        ops.overlay_dark_lines(mosaic, np.clip(ops.box_blur(border, 1) * 1.6, 0, 1), (16, 16, 18), 1.0),
        1.12,
    )
    assert np.array_equal(engine.apply_look(rgb, LEGACY, ctx), expected)

    flat = np.full((72, 96, 3), (80, 120, 150), dtype=np.uint8)
    old_keys, new_keys = _keys(flat, ctx)
    assert np.array_equal(old_keys, new_keys)
    assert np.array_equal(engine.apply_look(flat, LEGACY, ctx), engine.apply_look(flat, EXPERIMENT, ctx))
    floats = rgb.astype(np.float32)
    assert np.array_equal(engine.apply_look(floats, LEGACY, ctx), engine.apply_look(floats, EXPERIMENT, ctx))


def test_experiment_recipe_and_temporal_stability(tmp_path: Path) -> None:
    _, timeline = validate_project_data({
        "look": EXPERIMENT,
        "tracks": [{"id": "v", "type": "video", "clips": [{"type": "color", "duration": 1}]}],
    }, tmp_path, require_assets=False)
    assert timeline.project.look == EXPERIMENT

    rgb, mask, paint = _scene()
    ctx = engine.LookContext(seed=17)
    later = engine.LookContext(seed=17, frame_index=31, time=1.25)
    assert np.array_equal(engine.apply_look(rgb, EXPERIMENT, ctx), engine.apply_look(rgb, EXPERIMENT, later))
    _, first = _keys(rgb, ctx)
    bright = rgb + np.uint8(1)
    _, bright_keys = _keys(bright, later)
    assert np.array_equal(first, bright_keys)
    moved, moved_mask, moved_paint = _scene(shift=1)
    _, second = _keys(moved, later)
    # A changing silhouette can move panes. Away from either input boundary
    # and the moving mark, do not allow widespread unrelated line flicker.
    clean = ~_dilate(_edges(mask) | _edges(moved_mask) | paint | moved_paint, 3)
    changed = float(np.mean(_edges(first)[clean] != _edges(second)[clean]))
    assert changed <= 0.08


def _benchmark(look: str) -> dict[str, float]:
    import resource

    rgb, _, _ = _scene(1920, 1080)
    timings = []
    for _ in range(3):
        start = time.perf_counter()
        engine.apply_look(rgb, look, engine.LookContext(seed=17))
        timings.append(time.perf_counter() - start)
    return {
        "median_seconds": statistics.median(timings),
        "peak_rss_mib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0,
    }


@pytest.mark.skipif(sys.platform != "linux", reason="Linux peak-RSS benchmark")
def test_glass_cpu_rss_diagnostic(capfd: pytest.CaptureFixture) -> None:
    # Separate fresh processes: a prior render's peak RSS cannot hide the next
    # look's memory use. This is a shared-runner diagnostic, not a time gate.
    metrics = {}
    for label, look in (("legacy", LEGACY), ("experimental", EXPERIMENT)):
        result = subprocess.run(
            [sys.executable, str(Path(__file__).resolve()), look],
            check=True, capture_output=True, text=True, timeout=90,
        )
        metrics[label] = json.loads(result.stdout)
    metrics["time_ratio"] = metrics["experimental"]["median_seconds"] / metrics["legacy"]["median_seconds"]
    metrics["rss_ratio"] = metrics["experimental"]["peak_rss_mib"] / metrics["legacy"]["peak_rss_mib"]
    with capfd.disabled():
        print("FRAMEKIT_GLASS_CPU_RSS_1080P " + json.dumps(metrics))
    assert metrics["legacy"]["median_seconds"] > 0
    assert metrics["experimental"]["peak_rss_mib"] > 0


if __name__ == "__main__":
    print(json.dumps(_benchmark(sys.argv[1])))
