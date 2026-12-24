"""Exact nearest-palette regression cases, including unsigned RGB extremes."""

from __future__ import annotations

import numpy as np

from framekit.looks.ops import quantize_palette


def _reference(rgb: np.ndarray, palette: np.ndarray) -> np.ndarray:
    delta = rgb.astype(np.int64)[..., None, :] - palette.astype(np.int64)
    distance = np.sum(delta ** 2, axis=-1, dtype=np.int64)
    return palette[np.argmin(distance, axis=-1)]


def test_palette_exact_black_white_and_saturated_colors() -> None:
    palette = np.array(
        [(0, 0, 0), (255, 255, 255), (255, 0, 0), (0, 255, 0),
         (0, 0, 255), (255, 255, 0), (0, 255, 255), (255, 0, 255)],
        dtype=np.uint8,
    )
    rgb = palette.reshape(2, 4, 3)
    # Every input is already in the palette: an opposite color must never win.
    np.testing.assert_array_equal(quantize_palette(rgb, palette), rgb)
    np.testing.assert_array_equal(quantize_palette(rgb, palette), _reference(rgb, palette))


def test_palette_equal_distance_prefers_first_entry() -> None:
    palette = np.array([(0, 2, 3), (2, 2, 3)], dtype=np.uint8)
    rgb = np.array([[[1, 2, 3]]], dtype=np.uint8)
    for colors in (palette, palette[::-1]):
        actual = quantize_palette(rgb, colors)
        np.testing.assert_array_equal(actual, colors[0].reshape(1, 1, 3))


def test_random_palette_matches_int64_distance_oracle() -> None:
    rng = np.random.default_rng(21)
    rgb = rng.integers(0, 256, size=(17, 19, 3), dtype=np.uint8)
    palette = rng.integers(0, 256, size=(13, 3), dtype=np.uint8)
    inputs = (rgb, rgb[::-1, ::2])
    for view in inputs:
        actual = quantize_palette(view, palette)
        assert actual.shape == view.shape
        assert actual.dtype == np.uint8
        np.testing.assert_array_equal(actual, _reference(view, palette))


def test_palette_exact_across_chunk_boundary() -> None:
    palette = np.array([(0, 0, 0), (255, 255, 255)], dtype=np.uint8)
    rgb = np.zeros((1, 65538, 3), dtype=np.uint8)
    rgb[:, ::2] = 255
    np.testing.assert_array_equal(quantize_palette(rgb, palette), rgb)


def test_palette_delta_181_and_182_straddle_int16_square_limit() -> None:
    # 181**2 fits int16; 182**2 overflows it. Test both subtraction signs
    # and palette orders so an overflow cannot masquerade as a tie.
    for pixel, nearer, farther in (
        ((0, 20, 30), (181, 20, 30), (182, 20, 30)),
        ((255, 20, 30), (74, 20, 30), (73, 20, 30)),
    ):
        rgb = np.array([[pixel]], dtype=np.uint8)
        colors = np.array([nearer, farther], dtype=np.uint8)
        expected = np.array([[nearer]], dtype=np.uint8)
        for palette in (colors, colors[::-1]):
            actual = quantize_palette(rgb, palette)
            np.testing.assert_array_equal(actual, expected)
            np.testing.assert_array_equal(actual, _reference(rgb, palette))
