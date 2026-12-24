from __future__ import annotations

import base64
from io import BytesIO
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw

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


def test_reference_inspired_fixture_regions_via_real_still_cli(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """Measure broad color/focal separation on the existing synthetic plate.

    This is an output-pixel regression, not an artwork match or aesthetic verdict.
    """
    from framekit.cli import main

    source = _plate()
    src = tmp_path / "synthetic-plate.png"
    Image.fromarray(source).save(src)
    panels = [("Source", Image.fromarray(source))]
    outputs = {}
    for look in ("ukiyoe", "oil-baroque"):
        dest = tmp_path / f"{look}.png"
        assert main(["look", str(src), "--look", look, "-o", str(dest)]) == 0
        with Image.open(dest) as image:
            assert image.size == (96, 64)
            plate = image.convert("RGB")
            outputs[look] = np.asarray(plate, dtype=np.float64)
            panels.append((look, plate))

    # Use interiors well away from the filter's shifted/smoothed boundaries.
    # Hokusai reference: distinctly blue/pale regions, not hue inversion.
    dark = (slice(4, 12), slice(4, 12))
    focal = (slice(22, 34), slice(28, 62))
    blue = outputs["ukiyoe"][dark].mean(axis=(0, 1))
    warm = outputs["ukiyoe"][focal].mean(axis=(0, 1))
    assert blue[2] - blue[0] > 20
    assert warm[0] - blue[0] > 70
    assert warm[0] - warm[2] > 20

    # Caravaggio reference: a warm focal patch should remain brighter than
    # the subdued ground. This simple RGB luma proxy is not calibrated light.
    weights = np.array([0.2126, 0.7152, 0.0722])
    dark_luma = float((outputs["oil-baroque"][dark] @ weights).mean())
    focal_luma = float((outputs["oil-baroque"][focal] @ weights).mean())
    assert focal_luma - dark_luma > 50

    # Inspect the actual fixture/source and decoded look outputs together.
    # Only this generated test plate enters the bounded public CI diagnostic.
    sheet = Image.new("RGB", (96 * len(panels), 84), (20, 20, 20))
    draw = ImageDraw.Draw(sheet)
    for index, (label, panel) in enumerate(panels):
        x = index * 96
        sheet.paste(panel, (x, 0))
        draw.text((x + 3, 66), label, fill=(235, 235, 235))
    buffer = BytesIO()
    sheet.save(buffer, format="PNG", optimize=True)
    png = buffer.getvalue()
    with capfd.disabled():
        print(
            "FRAMEKIT_USABILITY_LOOK_METRICS "
            f"blue_B_minus_R={blue[2] - blue[0]:.2f} "
            f"warm_R_minus_blue_R={warm[0] - blue[0]:.2f} "
            f"warm_R_minus_B={warm[0] - warm[2]:.2f} "
            f"baroque_focal_minus_ground_luma={focal_luma - dark_luma:.2f}"
        )
        if len(png) <= 32768:
            print("FRAMEKIT_USABILITY_LOOK_PNG_BASE64=" + base64.b64encode(png).decode("ascii"))
        else:
            print("FRAMEKIT_USABILITY_LOOK_PNG_OMITTED size_over_32768")
