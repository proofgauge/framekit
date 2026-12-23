#!/usr/bin/env python3
"""Generate small synthetic assets for examples and local smoke tests."""

from __future__ import annotations

import argparse
import math
import struct
import subprocess
import wave
from pathlib import Path


def write_wav(path: Path, *, seconds: float, freq: float, volume: float = 0.3, sample_rate: int = 48000) -> None:
    n = int(seconds * sample_rate)
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "w") as handle:
        handle.setnchannels(2)
        handle.setsampwidth(2)
        handle.setframerate(sample_rate)
        frames = bytearray()
        for i in range(n):
            t = i / sample_rate
            env = 1.0
            if t < 0.02:
                env = t / 0.02
            sample = int(max(-1.0, min(1.0, math.sin(2 * math.pi * freq * t) * volume * env)) * 32767)
            frames += struct.pack("<hh", sample, sample)
        handle.writeframes(frames)


def write_cube(path: Path, size: int = 5) -> None:
    lines = [
        'TITLE "framekit warm"',
        f"LUT_3D_SIZE {size}",
        "DOMAIN_MIN 0.0 0.0 0.0",
        "DOMAIN_MAX 1.0 1.0 1.0",
    ]
    denom = size - 1
    for b in range(size):
        for g in range(size):
            for r in range(size):
                rf = r / denom
                gf = g / denom
                bf = b / denom
                # Gentle warm lift in highlights, cooler shadows.
                rr = min(1.0, rf * 1.04 + 0.01)
                gg = min(1.0, gf * 1.01)
                bb = max(0.0, bf * 0.96)
                lines.append(f"{rr:.6f} {gg:.6f} {bb:.6f}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def run_ffmpeg(args: list[str]) -> None:
    subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", *args], check=True)


def generate(dest: Path) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    run_ffmpeg(
        [
            "-f",
            "lavfi",
            "-i",
            "gradients=s=1280x720:c0=0x1b3a4b:c1=0xc9a36a:x0=0:y0=0:x1=1280:y1=720",
            "-frames:v",
            "1",
            str(dest / "photo_a.png"),
        ]
    )
    run_ffmpeg(
        [
            "-f",
            "lavfi",
            "-i",
            "gradients=s=1280x720:c0=0x203a2e:c1=0xd9e2d0:x0=1280:y0=0:x1=0:y1=720",
            "-frames:v",
            "1",
            str(dest / "photo_b.png"),
        ]
    )
    run_ffmpeg(
        [
            "-f",
            "lavfi",
            "-i",
            "gradients=s=1080x1920:c0=0x2b1d3a:c1=0xf0c9a0:x0=0:y0=0:x1=0:y1=1920",
            "-frames:v",
            "1",
            str(dest / "photo_c.png"),
        ]
    )
    run_ffmpeg(
        [
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=1280x720:rate=24:duration=2",
            "-pix_fmt",
            "yuv420p",
            str(dest / "clip.mp4"),
        ]
    )
    write_wav(dest / "bgm.wav", seconds=8.0, freq=196.0, volume=0.22)
    write_wav(dest / "voice.wav", seconds=3.0, freq=440.0, volume=0.45)
    write_cube(dest / "warm.cube")
    (dest / "captions.srt").write_text(
        "1\n00:00:00,400 --> 00:00:02,400\nCPU-only timeline\n\n"
        "2\n00:00:02,600 --> 00:00:05,400\nPhotoreal grade, no GPU\n",
        encoding="utf-8",
    )
    (dest / "captions.vtt").write_text(
        "WEBVTT\n\n00:00:00.400 --> 00:00:02.400\nCPU-only timeline\n\n"
        "00:00:02.600 --> 00:00:05.400\nPhotoreal grade, no GPU\n",
        encoding="utf-8",
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-o", "--output", type=Path, default=Path(__file__).resolve().parent / "assets")
    args = parser.parse_args()
    generate(args.output)
    print(f"wrote synthetic assets to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
