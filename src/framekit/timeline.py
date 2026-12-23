"""Multi-track timeline resolution: placement, cuts, and xfade overlaps."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from framekit.errors import AssetError, CompileError
from framekit.ffmpeg import probe_duration
from framekit.models import Clip, Project, Track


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
        if not self.clips:
            return 0.0
        return max(item.end for item in self.clips)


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
            start = previous.end - previous.transition_duration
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
        if not src:
            continue
        path = resolve_asset(timeline.project_dir, src)
        if not path.exists():
            missing.append(str(path))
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
    """Return clips paired with the outgoing xfade duration used after each clip."""
    plan: list[tuple[ResolvedClip, float]] = []
    for index, item in enumerate(clips):
        fade = 0.0
        if index < len(clips) - 1:
            nxt = clips[index + 1]
            overlap = item.end - nxt.start
            requested = item.transition_duration
            if requested > 0 and overlap > 0.01:
                fade = min(requested, overlap, item.duration - 0.04, nxt.duration - 0.04)
            elif requested > 0 and abs(overlap) <= 0.01:
                fade = min(requested, item.duration - 0.04, nxt.duration - 0.04)
        plan.append((item, max(0.0, fade)))
    return plan
