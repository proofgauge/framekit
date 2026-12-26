# Project parameters

framekit projects are UTF-8 JSON or YAML recipes validated by `src/framekit/schema/project.schema.json`. YAML is loaded with `safe_load` only. All numeric model fields must be finite; nonnumeric values, NaN, and positive or negative infinity are rejected at recipe validation rather than reaching FFmpeg. Finite signed offsets remain valid. The Python model's existing numeric-string coercion is unchanged; CLI recipes must still satisfy the JSON Schema's numeric field types. This does not guarantee that arbitrarily large finite requests are renderable.

## Canvas

| Field | Type | Default | Notes |
| --- | --- | --- | --- |
| `name` | string | `untitled` | Project label |
| `aspect` | `16:9` \| `9:16` \| `1:1` \| `4:5` | `16:9` | Used when width/height are omitted |
| `width` | int | aspect preset | Output width in pixels |
| `height` | int | aspect preset | Output height in pixels |
| `fps` | number | `30` | Constant output frame rate |
| `background` | `#RRGGBB` | `#000000` | Canvas / letterbox color |
| `duration` | number | computed | Optional hard duration |
| `font` | path or family | discovered | Prefers Noto Sans JP / CJK |
| `look` | look name | unset | Art-history look, see [looks.md](looks.md) |
| `weather` | object | unset | `rain`, `wind_angle`, `wind_strength`, `wetness` |

Output video uses even raster dimensions (odd requested dimensions round down
by one pixel). Preview additionally applies its size/rate limits.

## Tracks

Each track has `id`, `type` (`video`, `overlay`, `text`, `audio`), and `clips`.

Clips without `start` are placed sequentially. An outgoing `xfade` overlaps the next clip.

On **video tracks**, time zero is the whole program's time zero, not the first
clip's start. Explicit starts win: an initial or intermediate gap stays a gap.
The canvas background is visible where no visual track occupies a frame, and
later video tracks cover earlier tracks only during their occupied intervals.
The background also fills the remaining program duration after the last clip.

A missing start places the next visual clip after a cut or the outgoing
xfade, limited by both clip lengths. With explicit starts, the transition
uses the actual overlap (up to the requested fade and clip-length limit).
Exact contact is a cut, not an implicit fade. Reverse ordering, overlapping
clips without a matching transition, excess overlap, and three simultaneous
clips within one video track are rejected instead of silently moving clips.

Video start/end boundaries are rounded independently to the nearest output
frame (including preview FPS); an interval that rounds to zero frames, or a
fade that consumes a complete clip on that grid, is rejected. A computed
program end is rounded to the nearest frame; an explicit hard `duration` is
rounded down so it cannot intentionally add a frame beyond that limit, and
a program with no output frames is rejected. The final video/command duration
is the frame-grid duration (within half a frame of a computed end, and less
than one frame shorter than a hard limit). This avoids an unintended last
background frame and keeps cuts/gaps from accumulating fractional-frame
shifts. The compiler uses this one encoded program duration for the audio
mix, loudness measurement graph, and final output. The input timeline still
retains its nominal edit times. Subtitle/title times use their existing text
timestamp resolution and are sampled on the output frame clock.

