"""Video post-process delivery and child-lifecycle checks with fake subprocesses."""

from __future__ import annotations

import io
import subprocess
from pathlib import Path

import numpy as np
import pytest

from framekit import post
from framekit import probe as media_probe
from framekit.errors import ProbeError, RenderError

_FRAME1 = bytes(range(12))
_FRAME2 = bytes(range(12, 24))
_PREVIOUS = b"previous delivery"


class _ShortReader(io.BytesIO):
    def read(self, size=-1):
        return super().read(min(size, 5) if size >= 0 else size)


class _Writer(io.BytesIO):
    def __init__(self, *, broken=False, short=False):
        super().__init__()
        self.writes = []
        self.broken = broken
        self.short = short

    def write(self, data):
        if self.broken:
            raise BrokenPipeError("mock encoder pipe closed")
        accepted = data[:-1] if self.short else data
        self.writes.append(bytes(accepted))
        return super().write(accepted)


class _Child:
    def __init__(
        self, *, raw=None, output=None, status=0, missing=False, broken=False, stubborn=False,
        short=False,
    ):
        self.stdout = _ShortReader(raw) if raw is not None else None
        self.stdin = _Writer(broken=broken, short=short) if output is not None else None
        self.stderr = None
        self.output = output
        self.status = status
        self.missing = missing
        self.stubborn = stubborn
        self.returncode = None
        self.waits = []
        self.terminated = False
        self.killed = False

    def poll(self):
        return self.returncode

    def terminate(self):
        self.terminated = True
        if not self.stubborn:
            self.returncode = -15

    def kill(self):
        self.killed = True
        self.returncode = -9

    def wait(self, timeout=None):
        self.waits.append(timeout)
        if self.returncode is None:
            if self.terminated and self.stubborn:
                raise subprocess.TimeoutExpired("mock child", timeout)
            self.returncode = self.status
            if self.output is not None and self.status == 0 and not self.missing:
                self.output.write_bytes(b"fresh staged delivery")
        return self.returncode


@pytest.fixture
def files(tmp_path):
    source = tmp_path / "source.mp4"
    source.write_bytes(b"source sentinel")
    dest = tmp_path / "output.mp4"
    dest.write_bytes(_PREVIOUS)
    return source, dest


def _assert_preserved(files):
    source, dest = files
    assert source.read_bytes() == b"source sentinel"
    assert dest.read_bytes() == _PREVIOUS
    assert not list(dest.parent.glob(".framekit-*"))


def _install(
    monkeypatch, *, raw=_FRAME1 + _FRAME2, decoder_status=0, encoder_status=0,
    spawn_failure=False, broken=False, missing=False, stubborn=False, with_audio=True,
    short=False, video_streams=None,
):
    children, calls, probes, frames, logs = [], [], [], [], []

    def probe(source):
        probes.append(source)
        streams = [
            {"index": 0, "codec_type": "video", "width": 2, "height": 2, "avg_frame_rate": "24/1"},
        ] if video_streams is None else list(video_streams)
        if with_audio:
            streams.append({"index": 9, "codec_type": "audio"})
        return {"streams": streams, "format": {"duration": "1.0"}}

    def spawn(args, **kwargs):
        assert len(probes) == 1, "probe must complete before the first child"
        log = kwargs["stderr"]
        assert log != subprocess.PIPE and not log.closed
        logs.append(log)
        calls.append(args)
        if len(calls) == 1:
            # A long diagnostic must not be stored in a pipe or included whole.
            log.write(b"beginning" + b"x" * 20000 + b"decoder-tail")
            child = _Child(raw=raw, status=decoder_status, stubborn=stubborn)
        else:
            if spawn_failure:
                raise OSError("mock encoder startup failure")
            log.write(b"encoder-tail")
            child = _Child(
                output=Path(args[-1]), status=encoder_status, missing=missing, broken=broken,
                short=short,
            )
        children.append(child)
        return child

    def process(rgb, **kwargs):
        frames.append((rgb.tobytes(), kwargs["look_ctx"].frame_index, kwargs["weather_ctx"].time))
        return rgb

    monkeypatch.setattr(media_probe, "ffprobe_json", probe)
    monkeypatch.setattr(post, "which_ffmpeg", lambda: "ffmpeg")
    monkeypatch.setattr(post.subprocess, "Popen", spawn)
    monkeypatch.setattr(post, "process_frame", process)
    return children, calls, probes, frames, logs


