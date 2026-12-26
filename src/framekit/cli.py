"""Command-line interface for framekit."""

from __future__ import annotations

import argparse
import json
import sys
from importlib.resources import files
from pathlib import Path

from framekit import __brand__, __version__
from framekit.compose import render_project
from framekit.errors import FramekitError
from framekit.grade import PRESETS
from framekit.looks.engine import LOOK_NAMES
from framekit.models import ASPECT_PRESETS, XFADE_TRANSITIONS, WeatherSpec
from framekit.post import process_image, process_image_sequence, process_video, render_contact_sheet
from framekit.probe import format_probe, probe_media, sequence_rate
from framekit.validate import validate_project_file

_IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff", ".bmp"}


def _templates() -> list[str]:
    root = files("framekit").joinpath("templates")
    names = []
    for item in root.iterdir():
        if item.name.endswith((".json", ".yaml", ".yml")):
            names.append(item.name)
    return sorted(names)


def _add_look_weather_flags(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--look", help="Art-history look preset")
    parser.add_argument("--rain", type=float, help="Rain intensity 0..1")
    parser.add_argument("--wetness", type=float, help="Surface wetness 0..1")
    parser.add_argument("--wind-angle", type=float, dest="wind_angle", help="Rain lean in degrees")
    parser.add_argument("--wind-strength", type=float, dest="wind_strength", help="Wind strength 0..1")


def _weather_from_args(args: argparse.Namespace) -> WeatherSpec | None:
    fields = (args.rain, args.wetness, args.wind_angle, args.wind_strength)
    if all(value is None for value in fields):
        return None
    return WeatherSpec(
        rain=0.0 if args.rain is None else args.rain,
        wetness=0.0 if args.wetness is None else args.wetness,
        wind_angle=14.0 if args.wind_angle is None else args.wind_angle,
        wind_strength=0.35 if args.wind_strength is None else args.wind_strength,
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="framekit",
        description="CPU-only video production, art-history looks, and atmospheric post.",
    )
    parser.add_argument("--version", action="version", version=f"framekit {__version__} ({__brand__})")
    sub = parser.add_subparsers(dest="command", required=True)

    render = sub.add_parser("render", help="Render a project JSON/YAML recipe to MP4")
    render.add_argument("project", type=Path)
    render.add_argument("-o", "--output", type=Path, default=Path("out.mp4"))
    render.add_argument("--dry-run", action="store_true", help="Print a plan without rendering or writing files")
    _add_look_weather_flags(render)

    preview = sub.add_parser("preview", help="Render a fast low-resolution draft")
    preview.add_argument("project", type=Path)
    preview.add_argument("-o", "--output", type=Path, default=Path("preview.mp4"))
    preview.add_argument("--dry-run", action="store_true", help="Print a plan without rendering or writing files")
    _add_look_weather_flags(preview)
    for target in (render, preview):
        target.add_argument(
            "--verify", action="store_true",
            help="Decode the staged MP4 and check frame count, timing and audio before replacement",
        )

    validate = sub.add_parser("validate", help="Validate project JSON/YAML, schema, and assets")
    validate.add_argument("project", type=Path)
    validate.add_argument("--no-assets", action="store_true", help="Skip asset checks and media probing; explicit audio/video durations are required")

    probe = sub.add_parser("probe", help="Inspect a media file with ffprobe")
    probe.add_argument("media", type=Path)
    probe.add_argument("--json", action="store_true", dest="as_json")

    presets = sub.add_parser("presets", help="List grade, look, aspect, transition, and template presets")
    presets.add_argument("--json", action="store_true", dest="as_json")

    look = sub.add_parser("look", help="Apply a look or weather pass to a still, video, or image sequence")
    look.add_argument("inputs", nargs="+", type=Path)
    look.add_argument("-o", "--output", type=Path, required=True)
    look.add_argument("--fps", type=sequence_rate, default=24.0, help="Image sequence rate, e.g. 24 or 30000/1001")
    look.add_argument("--preview", action="store_true")
    _add_look_weather_flags(look)

    sheet = sub.add_parser("look-sheet", help="Render a contact sheet of every art-history look")
    sheet.add_argument("image", type=Path)
    sheet.add_argument("-o", "--output", type=Path, default=Path("look-sheet.png"))
    _add_look_weather_flags(sheet)

    return parser


def _cmd_validate(args: argparse.Namespace) -> int:
    project, timeline = validate_project_file(args.project, require_assets=not args.no_assets)
    print(
        f"OK  {args.project}  name={project.name}  "
        f"{project.width}x{project.height}  {timeline.duration:.3f}s  "
        f"tracks={len(project.tracks)}"
    )
    return 0


def _cmd_probe(args: argparse.Namespace) -> int:
    report = probe_media(args.media)
    if args.as_json:
        print(json.dumps(report, indent=2))
    else:
        print(format_probe(report))
    return 0


def _cmd_presets(args: argparse.Namespace) -> int:
    payload = {
        "brand": __brand__,
        "grade": {
            name: {
                "exposure": grade.exposure,
                "contrast": grade.contrast,
                "saturation": grade.saturation,
                "gamma": grade.gamma,
                "vignette": grade.vignette,
                "grain": grade.grain,
            }
            for name, grade in PRESETS.items()
        },
        "looks": list(LOOK_NAMES),
        "aspect": {name: {"width": size[0], "height": size[1]} for name, size in ASPECT_PRESETS.items()},
        "transitions": list(XFADE_TRANSITIONS),
        "templates": _templates(),
    }
    if args.as_json:
        print(json.dumps(payload, indent=2))
        return 0
    print("Grade presets:")
    for name in PRESETS:
        print(f"  - {name}")
    print("Art-history looks:")
    for name in LOOK_NAMES:
        print(f"  - {name}")
    print("Aspect presets:")
    for name, size in ASPECT_PRESETS.items():
        print(f"  - {name}  {size[0]}x{size[1]}")
    print("Templates:")
    for name in payload["templates"]:
        print(f"  - {name}")
    print("Transitions:")
    print("  " + ", ".join(XFADE_TRANSITIONS[:12]) + ", …")
    return 0


def _cmd_render(args: argparse.Namespace, preview: bool) -> int:
    compiled = render_project(
        args.project,
        args.output,
        preview=preview,
        dry_run=args.dry_run,
        verify=args.verify,
        look=args.look,
        weather=_weather_from_args(args),
    )
    if args.dry_run:
        print(compiled.command)
        return 0
    if args.verify:
        print(f"Verified {round(compiled.duration * compiled.fps)} decoded video frames and stereo AAC")
    kind = "preview" if preview else "render"
    print(
        f"{kind} wrote {args.output}  "
        f"{compiled.width}x{compiled.height}  {compiled.duration:.3f}s"
    )
    return 0


def _cmd_look(args: argparse.Namespace) -> int:
    weather = _weather_from_args(args)
    inputs: list[Path] = args.inputs
    if len(inputs) == 1 and inputs[0].suffix.lower() in _IMAGE_SUFFIXES:
        if args.output.suffix.lower() in _IMAGE_SUFFIXES:
            process_image(inputs[0], args.output, look=args.look, weather=weather, preview=args.preview)
        else:
            process_image_sequence(
                inputs,
                args.output,
                fps=args.fps,
                look=args.look,
                weather=weather,
                preview=args.preview,
            )
    elif all(path.suffix.lower() in _IMAGE_SUFFIXES for path in inputs):
        process_image_sequence(
            inputs,
            args.output,
            fps=args.fps,
            look=args.look,
            weather=weather,
            preview=args.preview,
        )
    elif len(inputs) == 1:
        process_video(inputs[0], args.output, look=args.look, weather=weather, preview=args.preview)
    else:
        raise FramekitError("Pass one video, one image, or a list of images")
    print(f"look wrote {args.output}")
    return 0


def _cmd_look_sheet(args: argparse.Namespace) -> int:
    render_contact_sheet(args.image, args.output, weather=_weather_from_args(args))
    print(f"look-sheet wrote {args.output}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "validate":
            return _cmd_validate(args)
        if args.command == "probe":
            return _cmd_probe(args)
        if args.command == "presets":
            return _cmd_presets(args)
        if args.command == "render":
            return _cmd_render(args, preview=False)
        if args.command == "preview":
            return _cmd_render(args, preview=True)
        if args.command == "look":
            return _cmd_look(args)
        if args.command == "look-sheet":
            return _cmd_look_sheet(args)
        parser.error(f"unknown command {args.command}")
        return 2
    except FramekitError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
