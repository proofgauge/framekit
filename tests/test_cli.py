from pathlib import Path

from framekit.cli import main
from helpers import slideshow_project, write_project


def test_cli_validate_and_presets(project_dir: Path, capsys) -> None:
    path = write_project(project_dir, slideshow_project())
    assert main(["validate", str(path)]) == 0
    out = capsys.readouterr().out
    assert "OK" in out
    assert main(["presets"]) == 0
    presets = capsys.readouterr().out
    assert "cinematic" in presets
    assert "16:9" in presets
    assert "ukiyoe" in presets
    assert "oil-baroque" in presets


def test_cli_dry_run(project_dir: Path, capsys) -> None:
    data = slideshow_project()
    data["audio"]["two_pass"] = False
    path = write_project(project_dir, data)
    assert main(["render", str(path), "-o", str(project_dir / "out.mp4"), "--dry-run"]) == 0
    command = capsys.readouterr().out
    assert "ffmpeg" in command
    assert "-filter_complex" in command


def test_cli_probe(assets_dir: Path, capsys) -> None:
    assert main(["probe", str(assets_dir / "clip.mp4")]) == 0
    text = capsys.readouterr().out
    assert "video:" in text
    assert "1280x720" in text
