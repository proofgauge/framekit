"""Compile a project timeline into a reproducible FFmpeg filter_complex graph."""

from __future__ import annotations

import math
import tempfile
import warnings
from dataclasses import dataclass, field, replace
from pathlib import Path
from uuid import uuid4

from PIL import Image

from framekit.audio import (
    AudioInput,
    build_audio_graph,
    loudnorm_apply_suffix,
    loudnorm_measure_suffix,
    parse_loudnorm_stats,
)
from framekit.camera import camera_zoompan_filter, is_static
from framekit.delivery import check_output_target, require_output, staged_delivery
from framekit.errors import CompileError, RenderError
from framekit.ffmpeg import (
    ffprobe_json,
    format_command,
    quote_filter_path,
    run_command,
    which_ffmpeg,
)
from framekit.fonts import find_font
from framekit.grade import grade_filters
from framekit.models import Project
from framekit.subtitles import load_cues, shift_cues, write_ass
from framekit.timeline import (
    VISUAL_CLIP_TYPES,
    ResolvedClip,
    Timeline,
    build_timeline,
    resolve_asset,
    sequential_xfade_plan,
)
from framekit.titles import collect_title_cues, write_titles_ass
from framekit.validate import validate_project_file
from framekit.verify import verify_render

# Retain the former compose helpers for callers while sharing the implementation.
_check_output_target = check_output_target
_require_output = require_output


def _even(value: int) -> int:
    return value if value % 2 == 0 else value - 1


def _hex_color(value: str) -> str:
    raw = value.strip()
    if raw.startswith("#"):
        raw = raw[1:]
    if len(raw) == 8:
        raw = raw[:6]
    if len(raw) != 6:
        return "0x000000"
    return f"0x{raw}"


@dataclass
class RenderOptions:
    output: Path
    preview: bool = False
    dry_run: bool = False
    keep_temp: bool = False
    work_dir: Path | None = None


@dataclass
class CompiledGraph:
    args: list[str]
    filter_complex: str
    duration: float
    width: int
    height: int
    fps: float
    work_dir: Path
    command: str = ""
    inputs: list[str] = field(default_factory=list)
    titles_ass: Path | None = None
    subtitles_ass: Path | None = None
    frame_checks: list[str] = field(default_factory=list)
    video_label: str = "vout"
    audio_label: str = "aout"
    measurement_args: list[str] | None = None


class _Graph:
    def __init__(self) -> None:
        self.chains: list[str] = []
        self._n = 0

    def label(self, prefix: str = "n") -> str:
        self._n += 1
        return f"{prefix}{self._n}"

    def add(self, chain: str) -> None:
        self.chains.append(chain)

    def dump(self) -> str:
        return ";".join(self.chains)


def _canvas_for(project: Project, preview: bool) -> tuple[int, int, float]:
    width, height = project.canvas
    fps = project.fps
    if preview:
        scale = min(1.0, 640 / max(width, height))
        width = _even(max(16, int(round(width * scale))))
        height = _even(max(16, int(round(height * scale))))
        fps = min(fps, 24.0)
    return _even(width), _even(height), fps


