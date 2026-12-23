# Presets

List everything from the CLI:

```bash
framekit presets
framekit presets --json
```

## Aspect

| Name | Default canvas |
| --- | --- |
| `16:9` | 1920×1080 |
| `9:16` | 1080×1920 |
| `1:1` | 1080×1080 |
| `4:5` | 1080×1350 |

Override with explicit `width` and `height`.

## Grade presets

| Preset | Intent |
| --- | --- |
| `cinematic` | Cooler shadows, restrained saturation, vignette, light grain |
| `warm_film` | Warm temperature, mild grain, gentle contrast |
| `teal_orange` | Complementary shadow/highlight split |
| `clean_photo` | Neutral photoreal cleanup and sharpening |
| `monochrome_noir` | High-contrast black and white with vignette |

Any numeric grade field overrides the preset.

## Art-history looks

`photoreal`, `cinema`, `oil-baroque`, `church-fresco`, `church-byzantine`, `church-stained-glass`, `renaissance-sanguine`, `dessin-charcoal`, `ukiyoe`, `pointillism`, `watercolor`, `illustration`.

See [looks.md](looks.md) and [weather.md](weather.md).

## Templates

Built-in JSON templates ship in `framekit.templates`:

- `slideshow.json` — Ken Burns stills, titles, BGM
- `quote_short.json` — 9:16 quote card with burned-in captions
- `product_showcase.json` — 4:5 product reel with lower third and ducked BGM
- `photoreal_grade.json` — video plate, `.cube` LUT, warm film look

Copy a template, point `src` at your media, then:

```bash
framekit validate my_project.json
framekit render my_project.json -o out.mp4
```

## Transitions

`transition_out.name` accepts FFmpeg `xfade` names such as `fade`, `wipeleft`, `smoothleft`, `dissolve`, and `fadeblack`. Use `"type": "cut"` for a hard cut.
