from __future__ import annotations

from pathlib import Path

from framekit.cli import main
from framekit.probe import probe_media
from helpers import slideshow_project


def test_yaml_recipe_look_and_rain_render(project_dir: Path) -> None:
    data = slideshow_project()
    data["width"] = 320
    data["height"] = 180
    data["fps"] = 12
    data["audio"]["two_pass"] = False
    data["look"] = "oil-baroque"
    data["weather"] = {
        "rain": 0.55,
        "wind_angle": 20,
        "wind_strength": 0.5,
        "wetness": 0.45,
    }
    # Keep the smoke clip short.
    data["tracks"][0]["clips"][0]["duration"] = 0.6
    data["tracks"][0]["clips"][0]["transition_out"] = {"type": "cut", "duration": 0}
    data["tracks"][0]["clips"][1]["duration"] = 0.6
    data["tracks"][2]["clips"][0]["duration"] = 1.2
    data["tracks"][2]["clips"] = data["tracks"][2]["clips"][:1]
    yaml_path = project_dir / "recipe.yaml"
    import yaml

    yaml_path.write_text(yaml.safe_dump(data), encoding="utf-8")
    assert main(["validate", str(yaml_path)]) == 0
    out = project_dir / "look-rain.mp4"
    assert main(["render", str(yaml_path), "-o", str(out)]) == 0
    report = probe_media(out)
    video = next(stream for stream in report["streams"] if stream["codec_type"] == "video")
    audio = [stream for stream in report["streams"] if stream["codec_type"] == "audio"]
    assert video["width"] == 320
    assert video["height"] == 180
    assert audio
    assert report["duration"] is not None
    assert report["duration"] > 0.8


def test_cli_look_on_video(project_dir: Path, assets_dir: Path) -> None:
    out = project_dir / "rain.mp4"
    assert (
        main(
            [
                "look",
                str(assets_dir / "clip.mp4"),
                "--look",
                "cinema",
                "--rain",
                "0.4",
                "--wetness",
                "0.3",
                "--wind-angle",
                "18",
                "-o",
                str(out),
            ]
        )
        == 0
    )
    report = probe_media(out)
    video = next(stream for stream in report["streams"] if stream["codec_type"] == "video")
    assert video["width"] == 1280
    assert video["height"] == 720
    assert report["duration"] is not None


def test_rejects_unsafe_yaml(tmp_path: Path) -> None:
    path = tmp_path / "bad.yaml"
    path.write_text("!!python/object/apply:os.system ['echo hi']\n", encoding="utf-8")
    assert main(["validate", str(path)]) == 1


def test_rejects_pickle_recipe(tmp_path: Path) -> None:
    path = tmp_path / "bad.pkl"
    path.write_bytes(b"not-a-recipe")
    assert main(["validate", str(path)]) == 1
