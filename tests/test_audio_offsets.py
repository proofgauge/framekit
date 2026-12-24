"""Offset regressions using metadata and compiled graphs, with no media execution."""

from pathlib import Path

import pytest

from framekit.audio import AudioInput, build_audio_graph
from framekit.compose import compile_timeline
from framekit.errors import CompileError
from framekit.models import load_project_dict
from framekit.timeline import Timeline, build_timeline


def _audio_timeline(
    tmp_path: Path,
    clips: list[dict],
    *,
    duration: float | None = None,
    sample_rate: int = 48000,
) -> Timeline:
    project = load_project_dict(
        {
            "duration": duration,
            "width": 320,
            "height": 180,
            "audio": {"sample_rate": sample_rate},
            "tracks": [{"id": "audio", "type": "audio", "clips": clips}],
        }
    )
    return build_timeline(project, tmp_path, probe_media=False, require_assets=False)


def _graph(timeline: Timeline) -> list[str]:
    clips = timeline.tracks_of("audio")[0].clips
    inputs = [AudioInput(index=i, clip=clip) for i, clip in enumerate(clips)]
    filters, label = build_audio_graph(timeline, inputs, mix=timeline.project.audio)
    assert label == "aout"
    return filters


def test_positive_offset_extends_auto_duration(tmp_path: Path) -> None:
    timeline = _audio_timeline(
        tmp_path, [{"type": "audio", "src": "existing.wav", "duration": 1, "offset": 1.0106}]
    )
    clip = timeline.tracks[0].clips[0]
    assert clip.start == 0.0
    assert clip.end == 1.0
    assert clip.effective_start == pytest.approx(1.0106)
    assert clip.effective_end == pytest.approx(2.0106)
    assert timeline.duration == pytest.approx(2.0106)
    joined = ";".join(_graph(timeline))
    assert "adelay=1011|1011" in joined
    assert "atrim=0:2.0106" in joined


def test_negative_offset_crops_existing_source_without_restarting_fades(tmp_path: Path) -> None:
    timeline = _audio_timeline(
        tmp_path,
        [
            {
                "type": "audio",
                "src": "existing.wav",
                "start": 0.25,
                "offset": -0.75,
                "in": 1.25,
                "duration": 2,
                "fade_in": 0.75,
                "fade_out": 0.25,
                "volume": 0.6,
            }
        ],
    )
    clip = timeline.tracks[0].clips[0]
    assert clip.effective_start == -0.5
    assert clip.effective_end == 1.5
    assert timeline.duration == 1.5
    chain = _graph(timeline)[0]
    assert "atrim=start=1.2500:duration=2.0000,asetpts=PTS-STARTPTS" in chain
    assert "volume=0.6000" in chain
    assert (
        "afade=t=in:st=0:d=0.7500,afade=t=out:st=1.7500:d=0.2500,"
        "apad,atrim=start_sample=24000,asetpts=PTS-STARTPTS"
    ) in chain
    assert "adelay=" not in chain


def test_offsets_do_not_change_nominal_sequential_placement(tmp_path: Path) -> None:
    timeline = _audio_timeline(
        tmp_path,
        [
            {"type": "audio", "src": "a.wav", "duration": 1, "offset": 1},
            {"type": "audio", "src": "b.wav", "duration": 1, "offset": -0.25},
        ],
    )
    a, b = timeline.tracks[0].clips
    assert (a.start, b.start) == (0.0, 1.0)
    assert (a.effective_start, b.effective_start) == (1.0, 0.75)
    assert timeline.duration == 2.0
    assert "adelay=1000|1000" in _graph(timeline)[0]
    assert "adelay=750|750" in _graph(timeline)[1]


