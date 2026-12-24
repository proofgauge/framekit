# Grading

framekit grades on the CPU with FFmpeg filters. No GPU, OpenCL, or CUDA path is required.

## Order of operations

1. Fit or Ken Burns the clip to the canvas
2. Apply the clip `grade`
3. Compose tracks and transitions
4. Apply the project `grade`
5. Apply the optional CPU look/weather pass to the composed image
6. Burn titles and subtitles afterwards so typography remains outside the look/weather pass

## Parameters

| Parameter | Filter | Neutral |
| --- | --- | --- |
| `exposure` | `exposure` | `0` stops |
| `contrast` | `eq` | `1` |
| `saturation` | `eq` | `1` |
| `gamma` | `eq` | `1` |
| `brightness` | `eq` | `0` |
| `temperature` | `colortemperature` | unset |
| `lut` | `lut3d` tetrahedral | unset |
| `sharpen` | `unsharp` | `0` |
| `vignette` | `vignette` | `0` |
| `grain` | `noise` | `0` |

Preview renders skip grain and sharpen so drafts stay fast.

## LUT files

Pass a Resolve / Adobe `.cube` 3D LUT:

```json
"grade": { "preset": "warm_film", "lut": "luts/show.cube" }
```

Relative paths resolve from the project JSON directory.

## Photoreal defaults

- `clean_photo` keeps saturation near unity and adds light sharpening
- `warm_film` lifts warmth and adds fine grain
- `cinematic` lowers saturation, adds vignette, and cools the shadows
- `teal_orange` pushes shadows toward teal and highlights toward orange
- `monochrome_noir` removes chroma and increases contrast

Clip grades and the project grade stack. Prefer a light clip correction plus one project look.


## Offline HTML sketch vs FFmpeg output

The [offline previewer](previewer.md) offers five controls for the project
grade: exposure (−3..3), contrast (0..3), saturation (0..3), gamma (0.1..3)
and vignette (0..1). These follow the corresponding recipe parameter ranges,
with the slider values displayed at a 0.01 step. The page applies a simple
8-bit RGB tone calculation and a canvas vignette; the FFmpeg filters above
have different transfer functions and can also apply color balance, LUT,
brightness, temperature, sharpening, grain, per-clip grades, and other
processing. A preset name does not make the HTML result a pixel match.

The sliders change only the local sketch. **Use shown grade values in JSON**
copies the five shown values into the editor's project grade, retaining the
preset, LUT and other recipe fields. It does not save a file. Copy or save the
edited JSON yourself, then validate and render with the CLI.

The previewer evaluates the same channel tone formula with a 256-entry
Float64 lookup table per graded canvas frame instead of three power evaluations
per pixel. Regression checks compare the optimized 8-bit RGBA values against
the prior scalar formula. Actual browser speed and visual agreement with the
full FFmpeg pipeline are separate checks, not established by this arithmetic
optimization.
