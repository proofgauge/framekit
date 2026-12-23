# framekit

CPU-only, code-driven video production and photorealistic post-processing.

`framekit` compiles a JSON or YAML timeline into a reproducible FFmpeg graph, then optionally applies CPU art-history looks and atmospheric weather. It runs on ordinary Linux, macOS, and Windows machines with Python 3.11+ and FFmpeg. No GPU, Remotion, or paid runtime is required.

Brand: **proofgauge** · License: **MIT**

日本語版: [README.ja.md](README.ja.md)

## Requirements

- Python 3.11 or newer
- FFmpeg and ffprobe on `PATH` (libx264, AAC, libass, freetype)
- Optional: Noto Sans JP / Noto Sans CJK for Japanese titles

## Install

```bash
git clone <this-repo> framekit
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
framekit look-sheet examples/assets/photo_a.png -o looks.png
framekit render examples/looks_rain.yaml --look oil-baroque -o baroque-rain.mp4
```

`--dry-run` prints the exact FFmpeg command, including the compiled `filter_complex`.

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
- SRT / VTT / ASS import, timing shift, and burn-in
- EBU R128 loudness (−14 LUFS default), BGM ducking, fades, sync offsets
- Aspect presets: 16:9, 9:16, 1:1, 4:5
- Fast low-resolution `preview` drafts
- Offline HTML timeline and grade previewer: `src/framekit/web/previewer.html`
- Art-history looks (`--look` / `look:`): baroque oil, church fresco/glass, sanguine, charcoal, ukiyo-e, and more
- Atmospheric rain, wind, and wetness on CPU

## CLI

| Command | Purpose |
| --- | --- |
| `framekit validate project.json` | Schema, model, and asset checks |
| `framekit preview project.json -o preview.mp4` | Low-res draft |
| `framekit render project.json -o out.mp4` | Full CPU render |
| `framekit render project.json --dry-run` | Print the FFmpeg command |
| `framekit probe out.mp4` | Duration, raster, streams |
| `framekit presets` | Grade, looks, aspect, templates |
| `framekit look clip.mp4 --look ukiyoe -o out.mp4` | Apply a look to video or stills |
| `framekit look-sheet plate.png -o looks.png` | Contact sheet of every look |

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
