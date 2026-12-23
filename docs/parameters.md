# Project parameters

framekit projects are UTF-8 JSON or YAML recipes validated by `src/framekit/schema/project.schema.json`. YAML is loaded with `safe_load` only.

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

## Tracks

Each track has `id`, `type` (`video`, `overlay`, `text`, `audio`), and `clips`.

Clips without `start` are placed sequentially. An outgoing `xfade` overlaps the next clip.

### Visual clips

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

`x` / `y` are normalized crop centers. `zoom` is `>= 1`. Easing is `linear`, `ease-in-out`, or `cubic`. Optional `keyframes` use normalized `t` from 0 to 1.

### Text clips

`title` and `lower_third` require `text`. Lower thirds may include `subtitle`. Styling lives in `style` (`font_size`, `color`, `outline`, `align`, `margin_v`, `fade`).

### Audio clips

| Field | Default | Notes |
| --- | --- | --- |
| `role` | `sfx` | `bgm`, `voice`, or `sfx` |
| `volume` | `1.0` | Linear gain |
| `fade_in` / `fade_out` | `0` | Seconds |
| `duck` | true for `bgm` | Sidechain compress against `voice` |
| `offset` | `0` | Extra sync shift in seconds |

## Global blocks

```json
"grade": { "preset": "clean_photo", "lut": "assets/warm.cube" },
"subtitles": { "src": "assets/captions.srt", "burn_in": true, "offset": 0.0 },
"audio": { "normalize": true, "loudness": -14, "true_peak": -1.5, "two_pass": true }
```

Subtitle sources may be `.srt`, `.vtt`, or `.ass`.

## CLI

```bash
framekit validate project.json
framekit preview project.json -o preview.mp4
framekit render project.json -o out.mp4
framekit render project.json -o out.mp4 --dry-run
framekit probe out.mp4
framekit presets
```
