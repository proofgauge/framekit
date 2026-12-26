"""Audio mixing: offsets, fades, BGM ducking, and EBU R128 loudness."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

from framekit.models import AudioMixSpec
from framekit.timeline import ResolvedClip, Timeline


@dataclass
class AudioInput:
    index: int
    clip: ResolvedClip


def _delay_ms(seconds: float) -> int:
    """Legacy non-negative delay, rounded to the nearest millisecond (ties to even)."""
    return max(0, int(round(seconds * 1000)))


def clip_audio_filters(
    item: ResolvedClip,
    *,
    input_index: int,
    sample_rate: int,
    label: str,
) -> str:
    clip = item.clip
    start = item.effective_start
    duration = item.duration
    parts = [
        f"[{input_index}:a]",
        f"atrim=start={clip.in_point:.4f}:duration={duration:.4f}",
        "asetpts=PTS-STARTPTS",
        f"aresample={sample_rate}",
        "aformat=sample_fmts=fltp:channel_layouts=stereo",
        f"volume={clip.volume:.4f}",
    ]
    if clip.fade_in > 0:
        parts.append(f"afade=t=in:st=0:d={min(clip.fade_in, duration):.4f}")
    if clip.fade_out > 0:
        fade = min(clip.fade_out, duration)
        parts.append(f"afade=t=out:st={max(0.0, duration - fade):.4f}:d={fade:.4f}")
    delay = _delay_ms(start)
    if delay:
        parts.append(f"adelay={delay}|{delay}")
    parts.append("apad")
    if start < 0.0:
        # Shift the already trimmed/faded clip, rather than restarting its content
        # or fades at time zero. Pad first so a physically short source stays silent
        # when the discarded portion extends beyond its last available sample.
        discard = round(-start * sample_rate)
        if discard:
            parts.extend([f"atrim=start_sample={discard}", "asetpts=PTS-STARTPTS"])
    chain = ",".join(parts[1:])
    return f"{parts[0]}{chain}[{label}]"


def _mix_labels(labels: list[str], dest: str, duration: float) -> str:
    if not labels:
        raise ValueError("no labels to mix")
    if len(labels) == 1:
        return f"[{labels[0]}]atrim=0:{duration:.4f},asetpts=PTS-STARTPTS[{dest}]"
    joined = "".join(f"[{label}]" for label in labels)
    return (
        f"{joined}amix=inputs={len(labels)}:duration=longest:dropout_transition=0:normalize=0,"
        f"atrim=0:{duration:.4f},asetpts=PTS-STARTPTS[{dest}]"
    )


def build_audio_graph(
    timeline: Timeline,
    audio_inputs: list[AudioInput],
    *,
    mix: AudioMixSpec,
    loudnorm_suffix: str = "",
) -> tuple[list[str], str]:
    """Return filter chains and the final audio label (without brackets)."""
    duration = timeline.duration
    sample_rate = mix.sample_rate
    filters: list[str] = []
    # Excluded clips must not participate in mixing or ducking. A caller may also
    # pass AudioInputs directly, without going through compile_timeline.
    audio_inputs = [
        audio for audio in audio_inputs if audio.clip.intersects_project(duration)
    ]

    if not audio_inputs:
        filters.append(
            f"anullsrc=r={sample_rate}:cl=stereo,atrim=0:{duration:.4f},asetpts=PTS-STARTPTS[aout]"
        )
        return filters, "aout"

    buckets: dict[str, list[str]] = {"bgm": [], "voice": [], "sfx": []}
    for index, audio in enumerate(audio_inputs):
        role = audio.clip.clip.role or "sfx"
        label = f"ac{index}"
        filters.append(
            clip_audio_filters(
                audio.clip,
                input_index=audio.index,
                sample_rate=sample_rate,
                label=label,
            )
        )
        buckets.setdefault(role, []).append(label)

    mixed_roles: list[str] = []
    if buckets["voice"]:
        filters.append(_mix_labels(buckets["voice"], "voice_raw", duration))
        mixed_roles.append("voice")
    if buckets["bgm"]:
        filters.append(_mix_labels(buckets["bgm"], "bgm_raw", duration))
        mixed_roles.append("bgm")
    if buckets["sfx"]:
        filters.append(_mix_labels(buckets["sfx"], "sfx_raw", duration))
        mixed_roles.append("sfx")

    duck_bgm = any(
        (audio.clip.clip.duck if audio.clip.clip.duck is not None else audio.clip.clip.role == "bgm")
        for audio in audio_inputs
        if (audio.clip.clip.role or "sfx") == "bgm"
    )

    final_inputs: list[str] = []
    if "voice" in mixed_roles and "bgm" in mixed_roles and duck_bgm:
        filters.append("[voice_raw]asplit=2[voice_mix][voice_sc]")
        filters.append(
            "[bgm_raw][voice_sc]sidechaincompress="
            "threshold=0.05:ratio=8:attack=25:release=280:makeup=1:knee=4[bgm_ducked]"
        )
        final_inputs.extend(["bgm_ducked", "voice_mix"])
    else:
        if "bgm" in mixed_roles:
            final_inputs.append("bgm_raw")
        if "voice" in mixed_roles:
            final_inputs.append("voice_raw")
    if "sfx" in mixed_roles:
        final_inputs.append("sfx_raw")

    filters.append(_mix_labels(final_inputs, "amixed", duration))

    if mix.normalize:
        filters.append(
            f"[amixed]loudnorm=I={mix.loudness:.2f}:TP={mix.true_peak:.2f}:LRA={mix.lra:.2f}"
            f"{loudnorm_suffix}[aout]"
        )
    else:
        # Flush the lookahead before trimming. Without compensation, the
        # limiter shifts every cue and drops the last 239 samples at 48 kHz.
        filters.append(
            f"[amixed]alimiter=limit=0.95:latency=1,atrim=0:{duration:.4f}[aout]"
        )
    return filters, "aout"


def loudnorm_measure_suffix() -> str:
    return ":print_format=json"


def parse_loudnorm_stats(stderr: str) -> dict[str, str] | None:
    match = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", stderr, re.DOTALL)
    if not match:
        return None
    try:
        data = json.loads(match.group(0))
    except json.JSONDecodeError:
        return None
    required = ("input_i", "input_tp", "input_lra", "input_thresh", "target_offset")
    if not all(key in data for key in required):
        return None
    return {key: str(data[key]) for key in required}


def loudnorm_apply_suffix(stats: dict[str, str], mix: AudioMixSpec) -> str:
    return (
        f":measured_I={stats['input_i']}"
        f":measured_TP={stats['input_tp']}"
        f":measured_LRA={stats['input_lra']}"
        f":measured_thresh={stats['input_thresh']}"
        f":offset={stats['target_offset']}"
        f":linear=true:print_format=summary"
    )
