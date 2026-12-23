"""Compile a project timeline into a reproducible FFmpeg filter_complex graph."""

from __future__ import annotations

import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from framekit.audio import (
    AudioInput,
    build_audio_graph,
    loudnorm_apply_suffix,
    loudnorm_measure_suffix,
    parse_loudnorm_stats,
)
from framekit.camera import camera_zoompan_filter, is_static
from framekit.errors import CompileError, RenderError
from framekit.ffmpeg import format_command, quote_filter_path, run_command, which_ffmpeg
from framekit.fonts import find_font
from framekit.grade import grade_filters
from framekit.models import Project
from framekit.subtitles import load_cues, shift_cues, write_ass
from framekit.timeline import (
    ResolvedClip,
    Timeline,
    build_timeline,
    resolve_asset,
    sequential_xfade_plan,
)
from framekit.titles import write_titles_ass
from framekit.validate import validate_project_file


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


def _fit_filters(width: int, height: int, fit: str, background: str) -> list[str]:
    if fit == "contain":
        return [
            f"scale={width}:{height}:force_original_aspect_ratio=decrease",
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color={_hex_color(background)}",
        ]
    return [
        f"scale={width}:{height}:force_original_aspect_ratio=increase",
        f"crop={width}:{height}",
    ]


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
        if use_camera:
            hw, hh = width * headroom, height * headroom
            chain.extend(
                [
                    f"scale={hw}:{hh}:force_original_aspect_ratio=increase",
                    f"crop={hw}:{hh}",
                    "setsar=1",
                    camera_zoompan_filter(
                        clip.camera,  # type: ignore[arg-type]
                        width=width,
                        height=height,
                        fps=fps,
                        duration=duration,
                    ),
                ]
            )
        else:
            chain.extend(_fit_filters(width, height, clip.fit, background))

        lut_path = None
        if clip.grade and clip.grade.lut:
            lut_path = resolve_asset(project_dir, clip.grade.lut)
        chain.extend(grade_filters(clip.grade, lut_path=lut_path, preview=preview))
        # fps must follow the final trim/setpts. On FFmpeg 7.1, trim after fps
        # leaves the stream rate as 1/0 and xfade rejects the clip.
        chain.extend(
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


def _concat_or_xfade(
    graph: _Graph,
    labels: list[str],
    clips: list[ResolvedClip],
) -> str:
    if not labels:
        raise CompileError("Cannot compose an empty visual sequence")
    if len(labels) == 1:
        return labels[0]
    plan = sequential_xfade_plan(clips)
    current = labels[0]
    timeline_end = clips[0].duration
    for index in range(1, len(labels)):
        fade = plan[index - 1][1]
        nxt = labels[index]
        out = graph.label("vx")
        if fade > 0.01:
            offset = max(0.0, timeline_end - fade)
            name = clips[index - 1].clip.transition_out.name if clips[index - 1].clip.transition_out else "fade"
            graph.add(
                f"[{current}][{nxt}]xfade=transition={name}:duration={fade:.4f}:offset={offset:.4f}[{out}]"
            )
            timeline_end = timeline_end + clips[index].duration - fade
        else:
            graph.add(f"[{current}][{nxt}]concat=n=2:v=1:a=0[{out}]")
            timeline_end = timeline_end + clips[index].duration
        current = out
    return current


def compile_timeline(
    timeline: Timeline,
    *,
    output: Path,
    preview: bool = False,
    work_dir: Path,
    loudnorm_suffix: str = "",
    burn_text: bool = True,
) -> CompiledGraph:
    project = timeline.project
    width, height, fps = _canvas_for(project, preview)
    headroom = 2 if preview else 3
    graph = _Graph()
    inputs: list[str] = []

    def add_file_input(path: Path, extra: list[str] | None = None) -> int:
        if extra:
            inputs.extend(extra)
        inputs.extend(["-i", str(path)])
        return inputs.count("-i") - 1

    visual_tracks = timeline.tracks_of("video")
    overlay_tracks = timeline.tracks_of("overlay")
    program_label: str | None = None

    def realize_track(track_clips: list[ResolvedClip]) -> str | None:
        labels: list[str] = []
        kept: list[ResolvedClip] = []
        for item in track_clips:
            clip = item.clip
            if clip.type in {"title", "lower_third"}:
                # Titles and lower thirds are burned later through ASS / libass.
                continue
            input_index = None
            if clip.src and clip.type in {"video", "image"}:
                path = resolve_asset(timeline.project_dir, clip.src)
                extra = None
                if clip.type == "image":
                    extra = ["-loop", "1", "-framerate", f"{fps:.4f}", "-t", f"{item.duration:.4f}"]
                input_index = add_file_input(path, extra)
            labels.append(
                _prepare_visual_clip(
                    graph,
                    item,
                    input_index,
                    width=width,
                    height=height,
                    fps=fps,
                    background=project.background,
                    project_dir=timeline.project_dir,
                    preview=preview,
                    headroom=headroom,
                )
            )
            kept.append(item)
        if not labels:
            return None
        return _concat_or_xfade(graph, labels, kept)

    if visual_tracks:
        program_label = realize_track(visual_tracks[0].clips)
        for extra_track in visual_tracks[1:]:
            extra_label = realize_track(extra_track.clips)
            if extra_label is None:
                continue
            if program_label is None:
                program_label = extra_label
            else:
                out = graph.label("ovl")
                graph.add(f"[{program_label}][{extra_label}]overlay=0:0:eof_action=pass[{out}]")
                program_label = out

    if program_label is None:
        bg = graph.label("bg")
        graph.add(
            f"color=c={_hex_color(project.background)}:s={width}x{height}:"
            f"d={timeline.duration:.4f}:r={fps:.4f}[{bg}]"
        )
        program_label = bg

    # Pad or trim the program to the resolved timeline duration.
    fitted = graph.label("fit")
    graph.add(
        f"[{program_label}]tpad=stop_mode=clone:stop_duration={timeline.duration:.4f},"
        f"trim=duration={timeline.duration:.4f},setpts=PTS-STARTPTS,"
        f"fps={fps:.4f},format=yuv420p,setsar=1,settb=AVTB[{fitted}]"
    )
    program_label = fitted

    for track in overlay_tracks:
        for item in track.clips:
            clip = item.clip
            if not clip.src:
                continue
            path = resolve_asset(timeline.project_dir, clip.src)
            extra = None
            if clip.type == "image":
                extra = ["-loop", "1", "-framerate", f"{fps:.4f}", "-t", f"{item.duration:.4f}"]
            input_index = add_file_input(path, extra)
            prepared = _prepare_visual_clip(
                graph,
                item,
                input_index,
                width=width,
                height=height,
                fps=fps,
                background=project.background,
                project_dir=timeline.project_dir,
                preview=preview,
                headroom=headroom,
            )
            # Overlays are scaled to canvas by default; honor optional x/y.
            delayed = graph.label("od")
            graph.add(f"[{prepared}]setpts=PTS+{item.start:.4f}/TB[{delayed}]")
            x = "0" if clip.x is None else f"{clip.x:.2f}"
            y = "0" if clip.y is None else f"{clip.y:.2f}"
            out = graph.label("ov")
            enable = f"between(t,{item.start:.4f},{item.end:.4f})"
            graph.add(
                f"[{program_label}][{delayed}]overlay=x={x}:y={y}:enable='{enable}':eof_action=pass[{out}]"
            )
            program_label = out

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

    titles_path = write_titles_ass(timeline, work_dir / "titles.ass", project)
    if burn_text and titles_path is not None:
        titled = graph.label("tt")
        ass_opts = f"ass=filename={quote_filter_path(titles_path)}"
        if fontsdir:
            ass_opts += f":fontsdir={quote_filter_path(fontsdir)}"
        graph.add(f"[{program_label}]{ass_opts}[{titled}]")
        program_label = titled

    if burn_text and project.subtitles and project.subtitles.burn_in:
        sub_src = resolve_asset(timeline.project_dir, project.subtitles.src)
        cues = shift_cues(load_cues(sub_src), project.subtitles.offset)
        sub_path = write_ass(
            cues,
            work_dir / "subtitles.ass",
            width=width,
            height=height,
            style=project.subtitles.style,
            font_path=find_font(project.subtitles.style.font or project.font),
        )
        burned = graph.label("sb")
        ass_opts = f"ass=filename={quote_filter_path(sub_path)}"
        sub_font = find_font(project.subtitles.style.font or project.font)
        if sub_font:
            ass_opts += f":fontsdir={quote_filter_path(str(sub_font.parent))}"
        graph.add(f"[{program_label}]{ass_opts}[{burned}]")
        program_label = burned
    elif project.subtitles and project.subtitles.burn_in:
        # Keep a styled ASS sidecar so a later look pass can burn clean type.
        sub_src = resolve_asset(timeline.project_dir, project.subtitles.src)
        cues = shift_cues(load_cues(sub_src), project.subtitles.offset)
        write_ass(
            cues,
            work_dir / "subtitles.ass",
            width=width,
            height=height,
            style=project.subtitles.style,
            font_path=find_font(project.subtitles.style.font or project.font),
        )

    video_out = "vout"
    graph.add(f"[{program_label}]format=yuv420p[{video_out}]")

    audio_inputs: list[AudioInput] = []
    for track in timeline.tracks_of("audio"):
        for item in track.clips:
            if item.clip.type != "audio" or not item.clip.src:
                continue
            path = resolve_asset(timeline.project_dir, item.clip.src)
            index = add_file_input(path)
            audio_inputs.append(AudioInput(index=index, clip=item))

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
    args = [
        which_ffmpeg(),
        "-y",
        "-hide_banner",
        *inputs,
        "-filter_complex",
        filter_complex,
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
        f"{timeline.duration:.4f}",
        str(output),
    ]
    compiled = CompiledGraph(
        args=args,
        filter_complex=filter_complex,
        duration=timeline.duration,
        width=width,
        height=height,
        fps=fps,
        work_dir=work_dir,
        inputs=inputs,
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
    args = compiled.args[:]
    # Replace the output tail with a null muxer measurement pass.
    try:
        map_index = args.index("-map")
    except ValueError:
        return None
    measure_args = [
        which_ffmpeg(),
        "-y",
        "-hide_banner",
        *compiled.inputs,
        "-filter_complex",
        compiled.filter_complex,
        "-map",
        args[map_index + 1],
        "-map",
        args[map_index + 3],
        "-f",
        "null",
        "-",
    ]
    result = run_command(measure_args, check=False)
    return parse_loudnorm_stats(result.stderr or "")


def render_project(
    project_path: str | Path,
    output: str | Path,
    *,
    preview: bool = False,
    dry_run: bool = False,
    look: str | None = None,
    weather: object | None = None,
) -> CompiledGraph:
    from framekit.looks.engine import normalize_look
    from framekit.models import WeatherSpec
    from framekit.post import burn_text_overlays, needs_post, process_video

    path = Path(project_path)
    project, timeline = validate_project_file(path, require_assets=True)
    if look is not None:
        project.look = normalize_look(look)
    if weather is not None:
        project.weather = weather if isinstance(weather, WeatherSpec) else WeatherSpec.model_validate(weather)
    output_path = Path(output)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    work_dir = output_path.parent / ".framekit-work" / output_path.stem
    work_dir.mkdir(parents=True, exist_ok=True)
    post = needs_post(project.look, project.weather)
    compose_output = work_dir / "compose.mp4" if post else output_path
    compiled = compile_timeline(
        timeline,
        output=compose_output,
        preview=preview,
        work_dir=work_dir,
        burn_text=not post,
    )

    use_two_pass = project.audio.normalize and project.audio.two_pass and not preview
    if use_two_pass:
        measured_graph = compile_timeline(
            timeline,
            output=compose_output,
            preview=preview,
            work_dir=work_dir,
            loudnorm_suffix=loudnorm_measure_suffix(),
            burn_text=not post,
        )
        stats = _measure_loudnorm(measured_graph)
        if stats:
            compiled = compile_timeline(
                timeline,
                output=compose_output,
                preview=preview,
                work_dir=work_dir,
                loudnorm_suffix=loudnorm_apply_suffix(stats, project.audio),
                burn_text=not post,
            )

    if dry_run:
        if post:
            compiled.command += (
                f"\n# CPU look/weather pass: look={project.look or 'none'} "
                f"rain={getattr(project.weather, 'rain_amount', 0)} "
                f"wetness={getattr(project.weather, 'wetness', 0)}"
            )
        return compiled

    result = run_command(compiled.args, check=False)
    if result.returncode != 0:
        raise RenderError(result.stderr.strip() or "FFmpeg render failed")
    if not compose_output.exists() or compose_output.stat().st_size == 0:
        raise RenderError(f"Render produced no output: {compose_output}")

    if post:
        looked = work_dir / "look.mp4"
        process_video(
            compose_output,
            looked,
            look=project.look,
            weather=project.weather,
            preview=preview,
        )
        titles_ass = work_dir / "titles.ass"
        subs_ass = work_dir / "subtitles.ass"
        font_path = find_font(project.font)
        burn_text_overlays(
            looked,
            output_path,
            titles_ass=titles_ass if titles_ass.exists() else None,
            subtitles_ass=subs_ass if subs_ass.exists() else None,
            fontsdir=font_path.parent if font_path else None,
        )
    if not output_path.exists() or output_path.stat().st_size == 0:
        raise RenderError(f"Render produced no output: {output_path}")
    return compiled


def timeline_from_project(project: Project, project_dir: str | Path) -> Timeline:
    return build_timeline(project, project_dir)
