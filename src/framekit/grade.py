"""Color grading: exposure, contrast, LUT, vignette, grain, and built-in presets."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from framekit.ffmpeg import quote_filter_path
from framekit.models import GradeSpec


@dataclass(frozen=True)
class ResolvedGrade:
    exposure: float = 0.0
    contrast: float = 1.0
    saturation: float = 1.0
    gamma: float = 1.0
    brightness: float = 0.0
    vignette: float = 0.0
    grain: float = 0.0
    temperature: float | None = None
    lut: str | None = None
    sharpen: float = 0.0
    colorbalance: str | None = None
    preset: str | None = None


PRESETS: dict[str, ResolvedGrade] = {
    "cinematic": ResolvedGrade(
        exposure=-0.04,
        contrast=1.14,
        saturation=0.86,
        gamma=0.96,
        vignette=0.38,
        grain=0.10,
        sharpen=0.25,
        colorbalance="rs=-0.02:gs=-0.01:bs=0.04:rh=0.03:bh=-0.03",
        preset="cinematic",
    ),
    "warm_film": ResolvedGrade(
        exposure=0.03,
        contrast=1.08,
        saturation=1.06,
        gamma=1.03,
        vignette=0.26,
        grain=0.14,
        temperature=5400,
        sharpen=0.15,
        colorbalance="rs=0.06:gs=0.02:bs=-0.05:rm=0.04:bm=-0.03",
        preset="warm_film",
    ),
    "teal_orange": ResolvedGrade(
        exposure=0.0,
        contrast=1.16,
        saturation=1.08,
        gamma=0.98,
        vignette=0.22,
        grain=0.06,
        sharpen=0.3,
        colorbalance="rs=-0.06:bs=0.08:rh=0.08:gh=0.02:bh=-0.07",
        preset="teal_orange",
    ),
    "clean_photo": ResolvedGrade(
        exposure=0.02,
        contrast=1.06,
        saturation=1.04,
        gamma=1.0,
        vignette=0.08,
        grain=0.0,
        sharpen=0.35,
        preset="clean_photo",
    ),
    "monochrome_noir": ResolvedGrade(
        exposure=-0.06,
        contrast=1.32,
        saturation=0.0,
        gamma=0.90,
        vignette=0.52,
        grain=0.16,
        sharpen=0.2,
        preset="monochrome_noir",
    ),
}


def _pick(override: float | None, base: float) -> float:
    return base if override is None else override


def resolve_grade(spec: GradeSpec | None) -> ResolvedGrade | None:
    if spec is None:
        return None
    base = PRESETS.get(spec.preset, ResolvedGrade()) if spec.preset else ResolvedGrade()
    lut = spec.lut if spec.lut is not None else base.lut
    temperature = spec.temperature if spec.temperature is not None else base.temperature
    resolved = ResolvedGrade(
        exposure=_pick(spec.exposure, base.exposure),
        contrast=_pick(spec.contrast, base.contrast),
        saturation=_pick(spec.saturation, base.saturation),
        gamma=_pick(spec.gamma, base.gamma),
        brightness=_pick(spec.brightness, base.brightness),
        vignette=_pick(spec.vignette, base.vignette),
        grain=_pick(spec.grain, base.grain),
        temperature=temperature,
        lut=lut,
        sharpen=_pick(spec.sharpen, base.sharpen),
        colorbalance=base.colorbalance,
        preset=spec.preset or base.preset,
    )
    if _is_identity(resolved):
        return None
    return resolved


def _is_identity(grade: ResolvedGrade) -> bool:
    return (
        abs(grade.exposure) < 1e-6
        and abs(grade.contrast - 1.0) < 1e-6
        and abs(grade.saturation - 1.0) < 1e-6
        and abs(grade.gamma - 1.0) < 1e-6
        and abs(grade.brightness) < 1e-6
        and grade.vignette <= 0
        and grade.grain <= 0
        and grade.temperature is None
        and not grade.lut
        and grade.sharpen <= 0
        and not grade.colorbalance
    )


def grade_filters(
    spec: GradeSpec | None,
    *,
    lut_path: Path | None = None,
    preview: bool = False,
) -> list[str]:
    grade = resolve_grade(spec)
    if grade is None:
        return []
    filters: list[str] = []
    if abs(grade.exposure) > 1e-6:
        filters.append(f"exposure=exposure={grade.exposure:.4f}")
    eq_needed = (
        abs(grade.contrast - 1.0) > 1e-6
        or abs(grade.saturation - 1.0) > 1e-6
        or abs(grade.gamma - 1.0) > 1e-6
        or abs(grade.brightness) > 1e-6
    )
    if eq_needed:
        filters.append(
            "eq="
            f"contrast={grade.contrast:.4f}:"
            f"saturation={grade.saturation:.4f}:"
            f"gamma={grade.gamma:.4f}:"
            f"brightness={grade.brightness:.4f}"
        )
    if grade.colorbalance:
        filters.append(f"colorbalance={grade.colorbalance}")
    if grade.temperature is not None:
        filters.append(f"colortemperature=temperature={grade.temperature:.1f}")
    if lut_path is not None:
        filters.append(f"lut3d=file={quote_filter_path(lut_path)}:interp=tetrahedral")
    if grade.sharpen > 0 and not preview:
        amount = min(1.5, grade.sharpen)
        filters.append(f"unsharp=5:5:{amount:.3f}:5:5:0.0")
    if grade.vignette > 0:
        # Stronger vignette uses a tighter angle.
        angle = 1.5708 - (grade.vignette * 0.85)
        filters.append(f"vignette=angle={angle:.4f}:mode=forward")
    if grade.grain > 0 and not preview:
        strength = max(1, int(round(grade.grain * 28)))
        filters.append(f"noise=alls={strength}:allf=t+u")
    return filters


def list_presets() -> dict[str, ResolvedGrade]:
    return dict(PRESETS)