Overlay tracks use the same half-open frame intervals; empty regions do not
paint the lower track. Continuous video cuts and fades are composed as one
run, with adjacent cuts batched in one concat operation and gaps separating
runs. When at least one frame remains after source trimming and resampling, a
visual source shorter than its declared frame count is held on its last frame
within that interval, rather than moving a later cut earlier. An empty trimmed
source has no frame to hold. During a real render, each file-backed visual
span is checked on the same prepared frame stream before the hold: a
one-frame validation output goes to a null muxer, not the exported video.
If no frame reaches that output, the render fails rather than silently
showing the lower track or background. A dry plan still creates no output.
Staged delivery preserves a previous output on failure. This requires
FFmpeg's `-abort_on empty_output_stream` support; see
[FFmpeg documentation](https://ffmpeg.org/ffmpeg.html). Completely off-program video/overlay spans
under a hard duration are omitted from the render graph; declared assets
are still validated. Source paths and per-clip LUT paths are checked separately,
so a LUT on a color clip is also checked even though that clip has no `src`.
An explicit `framekit validate --no-assets` bypasses file existence
checks; it does not establish that a recipe's media can be rendered.
The compiler keeps FFmpeg xfade inputs at a common
constant frame rate, raster, pixel format and time base
([FFmpeg filter documentation](https://ffmpeg.org/ffmpeg-filters.html#xfade)).

### Overlay transparency

For images and videos on an `overlay` track, use straight (unassociated)
alpha. Framekit multiplies the decoded alpha by the clip's `opacity`
(0 to 1, default 1). A half-transparent pixel at opacity 0.5 covers
one quarter of the lower track. With `fit: contain`, any added margins
stay transparent. Sources without an alpha channel start opaque.
Use the main `video` track for full-frame cuts. The exported MP4 is opaque.

Converting an overlay to plain YUV before compositing used to erase its
mask. The overlay now carries alpha through fitting and any last-frame
hold. For clip grades, the color and mask travel separately so that
a brightness adjustment cannot change coverage. Camera motion applies
the same crop to both. The final mix is 8-bit 4:2:0, so thin colored
edges can lose chroma detail.

A VP9 stream in a `.webm` or `.mkv` file tagged `alpha_mode=1` needs
the FFmpeg `libvpx-vp9` decoder to read the separate mask. Framekit
selects it for that input when probing assets. An asset-free plan
cannot infer this option. Recompile with the media present before use.

Run `python -m pytest -q tests/test_overlay_alpha.py` to decode the
preview and final renders and check mask levels, frame boundaries,
moving crops and short clips. Video fixtures require the corresponding
encoders. A separate integration check used a 640×360 VP9 nameplate
on blue from 0.5 to 1.5 seconds in a two-second 1280×720 edit at 24 fps.
The upper-left background stayed blue for all 48 frames, up from 24.
Text remained visible during the overlay. Both output streams lasted
two seconds. Over three paired Linux runs on two logical CPUs with
FFmpeg 7.1.5, median FFmpeg CPU time was 0.57 seconds (previously 0.63)
and median peak RSS was 266 MiB (previously 263). These are local
measurements of the render step and include run-to-run variation.

### Checking the last frame before a gap

The compositor places each constant-rate run on the canvas in integer frame
ticks. Converting the offset to microseconds separately from the frame times
could end a clip one tick early. The file would still have the expected
duration and frame count. Run `python -m pytest -q tests/test_gap_frames.py`
to check the decoded colors on both sides of the cuts and the order of a
moving source on video and overlay tracks.

For a larger check, use a black 1280×720 canvas at 30 fps. Place red, green,
blue, yellow, magenta and cyan cards of 6, 20, 22, 18, 5 and 7 frames each,
with two black frames before every card. On Linux with FFmpeg 7.1.5, the
previous build (`4e911a098`) showed black at zero-based frames 29, 53, 80
and 89. All 90 center pixels matched their expected colors after the change
(10 levels of tolerance per RGB channel). Both streams lasted three seconds.
Across three runs per build on one logical CPU, median FFmpeg CPU time was
1.40 s before and 1.42 s after. Peak RSS stayed near 254 MiB in both builds.
This short test measures frame placement and gives no throughput guarantee.

### Visual clips

For an ungraded `image` clip with a static camera, the compiler checks the
header of a local PNG or JPEG. If it identifies one picture, FFmpeg decodes
and fits it once. The existing frame hold supplies the exact interval, including
fades and overlay boundaries. A source with no decoded frames still fails the
render. Framekit keeps the input loop for unrecognized headers, multi-frame
images, paths containing `%`, per-clip grades (including animated grain), and
camera transforms. Project-wide treatments still run on the composed timeline.

In a local FFmpeg 7.1.5 comparison, a 12-second 1920×1080 edit at 24 fps
used twelve generated PNGs and eleven half-second fades. Changing only the
still input loop reduced FFmpeg CPU time from 81.63 s to 56.77 s in that
run. Both MP4 files were byte-identical. This comparison preceded the separate
audio timing change. Performance depends on the source, codec and filter graph.
The regression tests compare decoded RGB for JPEG/PNG fades and overlays
at 24 and 30000/1001 fps with the input loop forced on and off.

| Field | Applies to | Notes |
| --- | --- | --- |
| `type` | all | `video`, `image`, `color`, `title`, `lower_third` |
| `src` | video, image | Path relative to the project file |
| `in` | video | Source in-point in seconds |
| `duration` | all | Required for images if you want a non-default length; images default to 3s |
| `fit` | video, image | `cover` (default) or `contain` |
| `camera` | video, image | Ken Burns / pan / zoom |
| `grade` | visual | Per-clip grade, overrides nothing globally |
| `transition_out` | visual | `{ "type": "xfade", "name": "fade", "duration": 0.5 }` |

### Camera

```json
{
  "type": "kenburns",
  "from": { "x": 0.5, "y": 0.5, "zoom": 1.0 },
  "to": { "x": 0.54, "y": 0.46, "zoom": 1.14 },
  "easing": "ease-in-out"
}
```

`x` / `y` are normalized crop centers within the center-cropped, cover-fit
source. `zoom` is `>= 1`; the crop window is clamped to the fitted image.
Easing is `linear`, `ease-in-out`, or `cubic`. Optional `keyframes` use
normalized `t` from 0 to 1. A non-static camera with identical poses and zoom
above 1 still applies its requested fixed crop. Explicit `type: static` and
`fit: contain` bypass the camera transform.

Both cover and contain fit according to the input display aspect ratio,
including known non-square sample aspect ratios (anamorphic video), before
composing square-pixel output. Cover center-crops; contain letterboxes using
the project background. Intermediate scaled dimensions round to even pixels,
so the ratio is subject to raster rounding.

For a video using a cover-fit camera transform, the trimmed source is resampled
to the output frame rate before the one-output-frame-per-input-frame zoompan
operation. This preserves source-time playback when source and output FPS
differ; frames may be duplicated or dropped on the frame grid, not sped up
or slowed down. Image loops already supply frames at the output rate;
no-camera and explicit static paths need no pre-zoompan resampling.
See [FFmpeg zoompan](https://ffmpeg.org/ffmpeg-filters.html#zoompan).

### Text clips

`title` and `lower_third` require `text`. Lower thirds may include `subtitle`. Styling lives in `style` (`font_size`, `color`, `outline`, `align`, `margin_v`, `fade`).

### Audio clips

| Field | Default | Notes |
| --- | --- | --- |
| `role` | `sfx` | `bgm`, `voice`, or `sfx` |
| `volume` | `1.0` | Linear gain |
| `fade_in` / `fade_out` | `0` | Seconds |
| `duck` | true for `bgm` | Sidechain compress against `voice` |
| `offset` | `0` | Signed sync shift in seconds (positive = later, negative = earlier) |

For audio clips on audio tracks, the effective placement is `start + offset`,
with the same clip duration. Omitted starts still follow nominal sequential
placement; shifting one clip does not shift the next. Automatic project duration
uses the shifted end, while an explicit `project.duration` is a hard limit.
As described under time placement, the encoded program duration is quantized
once to the output frame grid: the computed end can shorten or extend by up to
half a frame, and a hard limit rounds down. The same duration governs audio
inclusion, mixing and the render command.
Clips entirely before time zero or starting at/after that limit do not enter the
mix; if none remain, the output audio is silent. If every clip ends at or before
zero and no other track defines a positive duration, set `project.duration`.

A negative effective start discards the corresponding leading source samples
*after* source in-point trimming and clip-local fades, preserving their original
phase. It never restarts the source at zero or invents missing content. The
compiler keeps the existing positive-delay rounding to the nearest millisecond
(Python round, ties to even) and rounds the negative crop to a sample at the mix
sample rate. These are timing resolutions, not a guarantee of bit-exact output
through AAC encoding. Asset validation still checks all declared sources.

With input audio and `normalize: false`, the limiter uses
[`alimiter` latency compensation](https://ffmpeg.org/ffmpeg-filters.html#alimiter)
to flush the last samples before trimming to program duration. With the default
5 ms lookahead at 48 kHz, leaving compensation off delayed a test impulse by
239 samples and discarded the tail. The PCM regression checks the first,
middle and last impulse at five rates and with positive and negative offsets.
Check `ffmpeg -h filter=alimiter` for the required `latency` option.
The loudness-normalized path uses a separate filter.

FFmpeg references: [adelay](https://ffmpeg.org/ffmpeg-filters.html#adelay),
[atrim](https://ffmpeg.org/ffmpeg-filters.html#atrim),
[apad](https://ffmpeg.org/ffmpeg-filters.html#apad), and
[asetpts](https://ffmpeg.org/ffmpeg-filters.html#setpts_002c-asetpts).

## Global blocks

```json
"grade": { "preset": "clean_photo", "lut": "assets/warm.cube" },
"subtitles": { "src": "assets/captions.srt", "burn_in": true, "offset": 0.0 },
"audio": { "normalize": true, "loudness": -14, "true_peak": -1.5, "two_pass": true }
```

Subtitle sources may be `.srt`, `.vtt`, or `.ass`.

WebVTT import follows the [WebVTT file and timing syntax](https://www.w3.org/TR/webvtt/)
for caption timing: `MM:SS.mmm` or `HH:MM:SS.mmm` (two or more hour digits),
including tab-separated cue settings, optional cue IDs, and overlapping cues
in start-time order. Timing lines take precedence over NOTE, STYLE, and REGION
keywords (which can also be cue IDs); untimed metadata/comment blocks are
skipped. Invalid timings, duplicate IDs and reversed/out-of-order cues are
rejected. UTF-8 BOM and CR, LF or CRLF line endings are accepted; only empty
lines delimit blocks, and nonempty whitespace lines in captions are retained.
Empty caption payloads are omitted.

WebVTT is imported as timed text for framekit's ASS restyling, not a complete
browser parser/conformance checker. Cue positioning, CSS, regions, voice/ruby
markup and inline timing are not interpreted. Inline tags are stripped, then
HTML character references are decoded once (for example, `&lt;i&gt;` becomes
literal `<i>` text). The original SRT timing and tag-stripping behavior is
unchanged. HLS segmented subtitle playback is unsupported; an
[`X-TIMESTAMP-MAP` header](https://www.rfc-editor.org/rfc/rfc8216#section-3.5)
is rejected rather than assuming a media-clock offset. The existing ASS
exporter's centisecond rounding and literal brace/backslash escaping limits
remain separate from this import change.

Run the WebVTT regression tests and ASS timing checks as part of release QA.

## CLI

`framekit validate project.json --no-assets` also skips media probing. The schema and nominal timeline still apply, so video and audio clips need explicit durations. This is not a complete FFmpeg/frame-grid or output check; render with actual assets to test those paths.

```bash
framekit validate project.json
framekit preview project.json -o preview.mp4
framekit render project.json -o out.mp4
framekit render project.json -o out.mp4 --dry-run
framekit probe out.mp4
framekit presets
```

## Source video frame rate

The video look path decodes one RGB image per frame. Rebuilding its clock from
a four-decimal approximation changes NTSC timing. The probe now selects the
first positive finite rate from FFmpeg's `avg_frame_rate` and `r_frame_rate`.
For example, `0/0` followed by `24000/1001` uses the latter. The public `fps`
field stays numeric when a valid rate exists. Detailed stream reports also
provide the reduced fraction as `frame_rate` when either field is present.

A reported but unusable rate stops processing before encoding. Old probe
records without either field retain the 30 fps fallback. This path produces
a constant-rate output. It cannot reproduce individual variable-rate timestamps.

### Regression check

For each rate below, 60 frames of a 160×90 FFmpeg test pattern were passed
through the default video post process. Frame counts were decoded and
stream durations were read with ffprobe. The decoded RGB images were byte
identical between the old and updated encodes on the same machine.

| Input fps | Previous output fps | Updated output fps | Updated duration |
| --- | --- | --- | --- |
| 24000/1001 | 2997/125 | 24000/1001 | 2.5025 s |
| 30000/1001 | 2997/100 | 30000/1001 | 2.002 s |
| 24 | 24 | 24 | 2.5 s |

## Image sequence frame rate

`framekit look frame-*.png --fps 24000/1001 -o reel.mp4` sets a constant
rate for the entire sequence. The default is 24 fps. The same ratio sets
the encoder rate, the frame times used by looks and weather, and the duration
of weather effects. Frame zero starts at zero. Frame i starts at i divided by
the rate. The sequence lasts for the frame count divided by the rate.

Use a fraction for NTSC rates. A decimal such as `23.976` means exactly
2997/125. In Python, `process_image_sequence` accepts a string, `Fraction`
or a numeric value. Floats are approximated with a denominator of at most
one million. Reduced ratios must have positive 32-bit signed components.

A local comparison encoded the same 60 generated 160×90 PNG frames per rate
and decoded all 180 output frames. At 24000/1001 and 30000/1001, ffprobe
reported the requested fractions and durations of 2.5025 s and 2.002 s.
The 24 fps control lasted 2.5 s. The decoded RGB bytes matched the previous
four-decimal implementation for all three cases.

In one Linux run, Python used 0.20 s of CPU before the change and 0.12 s
after it. Peak resident memory was 50.4 and 50.1 MiB respectively. Child
processes including FFmpeg and ffprobe used 1.57 and 2.03 CPU seconds.
These are observations from one run with concurrent workloads. The purpose
of this change is to preserve timing.

## Verifying an MP4

`framekit render` and `framekit preview` accept `--verify`. Python callers can
set `render_project(..., verify=True)`. This adds a full FFprobe decoding pass
after all composition, effects and text passes, before the final file rename.
It applies to the standard fixed-rate H.264 and stereo AAC MP4 pipeline.
Combining it with `--dry-run` only describes the step.

Verification requires exactly one stream of each type. The decoded video
frame count and dimensions must equal the compiled plan, including preview
scaling. The average rate must agree to a relative tolerance of 0.00001
or 0.000001 fps absolute. Video start time and duration allow 2 ms for
timestamp rounding. Audio timing and decoded AAC-LC packet count allow
one 1,024-sample access unit plus 2 ms for padding and edit rounding.
An error-level FFprobe diagnostic fails the check even when the process
returns zero.

The checks cover stream structure and timing. Inspect the pictures, mix and
content separately. A decodable video can still contain unintended silence,
a frozen frame or an incorrect title. No automatic content approval occurs.
