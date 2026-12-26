"""Check actual PCM placement on both sides of the non-normalized mix."""

import subprocess

import numpy as np
import pytest

from framekit.audio import AudioInput, build_audio_graph
from framekit.ffmpeg import which_ffmpeg
from framekit.models import load_project_dict
from framekit.timeline import build_timeline


@pytest.mark.parametrize("rate", [8000, 32000, 44100, 48000, 96000])
@pytest.mark.parametrize("start,offset", [(0, 0), (0.08, 0.02), (0, -0.1)])
def test_limiter_keeps_first_middle_and_last_samples(tmp_path, rate, start, offset):
    # Distinct, isolated impulses. The last one must survive flushing the lookahead.
    length = rate // 2
    source = np.zeros((length, 2), dtype="<f4")
    shift = round(rate * (start + offset))
    first = max(0, -shift)
    source[first, 0] = 0.25
    source[length // 2, 1] = 0.4
    source[-1, 0] = 0.5

    clip = {
        "type": "audio",
        "src": "fixture.wav",
        "duration": 0.5,
        "start": start,
        "offset": offset,
    }
    project = load_project_dict(
        {
            "audio": {"normalize": False, "sample_rate": rate},
            "tracks": [{"id": "sounds", "type": "audio", "clips": [clip]}],
        }
    )
    timeline = build_timeline(project, tmp_path, probe_media=False, require_assets=False)
    filters, name = build_audio_graph(
        timeline, [AudioInput(0, timeline.tracks[0].clips[0])], mix=project.audio
    )
    raw = subprocess.run(
        [
            which_ffmpeg(),
            "-nostdin",
            "-v",
            "error",
            "-f",
            "f32le",
            "-ar",
            str(rate),
            "-ac",
            "2",
            "-i",
            "-",
            "-filter_complex",
            ";".join(filters),
            "-map",
            f"[{name}]",
            "-f",
            "f32le",
            "-",
        ],
        input=source.tobytes(),
        capture_output=True,
        check=True,
        timeout=30,
    ).stdout
    result = np.frombuffer(raw, dtype="<f4").reshape(-1, 2)
    assert len(result) == length + shift
    assert np.flatnonzero(result[:, 0] > 0.1).tolist() == [first + shift, length + shift - 1]
    assert np.flatnonzero(result[:, 1] > 0.1).tolist() == [length // 2 + shift]
