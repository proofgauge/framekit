# framekit

CPU-only, code-driven video production and procedural image treatment.

`framekit` compiles a JSON or YAML timeline into a reproducible FFmpeg graph, then optionally applies CPU art-history-inspired looks and screen-space atmospheric effects. It targets ordinary Linux, macOS, and Windows machines with Python 3.11+ and FFmpeg; the automated CI tests run on Linux. No GPU, Remotion, or paid runtime is required.

Brand: **proofgauge** · License: **MIT**

日本語版: [README.ja.md](README.ja.md)

## Requirements

- Python 3.11 or newer
- FFmpeg and ffprobe on `PATH` (libx264, AAC, libass, freetype)
- Optional: Noto Sans JP / Noto Sans CJK for Japanese titles

For audio mixes with `normalize: false`, use an FFmpeg build with the
`alimiter` filter's `latency` option. Check with `ffmpeg -h filter=alimiter`.
Compensating for the limiter's lookahead keeps cues on time through the last sample.

## Install

```bash
git clone https://github.com/proofgauge/framekit.git framekit
cd framekit
python -m pip install -e .
framekit --version
```

## Quick start

```bash
python examples/generate_assets.py
framekit validate examples/slideshow.json
framekit preview examples/slideshow.json -o preview.mp4
framekit render examples/slideshow.json -o out.mp4
framekit render examples/slideshow.json -o out.mp4 --dry-run
framekit probe out.mp4
framekit look examples/assets/photo_a.png --look ukiyoe -o ukiyoe.png
framekit look-sheet examples/assets/photo_a.png -o looks.png
framekit render examples/looks_rain.yaml --look oil-baroque -o baroque-rain.mp4
```

`--dry-run` prints a **render plan**, including the compiled `filter_complex`.
It can read assets and use ffprobe to determine duration, but does not create output
directories, sidecars, or videos, run FFmpeg rendering/loudness measurement, or
run the look/weather pass. Planned temporary paths vary between invocations;
sidecars do not exist yet, and two-pass measured loudness values are not yet
available. The printed command is informational rather than a standalone script.

Each real `render` or `preview` stages its intermediate files in a unique temporary
directory next to the requested output. Only files from that run supply its titles
and subtitles; the loudness measurement uses only the selected audio inputs and
the same program-duration mix as the final composition. It does not decode
visual-only inputs or render text. Projects without audio clips in the encoded
program skip measurement and still produce a stereo silent track. The final
composition reuses the current run's sidecar files.
When all processing steps report success and the staged output is nonempty,
it replaces the destination. Failures detected before successful replacement leave
an existing delivery intact; temporary-directory cleanup may fail after replacement.
The video look/weather pass additionally requires whole RGB frames, at least one
processed frame, complete encoder writes, and successful exit of both streaming
processes. A truncated frame, nonzero decoder/encoder exit, or processing failure
prevents publication. Direct video `look` uses the same staged delivery and
source protection. The destination must not refer to a declared input file, a
symlink, or a directory.