def _assert_reaped(children, logs):
    assert all(proc.returncode is not None and proc.waits for proc in children)
    for proc in children:
        assert all(pipe is None or pipe.closed for pipe in (proc.stdin, proc.stdout, proc.stderr))
    assert all(log.closed for log in logs)


@pytest.mark.parametrize("with_audio", [False, True])
def test_complete_frames_publish_once_after_both_children_exit(monkeypatch, files, with_audio):
    source, dest = files
    children, calls, probes, frames, logs = _install(monkeypatch, with_audio=with_audio)
    assert post.process_video(source, dest) == dest
    assert probes == [source] and len(calls) == 2
    assert [item[0] for item in frames] == [_FRAME1, _FRAME2]
    assert [item[1] for item in frames] == [0, 1]
    assert [item[2] for item in frames] == [0.0, 1 / 24]
    assert children[1].stdin.writes == [_FRAME1, _FRAME2]
    assert all(not proc.terminated and not proc.killed for proc in children)
    assert calls[0][calls[0].index("-map") + 1] == "0:0"
    assert calls[0][calls[0].index("-s") + 1] == "2x2"
    assert calls[0].index("-noautorotate") < calls[0].index("-i")
    assert ("-c:a" in calls[1]) == with_audio
    assert Path(calls[1][-1]) != dest
    assert source.read_bytes() == b"source sentinel"
    assert dest.read_bytes() == b"fresh staged delivery"
    assert not list(dest.parent.glob(".framekit-*"))
    _assert_reaped(children, logs)


def test_probe_failure_starts_no_media_process(monkeypatch, files):
    source, dest = files

    def probe(_path, **_kwargs):
        raise ProbeError("mock probe failure")

    def forbidden(*_a, **_kw):
        pytest.fail("media child spawned despite failed metadata")

    monkeypatch.setattr(post, "probe_media", probe)
    monkeypatch.setattr(post.subprocess, "Popen", forbidden)
    with pytest.raises(ProbeError, match="mock probe failure"):
        post.process_video(source, dest)
    _assert_preserved(files)


def test_encoder_spawn_failure_reclaims_even_a_stubborn_decoder(monkeypatch, files):
    source, dest = files
    children, calls, _, _, logs = _install(monkeypatch, spawn_failure=True, stubborn=True)
    with pytest.raises(RenderError, match="mock encoder startup failure"):
        post.process_video(source, dest)
    assert len(calls) == 2 and len(children) == 1
    assert children[0].terminated and children[0].killed
    _assert_reaped(children, logs)
    _assert_preserved(files)


def test_decoder_failure_after_valid_frames_is_not_a_delivery(monkeypatch, files):
    source, dest = files
    children, _, _, frames, logs = _install(monkeypatch, decoder_status=7)
    with pytest.raises(RenderError, match="decoder failed") as error:
        post.process_video(source, dest)
    assert len(frames) == 2
    assert "decoder-tail" in str(error.value) and "beginning" not in str(error.value)
    assert len(str(error.value)) < 17000
    _assert_reaped(children, logs)
    _assert_preserved(files)


@pytest.mark.parametrize(
    ("raw", "message"),
    [(_FRAME1 + b"partial", "Truncated raw video frame"), (b"", "produced no frames")],
)
def test_incomplete_or_empty_decoding_is_not_a_delivery(monkeypatch, files, raw, message):
    source, dest = files
    children, _, _, _, logs = _install(monkeypatch, raw=raw)
    with pytest.raises(RenderError, match=message):
        post.process_video(source, dest)
    _assert_reaped(children, logs)
    _assert_preserved(files)


@pytest.mark.parametrize(
    ("options", "message"),
    [
        ({"encoder_status": 8}, "encoder failed"),
        ({"broken": True}, "mock encoder pipe closed"),
        ({"short": True}, "Incomplete write to look/weather encoder"),
        ({"missing": True}, "produced no output"),
    ],
)
def test_failed_encoder_or_missing_stage_is_not_a_delivery(monkeypatch, files, options, message):
    source, dest = files
    children, _, _, _, logs = _install(monkeypatch, **options)
    with pytest.raises(RenderError, match=message):
        post.process_video(source, dest)
    _assert_reaped(children, logs)
    _assert_preserved(files)


def test_invalid_processed_frame_recovers_both_children(monkeypatch, files):
    source, dest = files
    children, _, _, _, logs = _install(monkeypatch)
    monkeypatch.setattr(post, "process_frame", lambda *_a, **_kw: np.zeros((2, 2), dtype=np.uint8))
    with pytest.raises(RenderError, match="not one RGB24 frame"):
        post.process_video(source, dest)
    assert all(proc.terminated for proc in children)
    _assert_reaped(children, logs)
    _assert_preserved(files)


