"""Box-filter arithmetic must not introduce position-dependent tone errors."""

from __future__ import annotations

import numpy as np
import pytest

from framekit.looks.ops import box_blur


def _reference(image: np.ndarray, radius: int) -> np.ndarray:
    pad = [(radius, radius), (radius, radius)] + [(0, 0)] * (image.ndim - 2)
    padded = np.pad(image.astype(np.float64), pad, mode="edge")
    out = np.zeros_like(image, dtype=np.float64)
    height, width = image.shape[:2]
    kernel = 2 * radius + 1
    for y in range(kernel):
        for x in range(kernel):
            out += padded[y:y + height, x:x + width]
    return (out / kernel**2).astype(np.float32)


def _old_scalar_integral(image: np.ndarray, radius: int) -> np.ndarray:
    kernel = 2 * radius + 1
    padded = np.pad(image.astype(np.float32), radius, mode="edge")
    integral = np.cumsum(np.cumsum(np.pad(padded, ((1, 0), (1, 0))), axis=0), axis=1)
    return (
        integral[kernel:, kernel:]
        - integral[:-kernel, kernel:]
        - integral[kernel:, :-kernel]
        + integral[:-kernel, :-kernel]
    ) / float(kernel**2)


@pytest.mark.parametrize("shape", [(5, 7), (5, 7, 3), (1, 9), (8, 1, 3)])
@pytest.mark.parametrize("radius", [1, 3, 7])
def test_box_blur_matches_direct_float64_mean(shape, radius: int) -> None:
    rng = np.random.default_rng(31)
    image = rng.uniform(-0.1, 1.1, shape).astype(np.float32)
    expected = _reference(image, radius)
    actual = box_blur(image, radius)
    assert actual.shape == image.shape
    assert actual.dtype == np.float32
    np.testing.assert_allclose(actual, expected, rtol=0, atol=2e-7)


def test_box_blur_zero_radius_keeps_input() -> None:
    image = np.zeros((3, 5, 3), dtype=np.uint8)
    assert box_blur(image, 0) is image


def test_large_constant_field_preserves_tone(capfd: pytest.CaptureFixture) -> None:
    image = np.full((1080, 1920), 0.37, dtype=np.float32)
    expected = float(image[0, 0])
    actual = box_blur(image, 1)
    previous = _old_scalar_integral(image, 1)
    error_old = float(np.max(np.abs(previous - expected)))
    error_new = float(np.max(np.abs(actual - expected)))
    assert error_new <= 1e-7
    # Report the measured previous error; don't assume a specific platform's
    # prefix accumulation behavior or performance.
    with capfd.disabled():
        print(f"FRAMEKIT_BLUR_CONSTANT_ERROR old={error_old:.8f} new={error_new:.8f}")


def test_large_gradient_matches_local_mean() -> None:
    height, width = 720, 1280
    y, x = np.ogrid[:height, :width]
    image = (0.12 + y / (height * 4) + x / (width * 2)).astype(np.float32)
    actual = box_blur(image, 3)
    for row, col in [(0, 0), (31, 127), (127, 128), (128, 129),
                     (height // 2, width // 2), (height-1, width-1)]:
        rows = np.clip(np.arange(row-3, row+4), 0, height-1)
        cols = np.clip(np.arange(col-3, col+4), 0, width-1)
        expected = image[np.ix_(rows, cols)].mean(dtype=np.float64)
        assert float(actual[row, col]) == pytest.approx(expected, abs=2e-7)
