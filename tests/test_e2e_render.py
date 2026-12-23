from __future__ import annotations

from pathlib import Path

from framekit.cli import main
from framekit.probe import probe_media
from helpers import slideshow_project, write_project


def _assert_mp4(path: Path, *, width: int, height: int, duration: float, require_audio: bool = True) -> None:
    assert path.exists() and path.stat().st_size > 1000
    report = probe_media(path)
    video = next(stream for stream in report["streams"] if stream["codec_type"] == "video")
    assert video["width"] == width
    assert video["height"] == height
    assert report["duration"] is not None
    assert abs(report["duration"] - duration) < 0.35
    if require_audio:
        audio = [stream for stream in report["streams"] if stream["codec_type"] == "audio"]
        assert audio, "expected an audio stream"


def test_e2e_render_slideshow(project_dir: Path) -> None:
    path = write_project(project_dir, slideshow_project())
    out = project_dir / "slideshow.mp4"
    assert main(["render", str(path), "-o", str(out)]) == 0
    _assert_mp4(out, width=640, height=360, duration=2.1)


def test_e2e_preview_is_low_res(project_dir: Path) -> None:
    data = slideshow_project()
    data["width"] = 1280
    data["height"] = 720
    path = write_project(project_dir, data)
    out = project_dir / "preview.mp4"
    assert main(["preview", str(path), "-o", str(out)]) == 0
    report = probe_media(out)
    video = next(stream for stream in report["streams"] if stream["codec_type"] == "video")
    assert video["width"] <= 640
    assert video["height"] <= 640
    assert out.exists()


def test_e2e_photoreal_lut_and_video(project_dir: Path) -> None:
    data = {
        "name": "grade_smoke",
        "width": 640,
        "height": 360,
        "fps": 24,
        "grade": {"preset": "warm_film", "lut": "assets/warm.cube"},
        "audio": {"two_pass": False},
        "tracks": [
            {
                "id": "picture",
                "type": "video",
                "clips": [
                    {
                        "type": "video",
                        "src": "assets/clip.mp4",
                        "duration": 1.5,
                        "grade": {"preset": "teal_orange"},
                    }
                ],
            },
            {
                "id": "music",
                "type": "audio",
                "clips": [
                    {
                        "type": "audio",
                        "src": "assets/bgm.wav",
                        "duration": 1.5,
                        "role": "bgm",
                        "fade_in": 0.1,
                        "fade_out": 0.1,
                    }
                ],
            },
        ],
    }
    path = write_project(project_dir, data)
    out = project_dir / "grade.mp4"
    assert main(["render", str(path), "-o", str(out)]) == 0
    _assert_mp4(out, width=640, height=360, duration=1.5)


def test_e2e_japanese_title_and_vtt(project_dir: Path) -> None:
    data = slideshow_project()
    data["tracks"][1]["clips"][0]["text"] = "フレームキット"
    data["subtitles"]["src"] = "assets/captions.vtt"
    data["audio"]["two_pass"] = False
    path = write_project(project_dir, data)
    out = project_dir / "ja.mp4"
    assert main(["render", str(path), "-o", str(out)]) == 0
    _assert_mp4(out, width=640, height=360, duration=2.1)