def test_direct_look_rejects_source_as_destination_before_probe(monkeypatch, files):
    source, _dest = files

    def forbidden(*_a, **_kw):
        pytest.fail("metadata or media processing attempted for a source overwrite")

    monkeypatch.setattr(post, "probe_media", forbidden)
    monkeypatch.setattr(post.subprocess, "Popen", forbidden)
    with pytest.raises(RenderError, match="overwrite an input"):
        post.process_video(source, source)
    _assert_preserved(files)


def test_explicit_stream_selection_excludes_cover_art_and_does_not_auto_select_largest(
    monkeypatch, files
):
    source, dest = files
    streams = [
        {"index": 0, "codec_type": "video", "width": 800, "height": 600,
         "disposition": {"attached_pic": 1}},
        {"index": 2, "codec_type": "video", "width": 2, "height": 2, "avg_frame_rate": "24/1"},
        {"index": 5, "codec_type": "video", "width": 1920, "height": 1080, "avg_frame_rate": "60/1"},
    ]
    children, calls, probes, frames, logs = _install(monkeypatch, video_streams=streams)
    post.process_video(source, dest)
    assert probes == [source]
    assert calls[0][calls[0].index("-map") + 1] == "0:2"
    assert calls[0][calls[0].index("-s") + 1] == "2x2"
    assert calls[1][calls[1].index("-s") + 1] == "2x2"
    assert calls[1][calls[1].index("-r") + 1] == "24.0000"
    assert "1:a" in calls[1]  # Existing audio copy behavior.
    assert [frame[0] for frame in frames] == [_FRAME1, _FRAME2]
    _assert_reaped(children, logs)


def _display_matrix(a, b, c, d, rotation=0):
    return {
        "side_data_type": "Display Matrix",
        "rotation": rotation,
        "displaymatrix": (
            f"\n00000000: {a} {b} 0\n"
            f"00000001: {c} {d} 0\n"
            "00000002: 0 0 1073741824\n"
        ),
    }


@pytest.mark.parametrize(
    "details",
    [
        {"tags": {"rotate": "90"}},
        {"tags": {"rotate": "bad rotation"}},
        {"side_data_list": [_display_matrix(0, -65536, 65536, 0, 90)]},
        {"side_data_list": [_display_matrix(-65536, 0, 0, 65536)]},
        {"side_data_list": [{"side_data_type": "Display Matrix", "rotation": 0}]},
    ],
)
def test_unsupported_orientation_fails_before_media_children(monkeypatch, files, details):
    source, dest = files
    streams = [{"index": 1, "codec_type": "video", "width": 2, "height": 2, **details}]
    _, calls, probes, _, _ = _install(monkeypatch, video_streams=streams)
    with pytest.raises(RenderError, match="Unsupported video display transform"):
        post.process_video(source, dest)
    assert probes == [source] and not calls
    _assert_preserved(files)


def test_identity_matrix_keeps_normal_video_and_default_probe_schema(monkeypatch, files):
    source, dest = files
    streams = [
        {"index": 0, "codec_type": "video", "width": 2, "height": 2,
         "tags": {"rotate": "0"},
         "side_data_list": [_display_matrix(65536, 0, 0, 65536)]},
    ]
    children, calls, _, _, logs = _install(monkeypatch, video_streams=streams)
    post.process_video(source, dest)
    _assert_reaped(children, logs)
    assert len(calls) == 2
    ordinary = media_probe.probe_media(source)["streams"][0]
    detailed = media_probe.probe_media(source, video_details=True)["streams"][0]
    assert "attached_pic" not in ordinary and "display_transform" not in ordinary
    assert detailed["attached_pic"] is False and detailed["display_transform"] is False


@pytest.mark.parametrize(
    ("details", "message"),
    [
        ({"index": 0, "disposition": {"attached_pic": 1}}, "No moving video stream"),
        ({"index": None}, "Missing video stream index"),
    ],
)
def test_cover_only_or_missing_index_fails_before_spawn(monkeypatch, files, details, message):
    source, dest = files
    streams = [{"codec_type": "video", "width": 2, "height": 2, **details}]
    _, calls, probes, _, _ = _install(monkeypatch, video_streams=streams)
    with pytest.raises(RenderError, match=message):
        post.process_video(source, dest)
    assert probes == [source] and not calls
    _assert_preserved(files)
