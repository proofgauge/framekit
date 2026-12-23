"""Title cards and lower thirds rendered through ASS / libass."""

from __future__ import annotations

from pathlib import Path

from framekit.fonts import find_font, font_family_name
from framekit.models import Project, TextStyle
from framekit.subtitles import Cue, _alignment, _ass_color, format_ass_time
from framekit.timeline import ResolvedClip, Timeline


def _style_for(clip_style: TextStyle | None, kind: str, canvas_h: int) -> TextStyle:
    if clip_style is not None:
        style = clip_style.model_copy()
    else:
        style = TextStyle()
    if style.font_size is None:
        style.font_size = int(canvas_h * (0.078 if kind == "title" else 0.042))
    if kind == "lower_third":
        if clip_style is None or clip_style.align == "center":
            style.align = "left"
        if clip_style is None:
            style.margin_v = int(canvas_h * 0.08)
            style.box = True
    return style


def _event_text(item: ResolvedClip, style: TextStyle) -> str:
    fade_ms = int(round(style.fade * 1000))
    prefix = f"{{\\fad({fade_ms},{fade_ms})}}" if fade_ms > 0 else ""
    text = (item.clip.text or "").replace("\n", "\\N")
    if item.clip.type == "lower_third" and item.clip.subtitle:
        sub = item.clip.subtitle.replace("\n", "\\N")
        text = f"{text}\\N{{\\fs{max(16, int((style.font_size or 32) * 0.62))}}}{sub}"
    return prefix + text


def collect_title_cues(timeline: Timeline) -> list[tuple[ResolvedClip, Cue, TextStyle]]:
    events: list[tuple[ResolvedClip, Cue, TextStyle]] = []
    _, height = timeline.project.canvas
    for track in timeline.tracks_of("text"):
        for item in track.clips:
            if item.clip.type not in {"title", "lower_third"}:
                continue
            style = _style_for(item.clip.style, item.clip.type, height)
            cue = Cue(item.start, item.end, _event_text(item, style))
            events.append((item, cue, style))
    # Allow title clips placed on video tracks as well.
    for track in timeline.tracks_of("video"):
        for item in track.clips:
            if item.clip.type not in {"title", "lower_third"}:
                continue
            style = _style_for(item.clip.style, item.clip.type, height)
            cue = Cue(item.start, item.end, _event_text(item, style))
            events.append((item, cue, style))
    return events


def write_titles_ass(
    timeline: Timeline,
    dest: str | Path,
    project: Project | None = None,
) -> Path | None:
    events = collect_title_cues(timeline)
    if not events:
        return None
    project = project or timeline.project
    width, height = project.canvas
    font_path = find_font(project.font)
    dest_path = Path(dest)

    styles: dict[str, TextStyle] = {}
    lines = [
        "[Script Info]",
        "Title: framekit titles",
        "ScriptType: v4.00+",
        "WrapStyle: 0",
        "ScaledBorderAndShadow: yes",
        f"PlayResX: {width}",
        f"PlayResY: {height}",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, "
        "BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, "
        "BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
    ]
    dialogues: list[str] = []
    for index, (item, cue, style) in enumerate(events):
        name = f"T{index}"
        styles[name] = style
        family = style.font or project.font or font_family_name(font_path)
        primary = _ass_color(style.color)
        outline = _ass_color(style.outline)
        back = _ass_color(style.box_color if style.box else "#00000000")
        border_style = 3 if style.box else 1
        align = 2 if item.clip.type == "title" else _alignment(style.align)
        if item.clip.type == "title":
            align = {"left": 4, "center": 5, "right": 6}.get(style.align, 5)
        else:
            align = {"left": 1, "center": 2, "right": 3}.get(style.align, 1)
        font_size = style.font_size or 48
        lines.append(
            f"Style: {name},{family},{font_size},{primary},&H000000FF,{outline},"
            f"{back},0,0,0,0,100,100,0,0,{border_style},{style.outline_width:.2f},0,{align},"
            f"64,64,{style.margin_v},1"
        )
        dialogues.append(
            f"Dialogue: 0,{format_ass_time(cue.start)},{format_ass_time(cue.end)},"
            f"{name},,0,0,0,,{cue.text}"
        )
    lines.extend(
        [
            "",
            "[Events]",
            "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
            *dialogues,
        ]
    )
    dest_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return dest_path
