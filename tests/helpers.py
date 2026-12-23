from __future__ import annotations

import json
from pathlib import Path


def write_project(directory: Path, data: dict, name: str = "project.json") -> Path:
    path = directory / name
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return path


def slideshow_project() -> dict:
    return {
        "name": "smoke_slideshow",
        "aspect": "16:9",
        "width": 640,
        "height": 360,
        "fps": 24,
        "grade": {"preset": "clean_photo"},
        "audio": {"normalize": True, "loudness": -14, "two_pass": False},
        "tracks": [
            {
                "id": "picture",
                "type": "video",
                "clips": [
                    {
                        "type": "image",
                        "src": "assets/photo_a.png",
                        "duration": 1.2,
                        "camera": {
                            "type": "kenburns",
                            "from": {"x": 0.5, "y": 0.5, "zoom": 1.0},
                            "to": {"x": 0.54, "y": 0.48, "zoom": 1.1},
                            "easing": "ease-in-out",
                        },
                        "transition_out": {"type": "xfade", "name": "fade", "duration": 0.3},
                    },
                    {
                        "type": "image",
                        "src": "assets/photo_b.png",
                        "duration": 1.2,
                        "camera": {
                            "type": "kenburns",
                            "from": {"x": 0.5, "y": 0.5, "zoom": 1.08},
                            "to": {"x": 0.48, "y": 0.52, "zoom": 1.0},
                            "easing": "cubic",
                        },
                    },
                ],
            },
            {
                "id": "titles",
                "type": "text",
                "clips": [
                    {
                        "type": "title",
                        "text": "Framekit",
                        "start": 0.1,
                        "duration": 0.8,
                    },
                    {
                        "type": "lower_third",
                        "text": "CPU only",
                        "subtitle": "proofgauge",
                        "start": 1.0,
                        "duration": 0.8,
                    },
                ],
            },
            {
                "id": "music",
                "type": "audio",
                "clips": [
                    {
                        "type": "audio",
                        "src": "assets/bgm.wav",
                        "duration": 2.1,
                        "role": "bgm",
                        "fade_in": 0.1,
                        "fade_out": 0.2,
                        "duck": True,
                    },
                    {
                        "type": "audio",
                        "src": "assets/voice.wav",
                        "start": 0.4,
                        "duration": 0.8,
                        "role": "voice",
                    },
                ],
            },
        ],
        "subtitles": {
            "src": "assets/captions.srt",
            "burn_in": True,
            "offset": 0.0,
        },
    }
