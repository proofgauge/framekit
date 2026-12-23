from __future__ import annotations

import json
import shutil
from pathlib import Path

from framekit.cli import main
from framekit.probe import probe_media

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
README_PROJECTS = (
    "slideshow.json",
    "product_showcase.json",
    "quote_short.json",
    "photoreal_grade.json",
)


def _stage_example(project_dir: Path, name: str) -> Path:
    dest = project_dir / name
    shutil.copy(EXAMPLES / name, dest)
    return dest


def _assert_valid_mp4(path: Path) -> None:
    assert path.exists(), f"missing output {path}"
    assert path.stat().st_size > 1000, f"{path} is empty or truncated ({path.stat().st_size} bytes)"
    report = probe_media(path)
    video = next(stream for stream in report["streams"] if stream["codec_type"] == "video")
    assert video["width"] and video["height"]
    assert report["duration"] is not None and report["duration"] > 0.4
    audio = [stream for stream in report["streams"] if stream["codec_type"] == "audio"]
    assert audio, f"{path} has no audio stream"


def test_readme_quickstart_examples_render_valid_mp4s(project_dir: Path) -> None:
    for name in README_PROJECTS:
        project = _stage_example(project_dir, name)
        out = project_dir / f"{Path(name).stem}.mp4"
        assert main(["render", str(project), "-o", str(out)]) == 0, name
        _assert_valid_mp4(out)


def test_slideshow_xfade_example_is_non_empty(project_dir: Path) -> None:
    project = _stage_example(project_dir, "slideshow.json")
    data = json.loads(project.read_text(encoding="utf-8"))
    assert data["tracks"][0]["clips"][0]["transition_out"]["type"] == "xfade"
    out = project_dir / "slideshow-xfade.mp4"
    assert main(["render", str(project), "-o", str(out)]) == 0
    _assert_valid_mp4(out)
