"""Pydantic models for framekit project JSON and YAML recipes."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from framekit.errors import SchemaError
from framekit.looks.engine import LOOK_NAMES, normalize_look

AspectName = Literal["16:9", "9:16", "1:1", "4:5"]
EasingName = Literal["linear", "ease-in-out", "cubic"]
FitMode = Literal["cover", "contain"]
TrackType = Literal["video", "overlay", "text", "audio"]
ClipType = Literal["video", "image", "color", "title", "lower_third", "audio"]
AudioRole = Literal["bgm", "voice", "sfx"]
TransitionKind = Literal["cut", "xfade"]
GradePreset = Literal[
    "cinematic",
    "warm_film",
    "teal_orange",
    "clean_photo",
    "monochrome_noir",
]

ASPECT_PRESETS: dict[str, tuple[int, int]] = {
    "16:9": (1920, 1080),
    "9:16": (1080, 1920),
    "1:1": (1080, 1080),
    "4:5": (1080, 1350),
}

XFADE_TRANSITIONS = (
    "fade",
    "wipeleft",
    "wiperight",
    "wipeup",
    "wipedown",
    "slideleft",
    "slideright",
    "slideup",
    "slidedown",
    "circlecrop",
    "rectcrop",
    "distance",
    "fadeblack",
    "fadewhite",
    "radial",
    "smoothleft",
    "smoothright",
    "smoothup",
    "smoothdown",
    "circleopen",
    "circleclose",
    "vertopen",
    "vertclose",
    "horzopen",
    "horzclose",
    "dissolve",
    "pixelize",
    "diagtl",
    "diagtr",
    "diagbl",
    "diagbr",
    "hlslice",
    "hrslice",
    "vuslice",
    "vdslice",
    "hblur",
    "fadegrays",
    "wipetl",
    "wipetr",
    "wipebl",
    "wipebr",
    "squeezeh",
    "squeezev",
    "zoomin",
)


class FramekitModel(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True, allow_inf_nan=False)


class CameraPose(FramekitModel):
    x: float = Field(default=0.5, ge=0.0, le=1.0)
    y: float = Field(default=0.5, ge=0.0, le=1.0)
    zoom: float = Field(default=1.0, ge=1.0, le=8.0)


class CameraKeyframe(FramekitModel):
    t: float = Field(ge=0.0, le=1.0, description="Normalized time within the clip")
    x: float = Field(default=0.5, ge=0.0, le=1.0)
    y: float = Field(default=0.5, ge=0.0, le=1.0)
    zoom: float = Field(default=1.0, ge=1.0, le=8.0)
    easing: EasingName = "ease-in-out"


class CameraMove(FramekitModel):
    type: Literal["static", "kenburns", "pan", "zoom"] = "kenburns"
    from_pose: CameraPose = Field(default_factory=CameraPose, alias="from")
    to_pose: CameraPose = Field(default_factory=lambda: CameraPose(zoom=1.12), alias="to")
    easing: EasingName = "ease-in-out"
    keyframes: list[CameraKeyframe] = Field(default_factory=list)


class GradeSpec(FramekitModel):
    preset: GradePreset | None = None
    exposure: float | None = Field(default=None, ge=-3.0, le=3.0)
    contrast: float | None = Field(default=None, ge=0.0, le=3.0)
    saturation: float | None = Field(default=None, ge=0.0, le=3.0)
    gamma: float | None = Field(default=None, ge=0.1, le=3.0)
    brightness: float | None = Field(default=None, ge=-1.0, le=1.0)
    vignette: float | None = Field(default=None, ge=0.0, le=1.0)
    grain: float | None = Field(default=None, ge=0.0, le=1.0)
    temperature: float | None = Field(default=None, ge=1000.0, le=12000.0)
    lut: str | None = None
    sharpen: float | None = Field(default=None, ge=0.0, le=2.0)


class TransitionSpec(FramekitModel):
    type: TransitionKind = "xfade"
    name: str = "fade"
    duration: float = Field(default=0.5, ge=0.0, le=5.0)

    @field_validator("name")
    @classmethod
    def _check_name(cls, value: str) -> str:
        if value not in XFADE_TRANSITIONS:
            raise ValueError(f"Unknown xfade transition: {value}")
        return value


class TextStyle(FramekitModel):
    font: str | None = None
    font_size: int | None = Field(default=None, ge=8, le=400)
    color: str = "#FFFFFF"
    outline: str = "#000000"
    outline_width: float = Field(default=2.0, ge=0.0, le=12.0)
    box: bool = False
    box_color: str = "#000000AA"
    align: Literal["left", "center", "right"] = "center"
    margin_v: int = Field(default=64, ge=0, le=800)
    fade: float = Field(default=0.2, ge=0.0, le=2.0)


class SubtitleStyle(FramekitModel):
    font: str | None = None
    font_size: int = Field(default=42, ge=8, le=200)
    color: str = "#FFFFFF"
    outline: str = "#000000"
    outline_width: float = Field(default=2.4, ge=0.0, le=12.0)
    margin_v: int = Field(default=56, ge=0, le=800)
    align: Literal["left", "center", "right"] = "center"


class SubtitleSpec(FramekitModel):
    src: str
    burn_in: bool = True
    offset: float = 0.0
    style: SubtitleStyle = Field(default_factory=SubtitleStyle)


class WeatherSpec(FramekitModel):
    rain: float = Field(default=0.0, ge=0.0, le=1.0)
    rain_intensity: float | None = Field(default=None, ge=0.0, le=1.0)
    wind_angle: float = Field(default=14.0, ge=-80.0, le=80.0)
    wind_strength: float = Field(default=0.35, ge=0.0, le=1.0)
    wind: float | None = Field(default=None, ge=0.0, le=1.0)
    wetness: float = Field(default=0.0, ge=0.0, le=1.0)

    @model_validator(mode="after")
    def _aliases(self) -> WeatherSpec:
        if self.rain_intensity is not None:
            self.rain = self.rain_intensity
        if self.wind is not None:
            self.wind_strength = self.wind
        return self

    @property
    def rain_amount(self) -> float:
        return self.rain


class AudioMixSpec(FramekitModel):
    normalize: bool = True
    loudness: float = Field(default=-14.0, ge=-70.0, le=-5.0)
    true_peak: float = Field(default=-1.5, ge=-9.0, le=0.0)
    lra: float = Field(default=11.0, ge=1.0, le=50.0)
    sample_rate: int = Field(default=48000, ge=8000, le=192000)
    two_pass: bool = True


class Clip(FramekitModel):
    id: str | None = None
    type: ClipType
    src: str | None = None
    start: float | None = Field(default=None, ge=0.0)
    duration: float | None = Field(default=None, gt=0.0)
    in_point: float = Field(default=0.0, ge=0.0, alias="in")
    fit: FitMode = "cover"
    camera: CameraMove | None = None
    grade: GradeSpec | None = None
    transition_out: TransitionSpec | None = None
    text: str | None = None
    subtitle: str | None = None
    style: TextStyle | None = None
    color: str = "#101010"
    volume: float = Field(default=1.0, ge=0.0, le=4.0)
    fade_in: float = Field(default=0.0, ge=0.0)
    fade_out: float = Field(default=0.0, ge=0.0)
    role: AudioRole | None = None
    duck: bool | None = None
    offset: float = 0.0
    x: float | None = None
    y: float | None = None
    opacity: float = Field(default=1.0, ge=0.0, le=1.0)

    @model_validator(mode="after")
    def _require_fields(self) -> Clip:
        if self.type in {"video", "image", "audio"} and not self.src:
            raise ValueError(f"{self.type} clip requires src")
        if self.type in {"title", "lower_third"} and not self.text:
            raise ValueError(f"{self.type} clip requires text")
        if self.type == "image" and self.duration is None:
            self.duration = 3.0
        if self.type == "color" and self.duration is None:
            self.duration = 3.0
        if self.type in {"title", "lower_third"} and self.duration is None:
            self.duration = 3.0
        if self.type == "audio" and self.role is None:
            self.role = "sfx"
        return self


class Track(FramekitModel):
    id: str
    type: TrackType
    clips: list[Clip] = Field(default_factory=list)


class Project(FramekitModel):
    name: str = "untitled"
    aspect: AspectName = "16:9"
    width: int | None = Field(default=None, ge=16, le=7680)
    height: int | None = Field(default=None, ge=16, le=7680)
    fps: float = Field(default=30.0, gt=0.0, le=120.0)
    background: str = "#000000"
    duration: float | None = Field(default=None, gt=0.0)
    tracks: list[Track] = Field(default_factory=list)
    grade: GradeSpec | None = None
    subtitles: SubtitleSpec | None = None
    audio: AudioMixSpec = Field(default_factory=AudioMixSpec)
    font: str | None = None
    look: str | None = None
    weather: WeatherSpec | None = None

    @field_validator("look")
    @classmethod
    def _check_look(cls, value: str | None) -> str | None:
        if value is None:
            return None
        resolved = normalize_look(value)
        if resolved not in LOOK_NAMES:
            raise ValueError(f"Unknown look: {value}")
        return resolved

    @model_validator(mode="after")
    def _resolve_canvas(self) -> Project:
        preset_w, preset_h = ASPECT_PRESETS[self.aspect]
        if self.width is None:
            self.width = preset_w
        if self.height is None:
            self.height = preset_h
        if not self.tracks:
            raise ValueError("Project must contain at least one track")
        return self

    @property
    def canvas(self) -> tuple[int, int]:
        assert self.width is not None and self.height is not None
        return self.width, self.height


def load_project_dict(data: dict[str, Any]) -> Project:
    try:
        return Project.model_validate(data)
    except Exception as exc:  # pydantic.ValidationError
        raise SchemaError(str(exc)) from exc


def load_project(path: str | Path) -> Project:
    from framekit.recipe import load_recipe_dict

    return load_project_dict(load_recipe_dict(path))
