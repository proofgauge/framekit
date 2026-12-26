"""Verify playback before replacing the last successful render."""

import json
import subprocess

import pytest

from framekit import compose, verify
from framekit.cli import main
from framekit.errors import RenderError


def recipe(tmp_path, fps=24, sample_rate=48000):
    data = {
        "width": 192,
        "height": 108,
        "fps": fps,
        "audio": {"normalize": False, "sample_rate": sample_rate},
        "tracks": [
            {
                "id": "main",
                "type": "video",
                "clips": [{"type": "color", "color": "#0a458f", "duration": 0.5}],
            }
        ],
    }
    path = tmp_path / "example.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


@pytest.mark.parametrize(
    "command,look,fps,rate",
    [
        ("render", [], 24, 48000),
        ("render", [], 23.976, 44100),
        ("render", [], 29.97, 8000),
        ("render", [], 60, 96000),
        ("render", ["--look", "ukiyoe"], 25, 48000),
        ("preview", [], 30, 48000),
    ],
)
def test_verified_delivery(tmp_path, capsys, command, look, fps, rate):
    output = tmp_path / "approved.mp4"
    path = recipe(tmp_path, fps, rate)
    output.write_bytes(b"previous")
    code = main([command, str(path), "-o", str(output), "--verify", *look])
    captured = capsys.readouterr()
    assert code == 0, captured.err
    assert "decoded video frames and stereo AAC" in captured.out
    assert b"ftyp" in output.read_bytes()[:16]
    assert sorted(tmp_path.iterdir()) == [output, path]


def test_verification_is_deferred_for_dry_runs(tmp_path, monkeypatch):
    path = recipe(tmp_path)
    target = tmp_path / "absent" / "movie.mp4"
    monkeypatch.setattr(compose, "verify_render", lambda *a, **k: pytest.fail("decoded a plan"))
    plan = compose.render_project(path, target, dry_run=True, verify=True)
    assert "verify the staged output" in plan.command
    assert not target.parent.exists()


def test_nonempty_corrupt_file_never_replaces_working_movie(tmp_path, monkeypatch, capsys):
    path = recipe(tmp_path)
    output = tmp_path / "approved.mp4"
    output.write_bytes(b"previous")
    run = compose.run_command

    def truncate_after_render(args, **kwargs):
        from pathlib import Path

        result = run(args, **kwargs)
        assert result.returncode == 0
        file = Path(args[-1])
        assert file.parent != tmp_path
        file.write_bytes(file.read_bytes()[:64])
        return result

    monkeypatch.setattr(compose, "run_command", truncate_after_render)
    assert main(["render", str(path), "-o", str(output), "--verify"]) == 1
    # FFprobe versions differ on whether the truncated header is a decoding
    # error or a container with no available streams.
    message = capsys.readouterr().err
    assert "decoded cleanly" in message or "Expected one video stream" in message
    assert output.read_bytes() == b"previous"
    assert sorted(tmp_path.iterdir()) == [output, path]


def test_decode_errors_are_fatal_even_with_zero_exit(tmp_path, monkeypatch):
    def broken(args, **kwargs):
        kwargs["stderr"].write(b"bad frame")
        return subprocess.CompletedProcess(args, 0, stdout=b'{"streams":[]}')

    monkeypatch.setattr(verify.subprocess, "run", broken)
    with pytest.raises(RenderError, match="bad frame"):
        verify._streams(tmp_path / "test.mp4")


@pytest.mark.parametrize(
    "index,field,value",
    [
        (0, "nb_read_frames", "11"),
        (0, "codec_name", "other"),
        (0, "width", 640),
        (0, "avg_frame_rate", "25/1"),
        (0, "avg_frame_rate", "0/0"),
        (0, "duration", "nan"),
        (0, "start_time", "0.01"),
        (1, "sample_rate", "44100"),
        (1, "channels", 1),
        (1, "duration", "0.2"),
        (1, "start_time", "0.10"),
        (1, "nb_read_frames", "0"),
        (1, "nb_read_frames", "12"),
        (1, "nb_read_frames", "96"),
        (1, "codec_type", "subtitle"),
    ],
)
def test_reject_wrong_media_even_if_decodable(monkeypatch, tmp_path, index, field, value):
    streams = [
        {
            "codec_type": "video",
            "width": 192,
            "height": 108,
            "codec_name": "h264",
            "nb_read_frames": "12",
            "avg_frame_rate": "24/1",
            "duration": "0.5",
            "start_time": "0",
        },
        {
            "codec_type": "audio",
            "codec_name": "aac",
            "sample_rate": "48000",
            "channels": 2,
            "nb_read_frames": "24",
            "duration": "0.5",
            "start_time": "0",
        },
    ]
    monkeypatch.setattr(verify, "_streams", lambda path: streams)
    params = dict(width=192, height=108, fps=24, duration=0.5, sample_rate=48000)
    verify.verify_render(tmp_path / "movie.mp4", **params)
    streams[index][field] = value
    with pytest.raises(RenderError):
        verify.verify_render(tmp_path / "movie.mp4", **params)