The video look explicitly decodes the first video stream other than attached
cover art, at its probed raster. It does not silently select a larger secondary
video. Non-identity or unknown display transforms are rejected before decoding;
normalize such source orientation into the pixels first. Audio copying is
unchanged. See [FFmpeg stream selection and autorotation](https://ffmpeg.org/ffmpeg.html).
These are process and frame-integrity checks, not a guarantee of expected
duration, original timestamps, intended alternate stream choice, or visual quality. A decoder
that exits successfully but supplies fewer whole frames than expected is not
detected by these checks. The video look still assigns a constant output rate
from probed metadata; variable-rate input and exact audio/video synchronization
require separate verification.

Still-image `look`, `look-sheet`, and image-sequence-to-video `look` also protect
all declared inputs and stage their output in the same destination filesystem.
The image sequence encodes one complete RGB frame per input in order and requires
a successful encoder exit before publishing. If loading, processing, encoding, or
saving fails, an existing delivery is not replaced. The final filename retains
its output suffix for the requested encoder or image format. Image-sequence look
delivers a single video file, not a multi-file image pattern or playlist with
segments. If encoding creates auxiliary files in the private stage, the run is
rejected rather than publishing only part of the result.

For a numbered image sequence use `framekit look frames/*.png --fps 30000/1001 -o cut.mp4`.
This keeps the exact rate in both the effect clock and the encoder. A decimal
such as `29.97` still means exactly 29.97 frames per second.

When processing a constant-rate video, `look` passes the source fraction
(e.g. `30000/1001`) through to FFmpeg. If the reported average is invalid,
the nominal rate is tried next. See [frame rate handling](docs/parameters.md#source-video-frame-rate)
for fallbacks and variable-rate limits.

A post-render with no text overlays copies the existing video bytes in 1 MiB
chunks instead of buffering the entire video or re-encoding it. The copy
uses staged publication. For a direct no-text `burn_text_overlays` call, a
destination already referring to the same regular file is a no-op; unrelated
destination symlinks are rejected, as are missing or empty copy sources for
a distinct destination. This is a byte copy, not a media validity check.

The `render_project` return value records the compiled composition: its `work_dir`,
`args`, `command`, and sidecar paths refer to the temporary stage removed on normal
completion and cannot be replayed as-is. Use `compile_project` with an explicit
work directory for persistent compilation artifacts; it materializes sidecar
files as before, without executing the full render pipeline.

The look sheet is a low-resolution draft. These post looks approximate certain color,
contrast, contour, and texture effects; they do not reconstruct historical composition,
lighting geometry, paint layers, or printmaking. Inspect full-resolution renders and
see [the reference observations](docs/look-reference-notes.md), [stained-glass reference and CPU gate](docs/stained-glass-quality.md), and the
[visual quality review gate](docs/visual-quality-reference.md).

## Offline planning and grade sketch

Open [previewer.html](src/framekit/web/previewer.html) from the local checkout,
select a project JSON and optionally a still, then edit the recipe and leave
the field to refresh. Use the five grade sliders to sketch the appearance.
**Use shown grade values in JSON** explicitly copies those five numeric values
to the local JSON editor; it does not overwrite a file. Save or copy the edited
recipe yourself before running `framekit validate` and `framekit preview` or
`render`. The HTML canvas is a fixed-size sketch with different grade math
from FFmpeg; it is not the rendered video. See [the previewer guide](docs/previewer.md).

For recipes without local assets, `framekit validate project.json --no-assets`
checks the schema and nominal timeline without probing media. Video/audio
clips then require explicit durations. A real render still requires the assets.

## Minimal project

```json
{
  "name": "hello",
  "aspect": "16:9",
  "fps": 30,
  "grade": { "preset": "clean_photo" },
  "tracks": [
    {
      "id": "picture",
      "type": "video",
      "clips": [
        {
          "type": "image",
          "src": "assets/photo_a.png",
          "duration": 3,
          "camera": {
            "type": "kenburns",
            "from": { "x": 0.5, "y": 0.5, "zoom": 1.0 },
            "to": { "x": 0.54, "y": 0.46, "zoom": 1.14 },
            "easing": "ease-in-out"
          }
        }
      ]
    },
    {
      "id": "titles",
      "type": "text",
      "clips": [
        { "type": "title", "text": "Hello framekit", "start": 0.3, "duration": 2.0 }
      ]
    },
    {
      "id": "music",
      "type": "audio",
      "clips": [
        { "type": "audio", "src": "assets/bgm.wav", "duration": 3, "role": "bgm", "fade_in": 0.3, "fade_out": 0.5 }
      ]
    }
  ]
}
```

```bash
framekit render hello.json -o hello.mp4
```

## Features

- Multi-track timeline: video, image, color, text, overlay, audio
- Cuts and `xfade` transitions
- Ken Burns / pan / zoom with `linear`, `ease-in-out`, and `cubic` easing
- Grade controls: exposure, contrast, saturation, gamma, vignette, film grain, `.cube` LUTs
- Built-in looks: `cinematic`, `warm_film`, `teal_orange`, `clean_photo`, `monochrome_noir`
- Title cards and lower thirds via ASS / libass, including Japanese fonts
- SRT / VTT / ASS import, timing shift, and burn-in; see [subtitle format and restyling limits](docs/parameters.md#global-blocks) for WebVTT timed text, HLS, and ASS export
- EBU R128 loudness (−14 LUFS default), BGM ducking, fades, sync offsets (signed offsets shift the existing source, including its fades; see [audio timing](docs/parameters.md#audio-clips))
- Aspect presets: 16:9, 9:16, 1:1, 4:5
- Fast low-resolution `preview` drafts
- Offline HTML [nominal recipe timing and still/grade sketch](docs/previewer.md): `src/framekit/web/previewer.html` (not rendered playback or frame-level validation)
- Procedural art-history-inspired post looks (`--look` / `look:`): baroque oil, church fresco/glass, sanguine, charcoal, ukiyo-e, and more
- Atmospheric rain, wind, and wetness on CPU

## CLI

| Command | Purpose |
| --- | --- |
| `framekit validate project.json` | Schema, model, and asset checks |
| `framekit preview project.json -o preview.mp4` | Low-res draft |
| `framekit render project.json -o out.mp4` | Full CPU render |
| `framekit render project.json --dry-run` | Print the render plan without executing it |
| `framekit probe out.mp4` | Duration, raster, streams |
| `framekit presets` | Grade, looks, aspect, templates |
| `framekit look clip.mp4 --look ukiyoe -o out.mp4` | Apply a look to video or stills |
| `framekit look-sheet plate.png -o looks.png` | Contact sheet of every look |

### Check the finished MP4 before replacing an older file

```sh
framekit render project.json --verify -o delivery.mp4
framekit preview project.json --verify -o draft.mp4
```

The optional `--verify` flag decodes the staged output with FFprobe. Framekit
checks the video dimensions, rate and decoded frame count against the compiled
timeline. It checks stereo AAC, the sample rate and the timing of both streams.
A failed verification returns an error and leaves the previous destination in place.
Use this for unattended exports when the extra decode pass is affordable.
See [verification limits](docs/parameters.md#verifying-an-mp4) for tolerances.

For plain single-image PNG and JPEG clips, Framekit holds the fitted picture
for the requested frame interval on video and overlay tracks. Per-clip grades,
camera motion and multi-frame sources retain the original input loop.
A clip starting on frame 2 and lasting six frames occupies frames 2 through 7
(counting from zero). Frame 8 can show the next clip or the track underneath.
See [visual timing](docs/parameters.md#visual-clips) for the exact scope.

Put transparent images or video on an `overlay` track. For example,
`{"type": "image", "src": "label.png", "duration": 2, "opacity": 0.5}`
applies half of the label's original opacity to each pixel. For VP9 WebM
with alpha, use an FFmpeg build with the `libvpx-vp9` decoder.
See [overlay transparency](docs/parameters.md#overlay-transparency).

## Templates and docs

Built-in templates live in `src/framekit/templates/`:

- `slideshow.json`
- `quote_short.json`
- `product_showcase.json`
- `photoreal_grade.json`

See also:

- [docs/parameters.md](docs/parameters.md)
- [docs/grading.md](docs/grading.md)
- [docs/presets.md](docs/presets.md)
- [docs/looks.md](docs/looks.md)
- [docs/weather.md](docs/weather.md)
- [examples/](examples/)

## Tests

```bash
python -m pip install -e ".[dev]"
pytest
ruff check src tests examples
```

The suite compiles `filter_complex` graphs and runs real FFmpeg CPU renders, then checks the MP4 raster, duration, and audio streams with ffprobe.

## License

MIT © proofgauge
