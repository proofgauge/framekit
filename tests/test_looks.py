from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from framekit.errors import FramekitError
from framekit.looks.engine import LOOK_NAMES, apply_look, normalize_look
from framekit.looks.ops import kuwahara
from framekit.weather import apply_weather, apply_wetness


def _plate(width: int = 96, height: int = 64) -> np.ndarray:
    yy, xx = np.mgrid[0:height, 0:width]
    rgb = np.zeros((height, width, 3), dtype=np.uint8)
    rgb[..., 0] = (40 + xx * 1.6).clip(0, 255)
    rgb[..., 1] = (70 + yy * 2.1).clip(0, 255)
    rgb[..., 2] = (110 + (xx + yy) * 0.6).clip(0, 255)
    rgb[16:40, 20:70] = (210, 170, 120)
    return rgb


def test_normalize_look_aliases() -> None:
    assert normalize_look("ukiyo-e") == "ukiyoe"
    assert normalize_look("cinema") == "cinema"
    with pytest.raises(FramekitError):
        normalize_look("not-a-look")


@pytest.mark.parametrize("name", LOOK_NAMES)
def test_each_look_preserves_shape(name: str) -> None:
    src = _plate()
    out = apply_look(src, name)
    assert out.shape == src.shape
    assert out.dtype == np.uint8
    assert not np.array_equal(out, src) or name == "photoreal"


def test_looks_are_visually_distinct() -> None:
    src = _plate()
    means = {name: apply_look(src, name).mean() for name in LOOK_NAMES}
    assert means["dessin-charcoal"] < means["photoreal"]
    assert abs(means["ukiyoe"] - means["oil-baroque"]) > 1.0


def test_ukiyoe_quantizes_palette() -> None:
    from framekit.looks.ops import quantize_palette
    from framekit.looks.palettes import UKIYOE

    src = _plate()
    quantized = quantize_palette(src, UKIYOE)
    unique_q = np.unique(quantized.reshape(-1, 3), axis=0)
    assert len(unique_q) <= len(UKIYOE)
    out = apply_look(src, "ukiyoe")
    src_unique = len(np.unique(src.reshape(-1, 3), axis=0))
    out_unique = len(np.unique(out.reshape(-1, 3), axis=0))
    assert out_unique < src_unique


def test_kuwahara_smooths_noise() -> None:
    rng = np.random.default_rng(0)
    src = _plate()
    noisy = np.clip(src.astype(np.int16) + rng.integers(-18, 19, src.shape), 0, 255).astype(np.uint8)
    smooth = kuwahara(noisy, radius=2)
    assert smooth.std() < noisy.std()


def test_wetness_raises_contrast() -> None:
    src = _plate()
    wet = apply_wetness(src, 0.8)
    assert wet.std() > src.std() * 0.95
    assert wet.mean() < src.mean()


def test_rain_adds_bright_streaks() -> None:
    src = np.full((80, 120, 3), 40, dtype=np.uint8)
    rained = apply_weather(src, rain=0.8, wind_angle=24, wind_strength=0.6, wetness=0.4)
    assert rained.mean() > src.mean()
    assert rained.max() > 80


def test_contact_sheet_and_image_look(tmp_path: Path, assets_dir: Path) -> None:
    from framekit.cli import main

    sheet = tmp_path / "sheet.png"
    assert main(["look-sheet", str(assets_dir / "photo_a.png"), "-o", str(sheet)]) == 0
    assert sheet.exists()
    with Image.open(sheet) as image:
        assert image.size[0] >= 960
        assert image.size[1] >= 200

    out = tmp_path / "ukiyoe.png"
    assert main(["look", str(assets_dir / "photo_a.png"), "--look", "ukiyoe", "-o", str(out)]) == 0
    assert out.exists()