def _fit_filters(
    width: int, height: int, fit: str, background: str, *, overlay: bool = False,
) -> list[str]:
    # Plan both square-pixel dimensions from the input display aspect ratio,
    # not its storage raster: simply setting SAR=1 after the old scale/crop
    # distorted anamorphic sources. Round to even pixels for 4:2:0 output.
    # This uses the existing single scale pass and the long-supported DAR
    # expression (rather than requiring a newer scale reset_sar option).
    limit = "min" if fit == "contain" else "max"
    dar = "if(gt(dar,0),dar,a)"
    scaled_w = f"max(2,2*round({limit}({width},{height}*({dar}))/2))"
    scaled_h = f"max(2,2*round({limit}({height},{width}/({dar}))/2))"
    filters = [f"scale=w='{scaled_w}':h='{scaled_h}'", "setsar=1"]
    if overlay:
        # Negotiate alpha before padding so the margins reveal the lower track.
        filters.append("format=yuva420p")
    if fit == "contain":
        color = "black@0" if overlay else _hex_color(background)
        filters.append(f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color={color}")
    else:
        filters.append(f"crop={width}:{height}")
    return filters


def _visual_input_options(item: ResolvedClip, path: Path, fps: float) -> list[str]:
    """Let the existing frame hold repeat an unchanging fitted still."""
    clip = item.clip
    if clip.type != "image":
        # FFmpeg's native VP9 decoder can discard WebM's separate alpha plane.
        # Only change the first video decoder for a tagged overlay. A plan
        # built without media probes has no source_duration and stays offline.
        if (
            item.track_type == "overlay" and clip.type == "video"
            and item.source_duration is not None and path.suffix.lower() in {".webm", ".mkv"}
        ):
            streams = ffprobe_json(path).get("streams") or []
            video = next((v for v in streams if v.get("codec_type") == "video"), {})
            tags = video.get("tags") or {}
            if video.get("codec_name") == "vp9" and any(
                key.lower() == "alpha_mode" and str(value) == "1" for key, value in tags.items()
            ):
                return ["-c:v:0", "libvpx-vp9"]
        return []
    options = ["-framerate", f"{fps:.4f}", "-t", f"{item.duration:.6f}"]
    # Never freeze a camera or per-frame grade. Identify single pictures by
    # header so a multi-frame PNG or sequence keeps its original input clock.
    if (
        clip.grade is None
        and is_static(clip.camera)
        and path.suffix.lower() in {".png", ".jpg", ".jpeg"}
        and "%" not in str(path)
        and path.is_file()
    ):
        try:
            with warnings.catch_warnings(), path.open("rb") as source:
                warnings.simplefilter("error", Image.DecompressionBombWarning)
                with Image.open(source, formats=("PNG", "JPEG")) as image:
                    if image.format in {"PNG", "JPEG"} and getattr(image, "n_frames", 1) == 1:
                        return options
        except (OSError, ValueError, SyntaxError, Image.DecompressionBombError, Image.DecompressionBombWarning):
            # This probe is optional. FFmpeg still owns decoding and validation.
            pass
    return ["-loop", "1", *options]


def _overlay_effects(
    graph: _Graph,
    current: str,
    chain: list[str],
    camera: str | None,
    grade: list[str],
) -> str:
    """Keep color-only filters from dropping or modifying the overlay mask."""
    color, mask = graph.label("rgb"), graph.label("a")
    graph.add(f"[{current}]{','.join(chain)},split=2[{color}][{mask}]")
    # Apply exactly the same animated crop to the mask and the color channels.
    motion = [camera] if camera else []
    visual = ["format=yuv420p", *motion, *grade, "format=yuv420p"]
    alpha = ["alphaextract", *motion, "format=gray"]
    painted, coverage = graph.label("paint"), graph.label("coverage")
    graph.add(f"[{color}]{','.join(visual)}[{painted}]")
    graph.add(f"[{mask}]{','.join(alpha)}[{coverage}]")
    merged = graph.label("rgba")
    graph.add(f"[{painted}][{coverage}]alphamerge[{merged}]")
    return merged


def _prepare_visual_clip(
    graph: _Graph,
    item: ResolvedClip,
    input_index: int | None,
    *,
    width: int,
    height: int,
    fps: float,
    background: str,
    project_dir: Path,
    preview: bool,
    headroom: int,
) -> str:
    clip = item.clip
    duration = item.duration
    if clip.type == "color" or (clip.type in {"title", "lower_third"} and not clip.src):
        color = clip.color if clip.type == "color" else background
        src = graph.label("col")
        graph.add(
            f"color=c={_hex_color(color)}:s={width}x{height}:d={duration:.4f}:r={fps:.4f}[{src}]"
        )
        current = src
    else:
        if input_index is None:
            raise CompileError("Visual clip is missing an FFmpeg input index")
        current = f"{input_index}:v"
        chain: list[str] = []
        if clip.type == "video":
            chain.append(f"trim=start={clip.in_point:.4f}:duration={duration:.4f}")
            chain.append("setpts=PTS-STARTPTS")
        else:
            chain.append(f"trim=duration={duration:.4f}")
            chain.append("setpts=PTS-STARTPTS")

        use_camera = clip.camera is not None and not is_static(clip.camera) and clip.fit == "cover"
        overlay = item.track_type == "overlay"
        camera = None
        if use_camera:
            # zoompan uses d=1 (one output frame per input frame) at the
            # output rate. Put a camera-treated video's trimmed source on that rate
            # first so decoding a different source FPS does not retime it.
            # Images already enter through a loop at the output frame rate.
            if clip.type == "video":
                chain.append(f"fps={fps:.4f}")
            hw, hh = width * headroom, height * headroom
            chain.extend(_fit_filters(hw, hh, "cover", background, overlay=overlay))
            camera = camera_zoompan_filter(
                clip.camera,  # type: ignore[arg-type]
                width=width,
                height=height,
                fps=fps,
                duration=duration,
            )
        else:
            chain.extend(_fit_filters(width, height, clip.fit, background, overlay=overlay))

        lut_path = None
        if clip.grade and clip.grade.lut:
            lut_path = resolve_asset(project_dir, clip.grade.lut)
        grade = grade_filters(clip.grade, lut_path=lut_path, preview=preview)
        if overlay and (camera or grade):
            current = _overlay_effects(graph, current, chain, camera, grade)
            chain = []
        else:
            if camera:
                chain.append(camera)
            chain.extend(grade)
        if overlay and clip.opacity < 1.0:
            chain.append(f"lut=a=val*{clip.opacity:.8f}")
        # fps must follow the final trim/setpts. On FFmpeg 7.1, trim after fps
        # leaves the stream rate as 1/0 and xfade rejects the clip.
        chain.extend(
            [
                f"trim=duration={duration:.4f}",
                "setpts=PTS-STARTPTS",
                f"fps={fps:.4f}",
                "format=yuva420p" if overlay else "format=yuv420p",
                "setsar=1",
                "settb=AVTB",
            ]
        )
        out = graph.label("vc")
        graph.add(f"[{current}]{','.join(chain)}[{out}]")
        return out

    lut_path = None
    if clip.grade and clip.grade.lut:
        lut_path = resolve_asset(project_dir, clip.grade.lut)
    filters = grade_filters(clip.grade, lut_path=lut_path, preview=preview)
    filters.extend(
        [
            f"trim=duration={duration:.4f}",
            "setpts=PTS-STARTPTS",
            f"fps={fps:.4f}",
            "format=yuv420p",
            "setsar=1",
            "settb=AVTB",
        ]
    )
    out = graph.label("vc")
    graph.add(f"[{current}]{','.join(filters)}[{out}]")
    return out


@dataclass(frozen=True)
class _VisualSpan:
    item: ResolvedClip
    start_frame: int
    end_frame: int
    label: str


def _frame_at(seconds: float, fps: float) -> int:
    # Quantize absolute boundaries, not each duration separately. This avoids
    # accumulating fractional-frame rounding across an edit.
    return math.floor(seconds * fps + 0.5)


def _grid_span(
    item: ResolvedClip, fps: float, program_frames: int, hard_limit: bool
) -> tuple[ResolvedClip, int, int] | None:
    start_frame = _frame_at(item.start, fps)
    end_frame = _frame_at(item.end, fps)
    if hard_limit and start_frame >= program_frames:
        # Asset/placement validation has already happened. This clip cannot
        # contribute to the encoded interval, so do not add an FFmpeg input.
        return None
    if end_frame <= start_frame:
        name = item.clip.id or item.clip.src or item.clip.type
        raise CompileError(f"Visual clip {name!r} on track {item.track_id!r} occupies no output frames")
    return (
        replace(item, start=start_frame / fps, duration=(end_frame - start_frame) / fps),
        start_frame,
        end_frame,
    )


def _overlay_span(
    graph: _Graph,
    primary: str,
    secondary: str,
    first_frame: int,
    end_frame: int,
    fps: float,
    *,
    x: str = "0",
    y: str = "0",
) -> str:
    """Composite only the occupied interval on the primary program frame clock."""
    delayed = graph.label("vd")
    # The canvas and fitted program use one tick per frame. Match that clock
    # before translating a constant-rate run. Adding a truncated microsecond
    # offset to a rounded PTS can put EOF just before the final enabled tick.
    graph.add(f"[{secondary}]settb=1/{fps:.4f},setpts=N+{first_frame}[{delayed}]")
    out = graph.label("ovl")
    enable = f"gte(n,{first_frame})*lt(n,{end_frame})"
    graph.add(
        f"[{primary}][{delayed}]overlay=x={x}:y={y}:enable='{enable}':"
        f"eof_action=pass:repeatlast=0:shortest=0[{out}]"
    )
    return out


def _fit_span_frames(
    graph: _Graph,
    label: str,
    frame_count: int,
    fps: float,
    *,
    frame_checks: list[str] | None = None,
    preserve_alpha: bool = False,
) -> str:
    """Require at least one prepared source frame before holding a short source."""
    if frame_checks is not None:
        main = graph.label("vsrc")
        sample = graph.label("vchecksrc")
        check = graph.label("vcheck")
        # Validate the exact prepared frames used by the edit, not a metadata
        # approximation or a separately decoded source. Only one frame is
        # sent to the null muxer; the normal branch retains its original PTS.
        graph.add(f"[{label}]split=2[{main}][{sample}]")
        graph.add(f"[{sample}]trim=end_frame=1,setpts=PTS-STARTPTS[{check}]")
        frame_checks.append(check)
        label = main
    out = graph.label("vf")
    pixel_format = "yuva420p" if preserve_alpha else "yuv420p"
    graph.add(
        f"[{label}]tpad=stop_mode=clone:stop={frame_count},trim=end_frame={frame_count},"
        f"setpts=N/({fps:.4f}*TB),fps={fps:.4f},format={pixel_format},setsar=1,settb=AVTB[{out}]"
    )
    return out


def _frame_check_maps(labels: list[str]) -> list[str]:
    return [value for label in labels for value in ("-map", f"[{label}]")]


def _frame_check_flags(labels: list[str]) -> list[str]:
    # The canvas can make the final video nonempty even when a source is
    # absent. A mapped one-frame check must also produce an output packet.
    return ["-abort_on", "empty_output_stream"] if labels else []


def _concat_visual_cuts(graph: _Graph, labels: list[str], fps: float) -> str:
    if len(labels) == 1:
        return labels[0]
    out = graph.label("vcuts")
    joined = "".join(f"[{label}]" for label in labels)
    # All inputs have zero-origin PTS. Batch adjacent cuts rather than
    # traversing the same growing video stream once per cut.
    graph.add(
        f"{joined}concat=n={len(labels)}:v=1:a=0,"
        f"setpts=N/({fps:.4f}*TB),fps={fps:.4f},"
        f"format=yuv420p,setsar=1,settb=AVTB[{out}]"
    )
    return out


def _compose_visual_run(graph: _Graph, spans: list[_VisualSpan], fps: float) -> str:
    """Compose one uninterrupted run using cuts or validated xfade overlaps."""
    pending_cuts = [spans[0].label]
    for previous, nxt in zip(spans[:-1], spans[1:], strict=True):
        overlap = previous.end_frame - nxt.start_frame
        if overlap < 0:
            raise CompileError("A visual run contains a gap")
        if overlap == 0:
            pending_cuts.append(nxt.label)
            continue
        if overlap >= min(
            previous.end_frame - previous.start_frame, nxt.end_frame - nxt.start_frame
        ):
            raise CompileError(f"Xfade cannot fit the output frame grid in track {nxt.item.track_id!r}")
        current = _concat_visual_cuts(graph, pending_cuts, fps)
        out = graph.label("vx")
        offset = (nxt.start_frame - spans[0].start_frame) / fps
        name = previous.item.clip.transition_out.name if previous.item.clip.transition_out else "fade"
        graph.add(
            f"[{current}][{nxt.label}]xfade=transition={name}:duration={overlap / fps:.6f}:"
            f"offset={offset:.6f},setpts=PTS-STARTPTS,fps={fps:.4f},"
            f"format=yuv420p,setsar=1,settb=AVTB[{out}]"
        )
        pending_cuts = [out]
    return _concat_visual_cuts(graph, pending_cuts, fps)


def compile_timeline(
    timeline: Timeline,
    *,
    output: Path,
    preview: bool = False,
    work_dir: Path,
    loudnorm_suffix: str = "",
    burn_text: bool = True,
    materialize_sidecars: bool = True,
    prepare_loudnorm: bool = False,
) -> CompiledGraph:
    project = timeline.project
    width, height, fps = _canvas_for(project, preview)
    # Use the same frame rate for the frame grid and the emitted FFmpeg rate.
    fps = float(f"{fps:.4f}")
    if fps <= 0:
        raise CompileError("Output frame rate is too small for FFmpeg rate precision")
    program_frames = (
        math.floor(timeline.duration * fps + 1e-9)
        if project.duration is not None else _frame_at(timeline.duration, fps)
    )
    if program_frames <= 0:
        raise CompileError("Timeline occupies no output frames")
    program_duration = program_frames / fps
    # One encoded program duration for video, text sidecars, the audio graph,
    # loudness measurement, and the final command. Preserve nominal placement.
    timeline = replace(timeline, duration=program_duration)
    headroom = 2 if preview else 3
    graph = _Graph()
    inputs: list[str] = []
    frame_checks: list[str] = []

    def add_file_input(path: Path, extra: list[str] | None = None) -> int:
        if extra:
            inputs.extend(extra)
        inputs.extend(["-i", str(path)])
        return inputs.count("-i") - 1

    visual_tracks = timeline.tracks_of("video")
    overlay_tracks = timeline.tracks_of("overlay")

    # The canvas defines the whole program clock. Separate visual runs are
    # composited only at their resolved frame intervals. Empty lower/upper track
    # regions therefore show the background/lower track, never a cloned frame.
    program_label = graph.label("bg")
    graph.add(
        f"color=c={_hex_color(project.background)}:s={width}x{height}:"
        f"d={program_duration:.6f}:r={fps:.4f},format=yuv420p,setsar=1[{program_label}]"
    )

    def realize_track(track_clips: list[ResolvedClip]) -> list[list[_VisualSpan]]:
        kept = []
        for item in track_clips:
            if item.clip.type in {"title", "lower_third"}:
                continue
            if item.clip.type not in VISUAL_CLIP_TYPES:
                raise CompileError(f"Unsupported clip type {item.clip.type!r} on video track {item.track_id!r}")
            kept.append(item)
        # Validate again for callers that construct a Timeline themselves.
        sequential_xfade_plan(kept)
        runs: list[list[_VisualSpan]] = []
        for item in kept:
            clip = item.clip
            gridded = _grid_span(item, fps, program_frames, project.duration is not None)
            if gridded is None:
                continue
            grid_item, start_frame, end_frame = gridded
            input_index = None
            if clip.src and clip.type in {"video", "image"}:
                path = resolve_asset(timeline.project_dir, clip.src)
                input_index = add_file_input(path, _visual_input_options(grid_item, path, fps))
            label = _prepare_visual_clip(
                graph,
                grid_item,
                input_index,
                width=width,
                height=height,
                fps=fps,
                background=project.background,
                project_dir=timeline.project_dir,
                preview=preview,
                headroom=headroom,
            )
            label = _fit_span_frames(
                graph, label, end_frame - start_frame, fps,
                frame_checks=frame_checks if clip.type in {"video", "image"} else None,
            )
            span = _VisualSpan(grid_item, start_frame, end_frame, label)
            if runs and start_frame <= runs[-1][-1].end_frame:
                runs[-1].append(span)
            else:
                runs.append([span])
        return runs

    for track in visual_tracks:
        for spans in realize_track(track.clips):
            run_label = _compose_visual_run(graph, spans, fps)
            program_label = _overlay_span(
                graph, program_label, run_label, spans[0].start_frame, spans[-1].end_frame, fps
            )

    # Pad or trim the program to the resolved timeline duration.
    fitted = graph.label("fit")
    graph.add(
        f"[{program_label}]tpad=stop_mode=clone:stop_duration={program_duration:.6f},"
        f"trim=end_frame={program_frames},setpts=PTS-STARTPTS,"
        f"fps={fps:.4f},format=yuv420p,setsar=1[{fitted}]"
    )
    program_label = fitted

    for track in overlay_tracks:
        for item in track.clips:
            clip = item.clip
            if not clip.src:
                continue
            gridded = _grid_span(item, fps, program_frames, project.duration is not None)
            if gridded is None:
                continue
            grid_item, start_frame, end_frame = gridded
            path = resolve_asset(timeline.project_dir, clip.src)
            input_index = add_file_input(path, _visual_input_options(grid_item, path, fps))
            prepared = _prepare_visual_clip(
                graph,
                grid_item,
                input_index,
                width=width,
                height=height,
                fps=fps,
                background=project.background,
                project_dir=timeline.project_dir,
                preview=preview,
                headroom=headroom,
            )
            prepared = _fit_span_frames(
                graph, prepared, end_frame - start_frame, fps,
                frame_checks=frame_checks if clip.type in {"video", "image"} else None,
                preserve_alpha=True,
            )
            x = "0" if clip.x is None else f"{clip.x:.2f}"
            y = "0" if clip.y is None else f"{clip.y:.2f}"
            program_label = _overlay_span(
                graph, program_label, prepared, start_frame, end_frame, fps, x=x, y=y
            )

    global_lut = None
    if project.grade and project.grade.lut:
        global_lut = resolve_asset(timeline.project_dir, project.grade.lut)
    global_filters = grade_filters(project.grade, lut_path=global_lut, preview=preview)
    if global_filters:
        graded = graph.label("gr")
        graph.add(f"[{program_label}]{','.join(global_filters)}[{graded}]")
        program_label = graded

    font_path = find_font(project.font)
    fontsdir = str(font_path.parent) if font_path else None

    if materialize_sidecars:
        titles_path = write_titles_ass(timeline, work_dir / "titles.ass", project)
    else:
        titles_path = work_dir / "titles.ass" if collect_title_cues(timeline) else None
    if burn_text and titles_path is not None:
        titled = graph.label("tt")
        ass_opts = f"ass=filename={quote_filter_path(titles_path)}"
        if fontsdir:
            ass_opts += f":fontsdir={quote_filter_path(fontsdir)}"
        graph.add(f"[{program_label}]{ass_opts}[{titled}]")
        program_label = titled

    sub_path = None
    if project.subtitles and project.subtitles.burn_in:
        sub_src = resolve_asset(timeline.project_dir, project.subtitles.src)
        cues = shift_cues(load_cues(sub_src), project.subtitles.offset)
        sub_path = work_dir / "subtitles.ass"
        if materialize_sidecars:
            write_ass(
                cues,
                sub_path,
                width=width,
                height=height,
                style=project.subtitles.style,
                font_path=find_font(project.subtitles.style.font or project.font),
            )
        if burn_text:
            burned = graph.label("sb")
            ass_opts = f"ass=filename={quote_filter_path(sub_path)}"
            sub_font = find_font(project.subtitles.style.font or project.font)
            if sub_font:
                ass_opts += f":fontsdir={quote_filter_path(str(sub_font.parent))}"
            graph.add(f"[{program_label}]{ass_opts}[{burned}]")
            program_label = burned

    video_out = "vout"
    graph.add(f"[{program_label}]format=yuv420p[{video_out}]")

    audio_inputs: list[AudioInput] = []
    audio_only_inputs: list[str] = []
    for track in timeline.tracks_of("audio"):
        for item in track.clips:
            if item.clip.type != "audio" or not item.clip.src:
                continue
            if not item.intersects_project(timeline.duration):
                continue
            path = resolve_asset(timeline.project_dir, item.clip.src)
            index = add_file_input(path)
            audio_inputs.append(AudioInput(index=index, clip=item))
            audio_only_inputs.extend(["-i", str(path)])

    audio_filters, audio_label = build_audio_graph(
        timeline,
        audio_inputs,
        mix=project.audio,
        loudnorm_suffix=loudnorm_suffix,
    )
    for chain in audio_filters:
        graph.add(chain)

    filter_complex = graph.dump()
    preset = "ultrafast" if preview else "medium"
    crf = "28" if preview else "18"
    # Keep the deliverable as the last output. The extra mapped streams are
    # validation-only and go to a null muxer, never to the exported MP4.
    check_output = [*_frame_check_maps(frame_checks), "-f", "null", "-"] if frame_checks else []
    args = [
        which_ffmpeg(),
        "-y",
        "-hide_banner",
        *_frame_check_flags(frame_checks),
        *inputs,
        "-filter_complex",
        filter_complex,
        *check_output,
        "-map",
        f"[{video_out}]",
        "-map",
        f"[{audio_label}]",
        "-c:v",
        "libx264",
        "-preset",
        preset,
        "-crf",
        crf,
        "-pix_fmt",
        "yuv420p",
        "-r",
        f"{fps:.4f}",
        "-c:a",
        "aac",
        "-b:a",
        "128k" if preview else "192k",
        "-ar",
        str(project.audio.sample_rate),
        "-ac",
        "2",
        "-movflags",
        "+faststart",
        "-t",
        f"{program_duration:.6f}",
        str(output),
    ]
    measurement_args = None
    if prepare_loudnorm and project.audio.normalize and audio_inputs:
        # Reuse the selected clips, encoded program clock, and mix builder.
        # Only input numbers change: the measurement opens no visual inputs.
        measure_filters, measure_label = build_audio_graph(
            timeline,
            [AudioInput(index=index, clip=item.clip) for index, item in enumerate(audio_inputs)],
            mix=project.audio,
            loudnorm_suffix=loudnorm_measure_suffix(),
        )
        measurement_args = [
            args[0], "-y", "-hide_banner", *audio_only_inputs,
            "-filter_complex", ";".join(measure_filters),
            "-map", f"[{measure_label}]", "-f", "null", "-",
        ]
    compiled = CompiledGraph(
        args=args,
        filter_complex=filter_complex,
        duration=program_duration,
        width=width,
        height=height,
        fps=fps,
        work_dir=work_dir,
        inputs=inputs,
        titles_ass=titles_path,
        subtitles_ass=sub_path,
        frame_checks=frame_checks,
        video_label=video_out,
        audio_label=audio_label,
        measurement_args=measurement_args,
    )
    compiled.command = format_command(args)
    return compiled


def compile_project(
    project_path: str | Path,
    *,
    output: str | Path = "out.mp4",
    preview: bool = False,
    work_dir: str | Path | None = None,
    require_assets: bool = True,
) -> CompiledGraph:
    path = Path(project_path)
    _, timeline = validate_project_file(path, require_assets=require_assets)
    tmp = Path(work_dir) if work_dir else Path(tempfile.mkdtemp(prefix="framekit-"))
    tmp.mkdir(parents=True, exist_ok=True)
    return compile_timeline(
        timeline,
        output=Path(output),
        preview=preview,
        work_dir=tmp,
    )


def _measure_loudnorm(compiled: CompiledGraph) -> dict[str, str] | None:
    if compiled.measurement_args is None:
        return None
    result = run_command(compiled.measurement_args, check=False)
    if result.returncode != 0:
        raise RenderError((result.stderr or "").strip() or "FFmpeg loudness measurement failed")
    return parse_loudnorm_stats(result.stderr or "")


def _declared_inputs(project_path: Path, timeline: Timeline) -> list[Path]:
    paths = [project_path]
    project = timeline.project
    for item in timeline.all_clips():
        clip = item.clip
        if clip.src:
            paths.append(resolve_asset(timeline.project_dir, clip.src))
        if clip.grade and clip.grade.lut:
            paths.append(resolve_asset(timeline.project_dir, clip.grade.lut))
        if clip.style and clip.style.font:
            paths.append(Path(clip.style.font))
    if project.grade and project.grade.lut:
        paths.append(resolve_asset(timeline.project_dir, project.grade.lut))
    if project.subtitles:
        paths.append(resolve_asset(timeline.project_dir, project.subtitles.src))
        if project.subtitles.style.font:
            paths.append(Path(project.subtitles.style.font))
    if project.font:
        paths.append(Path(project.font))
    return paths


def render_project(
    project_path: str | Path,
    output: str | Path,
    *,
    preview: bool = False,
    dry_run: bool = False,
    look: str | None = None,
    weather: object | None = None,
    verify: bool = False,
) -> CompiledGraph:
    from framekit.looks.engine import normalize_look
    from framekit.models import WeatherSpec
    from framekit.post import _process_video_into, burn_text_overlays, needs_post

    path = Path(project_path)
    project, timeline = validate_project_file(path, require_assets=True)
    if look is not None:
        project.look = normalize_look(look)
    if weather is not None:
        project.weather = weather if isinstance(weather, WeatherSpec) else WeatherSpec.model_validate(weather)
    output_path = Path(output)
    declared_inputs = _declared_inputs(path, timeline)
    post = needs_post(project.look, project.weather)
    use_two_pass = project.audio.normalize and project.audio.two_pass and not preview

    if dry_run:
        _check_output_target(output_path, declared_inputs)
        # Plan only: duration probing and subtitle reads are allowed, but never
        # create directories or sidecars, measure loudness, render, or run post.
        work_dir = output_path.parent / f".framekit-plan-{uuid4().hex}"
        planned_output = work_dir / ("compose.mp4" if post else f"result{output_path.suffix}")
        compiled = compile_timeline(
            timeline,
            output=planned_output,
            preview=preview,
            work_dir=work_dir,
            burn_text=not post,
            materialize_sidecars=False,
            prepare_loudnorm=use_two_pass,
        )
        compiled.command = (
            "# Plan only: temporary paths and sidecars have not been created.\n"
            + compiled.command
            + f"\n# Publish completed output to {str(output_path)!r}."
        )
        if compiled.measurement_args is not None:
            compiled.command += "\n# Two-pass loudness measurement deferred (audio only); measured values not available."
        elif use_two_pass:
            compiled.command += "\n# No audio clips in the program; no loudness measurement required."
        if post:
            compiled.command += (
                f"\n# CPU look/weather and text overlay pass deferred: look={project.look or 'none'} "
                f"rain={getattr(project.weather, 'rain_amount', 0)} "
                f"wetness={getattr(project.weather, 'wetness', 0)}"
            )
        if verify:
            compiled.command += "\n# Decode and verify the staged output before publication."
        return compiled

    # Use the same stage and source-protection rules as direct video looks.
    with staged_delivery(output_path, declared_inputs) as (work_dir, final_stage):
        compose_output = work_dir / "compose.mp4" if post else final_stage
        compiled = compile_timeline(
            timeline,
            output=compose_output,
            preview=preview,
            work_dir=work_dir,
            burn_text=not post,
            prepare_loudnorm=use_two_pass,
        )

        if compiled.measurement_args is not None:
            # Measure only audio; the initial compile has already created
            # this run's sidecars for the final composition.
            stats = _measure_loudnorm(compiled)
            if stats:
                compiled = compile_timeline(
                    timeline,
                    output=compose_output,
                    preview=preview,
                    work_dir=work_dir,
                    loudnorm_suffix=loudnorm_apply_suffix(stats, project.audio),
                    burn_text=not post,
                    materialize_sidecars=False,
                )

        result = run_command(compiled.args, check=False)
        if result.returncode != 0:
            raise RenderError((result.stderr or "").strip() or "FFmpeg render failed")
        _require_output(compose_output)

        if post:
            looked = work_dir / "look.mp4"
            _process_video_into(
                compose_output,
                looked,
                look=project.look,
                weather=project.weather,
                preview=preview,
            )
            _require_output(looked)
            font_path = find_font(project.font)
            burn_text_overlays(
                looked,
                final_stage,
                titles_ass=compiled.titles_ass,
                subtitles_ass=compiled.subtitles_ass,
                fontsdir=font_path.parent if font_path else None,
            )
        if verify:
            _require_output(final_stage)
            verify_render(
                final_stage,
                width=compiled.width,
                height=compiled.height,
                fps=compiled.fps,
                duration=compiled.duration,
                sample_rate=project.audio.sample_rate,
            )
    return compiled


def timeline_from_project(project: Project, project_dir: str | Path) -> Timeline:
    return build_timeline(project, project_dir)
