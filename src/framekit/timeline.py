"""Multi-track timeline resolution: placement, cuts, and xfade overlaps."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from framekit.errors import AssetError, CompileError
from framekit.ffmpeg import probe_duration
from framekit.models import Clip, Project, Track

VISUAL_CLIP_TYPES = {"video", "image", "color"}
_TIME_EPSILON = 1e-8


@dataclass
class ResolvedClip:
    clip: Clip
    track_id: str
    track_type: str
    start: float
    duration: float
    source_duration: float | None = None

    @property
    def end(self) -> float:
        return self.start + self.duration

    @property
    def effective_start(self) -> float:
        """Program time after the audio sync shift; nominal placement stays unchanged."""
        if self.track_type == "audio" and self.clip.type == "audio":
            return self.start + self.clip.offset
        return self.start

    @property
    def effective_end(self) -> float:
        return self.effective_start + self.duration

    def intersects_project(self, duration: float) -> bool:
        """Whether any of the shifted clip lies within the half-open program interval."""
        return self.effective_end > 0.0 and self.effective_start < duration

    @property
    def transition_duration(self) -> float:
        trans = self.clip.transition_out
        if trans is None or trans.type != "xfade" or trans.duration <= 0:
            return 0.0
        return min(trans.duration, max(0.0, self.duration - 0.04))


@dataclass
class ResolvedTrack:
    track: Track
    clips: list[ResolvedClip] = field(default_factory=list)

    @property
    def end(self) -> float:
        # Audio offsets change the audible extent, not the sequential placement cursor.
        return max(0.0, max((item.effective_end for item in self.clips), default=0.0))


@dataclass
class Timeline:
    project: Project
    tracks: list[ResolvedTrack]
    duration: float
    project_dir: Path

    def tracks_of(self, track_type: str) -> list[ResolvedTrack]:
        return [track for track in self.tracks if track.track.type == track_type]

    def all_clips(self) -> list[ResolvedClip]:
        clips: list[ResolvedClip] = []
        for track in self.tracks:
            clips.extend(track.clips)
        return clips


def resolve_asset(project_dir: Path, src: str) -> Path:
    path = Path(src)
    if not path.is_absolute():
        path = (project_dir / path).resolve()
    return path


def _clip_duration(clip: Clip, project_dir: Path, probe_media: bool) -> tuple[float, float | None]:
    source_duration: float | None = None
    if clip.duration is not None:
        if clip.src and clip.type in {"video", "audio"} and probe_media:
            asset = resolve_asset(project_dir, clip.src)
            if asset.exists():
                source_duration = probe_duration(asset)
        return clip.duration, source_duration

    if clip.type in {"image", "color", "title", "lower_third"}:
        return 3.0, None

    if not clip.src:
        raise CompileError(f"{clip.type} clip is missing src and duration")
    if not probe_media:
        raise CompileError(f"{clip.type} clip '{clip.src}' needs an explicit duration")
    asset = resolve_asset(project_dir, clip.src)
    if not asset.exists():
        raise AssetError(f"Media not found: {asset}")
    source_duration = probe_duration(asset)
    remaining = source_duration - clip.in_point
    if remaining <= 0:
        raise CompileError(f"Clip in-point {clip.in_point} exceeds duration of {asset}")
    return remaining, source_duration


def _place_track(
    track: Track,
    project_dir: Path,
    probe_media: bool,
) -> ResolvedTrack:
    resolved = ResolvedTrack(track=track)
    cursor = 0.0
    previous: ResolvedClip | None = None
    for clip in track.clips:
        duration, source_duration = _clip_duration(clip, project_dir, probe_media)
        if clip.start is not None:
            start = clip.start
        elif previous is None:
            start = 0.0
        else:
            overlap = previous.transition_duration
            if (
                track.type == "video" and previous.clip.type in VISUAL_CLIP_TYPES
                and clip.type in VISUAL_CLIP_TYPES
            ):
                # Do not place a short incoming clip earlier than a legal fade
                # can start. The compiler must use this exact resolved overlap.
                overlap = min(overlap, max(0.0, duration - 0.04))
            start = previous.end - overlap
        item = ResolvedClip(
            clip=clip,
            track_id=track.id,
            track_type=track.type,
            start=start,
            duration=duration,
            source_duration=source_duration,
        )
        if item.transition_duration >= duration:
            raise CompileError(
                f"Transition on clip {clip.id or clip.src or clip.text} is longer than the clip"
            )
        resolved.clips.append(item)
        previous = item
        cursor = max(cursor, item.end)
    return resolved


def build_timeline(
    project: Project,
    project_dir: str | Path,
    *,
    probe_media: bool = True,
    require_assets: bool = True,
) -> Timeline:
    root = Path(project_dir)
    tracks = [_place_track(track, root, probe_media) for track in project.tracks]
    for track in tracks:
        if track.track.type == "video":
            for item in track.clips:
                if item.clip.type not in VISUAL_CLIP_TYPES | {"title", "lower_third"}:
                    raise CompileError(
                        f"Unsupported clip type {item.clip.type!r} on video track {item.track_id!r}"
                    )
            sequential_xfade_plan([item for item in track.clips if item.clip.type in VISUAL_CLIP_TYPES])
    computed = max((track.end for track in tracks), default=0.0)
    duration = project.duration if project.duration is not None else computed
    if duration <= 0:
        raise CompileError("Timeline duration must be greater than zero")

    timeline = Timeline(project=project, tracks=tracks, duration=duration, project_dir=root)
    if require_assets:
        validate_assets(timeline)
    return timeline


def validate_assets(timeline: Timeline) -> None:
    missing: list[str] = []
    for item in timeline.all_clips():
        src = item.clip.src
        if src:
            path = resolve_asset(timeline.project_dir, src)
            if not path.exists():
                missing.append(str(path))
        # A color clip may apply a LUT without a source file. Validate the
        # declared LUT independently, including clips outside a hard duration.
        if item.clip.grade and item.clip.grade.lut:
            lut = resolve_asset(timeline.project_dir, item.clip.grade.lut)
            if not lut.exists():
                missing.append(str(lut))
    if timeline.project.grade and timeline.project.grade.lut:
        lut = resolve_asset(timeline.project_dir, timeline.project.grade.lut)
        if not lut.exists():
            missing.append(str(lut))
    if timeline.project.subtitles:
        sub = resolve_asset(timeline.project_dir, timeline.project.subtitles.src)
        if not sub.exists():
            missing.append(str(sub))
    if missing:
        raise AssetError("Missing assets:\n  " + "\n  ".join(missing))


def sequential_xfade_plan(clips: list[ResolvedClip]) -> list[tuple[ResolvedClip, float]]:
    """Use the actual overlap; reject placement that cannot form an ordered two-clip fade."""
    plan: list[tuple[ResolvedClip, float]] = []
    for index, item in enumerate(clips):
        fade = 0.0
        if index < len(clips) - 1:
            nxt = clips[index + 1]
            name = nxt.clip.id or nxt.clip.src or nxt.clip.type
            if nxt.start < item.start - _TIME_EPSILON:
                raise CompileError(f"Visual clip {name!r} in track {nxt.track_id!r} starts out of order")
            overlap = item.end - nxt.start
            if overlap > _TIME_EPSILON:
                allowed = max(0.0, min(item.transition_duration, nxt.duration - 0.04))
                if allowed <= _TIME_EPSILON or overlap > allowed + _TIME_EPSILON:
                    raise CompileError(
                        f"Visual clip {name!r} in track {nxt.track_id!r} overlaps by "
                        f"{overlap:.4f}s without a matching xfade (maximum {allowed:.4f}s)"
                    )
                if index > 0 and nxt.start < clips[index - 1].end - _TIME_EPSILON:
                    raise CompileError(f"Three-way visual overlap in track {nxt.track_id!r} is unsupported")
                fade = overlap
            # A positive gap or exact contact always wins over transition_out:
            # explicit starts must never be shortened by a synthetic fade.
        plan.append((item, fade))
    return plan
