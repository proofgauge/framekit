from pathlib import Path

from framekit.compose import compile_project
from helpers import slideshow_project, write_project


def test_filter_complex_contains_core_stages(project_dir: Path) -> None:
    path = write_project(project_dir, slideshow_project())
    compiled = compile_project(path, output=project_dir / "out.mp4", work_dir=project_dir / "work")
    graph = compiled.filter_complex
    assert "zoompan=" in graph
    assert "xfade=" in graph
    assert "ass=" in graph
    assert "loudnorm=" in graph
    assert compiled.width == 640
    assert compiled.height == 360
    assert "libx264" in compiled.args
    assert compiled.command.startswith("ffmpeg") or "ffmpeg" in compiled.command


def test_preview_compile_downscales(project_dir: Path) -> None:
    data = slideshow_project()
    data["width"] = 1280
    data["height"] = 720
    path = write_project(project_dir, data)
    compiled = compile_project(
        path,
        output=project_dir / "preview.mp4",
        preview=True,
        work_dir=project_dir / "work",
    )
    assert compiled.width <= 640
    assert compiled.height <= 640
    assert "ultrafast" in compiled.args


def test_dry_run_command_maps_video_and_audio(project_dir: Path) -> None:
    path = write_project(project_dir, slideshow_project())
    compiled = compile_project(path, output=project_dir / "out.mp4", work_dir=project_dir / "work")
    assert "-filter_complex" in compiled.args
    assert "[vout]" in compiled.args
    assert "[aout]" in compiled.args


def test_clip_fps_follows_final_trim_before_xfade(project_dir: Path) -> None:
    path = write_project(project_dir, slideshow_project())
    compiled = compile_project(path, output=project_dir / "out.mp4", work_dir=project_dir / "work")
    graph = compiled.filter_complex
    assert "xfade=" in graph
    # Every visual clip chain must restore CFR after the last trim/setpts.
    for chain in graph.split(";"):
        if "trim=duration=" not in chain or "fps=" not in chain:
            continue
        last_trim = chain.rfind("trim=duration=")
        last_setpts = chain.rfind("setpts=PTS-STARTPTS")
        last_fps = chain.rfind("fps=")
        assert last_trim < last_setpts < last_fps, chain
