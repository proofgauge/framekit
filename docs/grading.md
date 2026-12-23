# Grading

framekit grades on the CPU with FFmpeg filters. No GPU, OpenCL, or CUDA path is required.

## Order of operations

1. Fit or Ken Burns the clip to the canvas
2. Apply the clip `grade`
3. Compose tracks and transitions
4. Apply the project `grade`
5. Burn titles and subtitles so typography stays clean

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