def test_project_limit_excludes_outside_audio_and_keeps_partial_clip(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    timeline = _audio_timeline(
        tmp_path,
        [
            {"type": "audio", "src": "before.wav", "duration": 1, "start": 0, "offset": -1},
            {"type": "audio", "src": "after.wav", "duration": 1, "start": 0, "offset": 1},
            {"type": "audio", "src": "active.wav", "duration": 1, "start": 0, "offset": 0.5},
        ],
        duration=1.0,
    )
    assert timeline.duration == 1.0
    assert [clip.intersects_project(1.0) for clip in timeline.tracks[0].clips] == [
        False,
        False,
        True,
    ]
    graph = _graph(timeline)
    assert graph[0].startswith("[2:a]")
    assert "[0:a]" not in ";".join(graph)
    assert "[1:a]" not in ";".join(graph)
    assert "adelay=500|500" in graph[0]
    assert "atrim=0:1.0000" in ";".join(graph)

    monkeypatch.setattr("framekit.compose.which_ffmpeg", lambda: "ffmpeg")
    monkeypatch.setattr("framekit.compose.find_font", lambda _: None)
    compiled = compile_timeline(timeline, output=tmp_path / "out.mp4", work_dir=tmp_path)
    assert compiled.inputs == ["-i", str((tmp_path / "active.wav").resolve())]
    assert compiled.args[-3] == "-t"
    assert float(compiled.args[-2]) == pytest.approx(1.0)
    assert "[0:a]atrim" in compiled.filter_complex


def test_fully_shifted_outside_mix_is_silent(tmp_path: Path) -> None:
    timeline = _audio_timeline(
        tmp_path,
        [{"type": "audio", "src": "before.wav", "duration": 1, "offset": -2}],
        duration=1.5,
    )
    assert timeline.duration == 1.5
    assert _graph(timeline) == [
        "anullsrc=r=48000:cl=stereo,atrim=0:1.5000,asetpts=PTS-STARTPTS[aout]"
    ]


def test_no_automatic_positive_duration_from_fully_pre_zero_clip(tmp_path: Path) -> None:
    with pytest.raises(CompileError, match="Timeline duration"):
        _audio_timeline(
            tmp_path, [{"type": "audio", "src": "before.wav", "duration": 1, "offset": -2}]
        )


def test_excluded_bgm_does_not_enable_ducking_for_active_bgm(tmp_path: Path) -> None:
    timeline = _audio_timeline(
        tmp_path,
        [
            {
                "type": "audio", "src": "excluded.wav", "role": "bgm",
                "duck": True, "start": 0, "duration": 1, "offset": -1,
            },
            {
                "type": "audio", "src": "existing.wav", "role": "bgm",
                "duck": False, "start": 0, "duration": 1,
            },
            {"type": "audio", "src": "voice.wav", "role": "voice", "start": 0, "duration": 1},
        ],
    )
    chain = ";".join(_graph(timeline))
    assert "sidechaincompress" not in chain
    assert "[0:a]" not in chain
    assert "[1:a]atrim" in chain
    assert "[2:a]atrim" in chain
    assert "loudnorm=I=-14.00" in chain


def test_zero_offset_keeps_legacy_graph(tmp_path: Path) -> None:
    timeline = _audio_timeline(
        tmp_path,
        [{"type": "audio", "src": "existing.wav", "start": 0.5, "duration": 1}],
    )
    assert timeline.duration == 1.5
    assert _graph(timeline)[0] == (
        "[0:a]atrim=start=0.0000:duration=1.0000,asetpts=PTS-STARTPTS,"
        "aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,"
        "volume=1.0000,adelay=500|500,apad[ac0]"
    )


@pytest.mark.parametrize(
    ("offset", "sample_rate", "delay_ms", "discard_samples"),
    [
        (0.00049, 48000, 0, 0),
        (0.0015, 48000, 2, 0),
        (0.0025, 44100, 2, 0),
        (0.00151, 44100, 2, 0),
        (-0.0001, 44100, 0, 4),
        (-0.0002, 44100, 0, 9),
        (-0.0003125, 8000, 0, 2),
        (-0.0001875, 8000, 0, 2),
        (-0.000001, 44100, 0, 0),
    ],
)
def test_offset_rounding_on_the_mix_sample_rate(
    tmp_path: Path, offset: float, sample_rate: int, delay_ms: int, discard_samples: int
) -> None:
    timeline = _audio_timeline(
        tmp_path,
        [{"type": "audio", "src": "existing.wav", "duration": 1, "offset": offset}],
        sample_rate=sample_rate,
    )
    assert timeline.duration == pytest.approx(1 + offset)
    chain = _graph(timeline)[0]
    assert f"aresample={sample_rate}," in chain
    if delay_ms:
        assert f"adelay={delay_ms}|{delay_ms}," in chain
    else:
        assert "adelay=" not in chain
    if discard_samples:
        assert f"apad,atrim=start_sample={discard_samples},asetpts=PTS-STARTPTS" in chain
    else:
        assert "atrim=start_sample=" not in chain


def test_compiler_uses_quantized_hard_limit_for_audio_intersection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = load_project_dict({
        "fps": 20, "width": 320, "height": 180, "duration": 2.13,
        "tracks": [
            {"id": "visual", "type": "video", "clips": [{"type": "color", "duration": 2.13}]},
            {
                "id": "audio", "type": "audio", "clips": [
                    {
                        "type": "audio", "src": "active.wav", "role": "bgm",
                        "start": 1.9, "duration": 0.4, "duck": True,
                    },
                    {
                        "type": "audio", "src": "late.wav", "role": "voice",
                        "start": 1.75, "offset": 0.36, "duration": 1,
                    },
                ],
            },
        ],
    })
    timeline = build_timeline(project, tmp_path, probe_media=False, require_assets=False)
    assert timeline.duration == pytest.approx(2.13)
    active, late = timeline.tracks_of("audio")[0].clips
    assert active.intersects_project(timeline.duration)
    assert late.effective_start == pytest.approx(2.11)
    assert late.intersects_project(timeline.duration)
    monkeypatch.setattr("framekit.compose.which_ffmpeg", lambda: "ffmpeg")
    monkeypatch.setattr("framekit.compose.find_font", lambda _: None)
    compiled = compile_timeline(timeline, output=tmp_path / "out.mp4", work_dir=tmp_path)
    assert timeline.duration == pytest.approx(2.13)
    assert compiled.duration == pytest.approx(2.1)
    assert compiled.inputs == ["-i", str((tmp_path / "active.wav").resolve())]
    assert "sidechaincompress" not in compiled.filter_complex
    assert "atrim=0:2.1000" in compiled.filter_complex
    assert "atrim=0:2.1300" not in compiled.filter_complex


def test_computed_audio_tail_uses_same_encoded_grid_as_video(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = load_project_dict({
        "fps": 20, "width": 320, "height": 180,
        "tracks": [{
            "id": "audio", "type": "audio",
            "clips": [{"type": "audio", "src": "existing.wav", "duration": 2, "offset": 0.13}],
        }],
    })
    timeline = build_timeline(project, tmp_path, probe_media=False, require_assets=False)
    assert timeline.duration == pytest.approx(2.13)
    monkeypatch.setattr("framekit.compose.which_ffmpeg", lambda: "ffmpeg")
    monkeypatch.setattr("framekit.compose.find_font", lambda _: None)
    compiled = compile_timeline(timeline, output=tmp_path / "out.mp4", work_dir=tmp_path)
    assert timeline.duration == pytest.approx(2.13)
    assert compiled.duration == pytest.approx(2.15)
    assert "atrim=0:2.1500" in compiled.filter_complex
    assert "apad" in compiled.filter_complex
    assert float(compiled.args[-2]) == pytest.approx(2.15)
