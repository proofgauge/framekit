"""Exact-color regression and bounded diagnostic for the glass-cell speedup."""

from __future__ import annotations

import base64
import io
import time
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from framekit.looks import engine, palettes


def _old_palette(rgb: np.ndarray, keys: np.ndarray) -> np.ndarray:
    flat = rgb.reshape(-1, 3).astype(np.float32)
    key_flat = keys.reshape(-1)
    out = np.zeros_like(flat)
    for key in np.unique(key_flat):
        mask = key_flat == key
        mean = flat[mask].mean(axis=0)
        snapped = palettes.STAINED_GLASS[
            np.argmin(np.sum((palettes.STAINED_GLASS.astype(np.float32) - mean) ** 2, axis=1))
        ]
        out[mask] = snapped
    return out.reshape(rgb.shape).astype(np.uint8)


@pytest.mark.parametrize("shape", [(1, 1), (17, 29), (64, 97)])
@pytest.mark.parametrize("seed", [1, 23])
def test_grouped_glass_palette_matches_previous_algorithm(shape, seed: int) -> None:
    rng = np.random.default_rng(seed)
    rgb = rng.integers(0, 256, (*shape, 3), dtype=np.uint8)
    yy, xx = np.indices(shape)
    keys = (yy // 5) * 100 + xx // 7 - 10
    assert np.array_equal(engine._glass_cell_palette(rgb, keys), _old_palette(rgb, keys))


def test_grouped_palette_preserves_float_input_and_palette_ties() -> None:
    rgb = np.array([[[24.25, 19.75, 20.5], [255.0, 128.0, 0.0]]], dtype=np.float32)
    keys = np.array([[0, 1]])
    assert np.array_equal(engine._glass_cell_palette(rgb, keys), _old_palette(rgb, keys))
    # Entries 0 and 7 are equally nearest to their mean, with no closer entry.
    a, b = palettes.STAINED_GLASS[0], palettes.STAINED_GLASS[7]
    rgb = np.array([[a, b]], dtype=np.uint8)
    keys = np.array([[0, 0]])
    result = engine._glass_cell_palette(rgb, keys)
    assert np.array_equal(result, _old_palette(rgb, keys))
    assert np.all(result == a)


@pytest.mark.parametrize("preview", [True, False])
def test_complete_look_matches_previous_output(
    assets_dir: Path, monkeypatch: pytest.MonkeyPatch, preview: bool,
) -> None:
    with Image.open(assets_dir / "photo_a.png") as img:
        src = np.array(img.convert("RGB").resize((160, 96)))
    ctx = engine.LookContext(seed=17, preview=preview)
    current = engine.apply_look(src, "church-stained-glass", ctx)
    monkeypatch.setattr(engine, "_glass_cell_palette", _old_palette)
    previous = engine.apply_look(src, "church-stained-glass", ctx)
    assert np.array_equal(current, previous)


def test_glass_grouping_diagnostic(assets_dir: Path, capfd: pytest.CaptureFixture) -> None:
    # Existing generated test plate only. No work of art is copied into the project.
    with Image.open(assets_dir / "photo_a.png") as img:
        src = np.array(img.convert("RGB").resize((256, 144)))
    yy, xx = np.indices(src.shape[:2])
    keys = (yy // 14) * 100 + xx // 14
    t0 = time.perf_counter()
    previous = _old_palette(src, keys)
    t1 = time.perf_counter()
    current = engine._glass_cell_palette(src, keys)
    t2 = time.perf_counter()
    assert np.array_equal(previous, current)

    # Diagnostic full-look output is reviewed by a human, not a historical fidelity claim.
    look = engine.apply_look(src, "church-stained-glass", engine.LookContext(seed=17))
    sheet = Image.fromarray(np.concatenate([src, look], axis=1))
    sheet.thumbnail((320, 144))
    buffer = io.BytesIO()
    sheet.save(buffer, format="PNG", optimize=True)
    encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
    # Keep public CI logs bounded; no private inputs.
    assert len(encoded) <= 100_000
    with capfd.disabled():
        print(f"FRAMEKIT_GLASS_PALETTE_TIMING old={t1-t0:.6f}s grouped={t2-t1:.6f}s")
        print("FRAMEKIT_GLASS_DIAGNOSTIC_PNG " + encoded)
