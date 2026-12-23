from pathlib import Path

from framekit.grade import PRESETS, grade_filters, resolve_grade
from framekit.models import GradeSpec


def test_all_builtin_presets_exist() -> None:
    assert set(PRESETS) == {
        "cinematic",
        "warm_film",
        "teal_orange",
        "clean_photo",
        "monochrome_noir",
    }


def test_preset_override_and_filters() -> None:
    spec = GradeSpec(preset="cinematic", saturation=0.5, lut="look.cube")
    resolved = resolve_grade(spec)
    assert resolved is not None
    assert resolved.saturation == 0.5
    filters = grade_filters(spec, lut_path=Path("/tmp/look.cube"))
    joined = ",".join(filters)
    assert "eq=" in joined
    assert "lut3d=" in joined
    assert "vignette=" in joined
    assert "noise=" in joined


def test_preview_skips_grain_and_sharpen() -> None:
    spec = GradeSpec(preset="warm_film")
    filters = ",".join(grade_filters(spec, preview=True))
    assert "noise=" not in filters
    assert "unsharp=" not in filters
