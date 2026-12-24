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


def test_validate_no_assets_requires_explicit_media_duration(tmp_path: Path, capsys) -> None:
    recipe = {
        "tracks": [{"id": "video", "type": "video", "clips": [
            {"type": "video", "src": "missing.mp4"},
        ]}],
    }
    path = write_project(tmp_path, recipe)
    assert main(["validate", str(path), "--no-assets"]) == 1
    assert "needs an explicit duration" in capsys.readouterr().err
    recipe["tracks"][0]["clips"][0]["duration"] = 2
    path = write_project(tmp_path, recipe)
    assert main(["validate", str(path), "--no-assets"]) == 0
    assert "OK" in capsys.readouterr().out
