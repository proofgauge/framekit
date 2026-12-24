# Art-history looks

Looks run on the CPU with NumPy and Pillow after the timeline is composed. Titles and subtitles are burned afterwards so type stays readable.

```bash
framekit look plate.png --look ukiyoe -o plate-ukiyoe.png
framekit look clip.mp4 --look oil-baroque --rain 0.4 -o clip-baroque.mp4
framekit look-sheet plate.png -o looks.png
framekit render recipe.yaml --look cinema -o out.mp4
```

## Which input/output to choose

- One still image and an image destination (for example `plate.png` to `plate-ukiyoe.png`) produce a still.
- One still or an ordered list of still images and a video destination produce an image-sequence video; `--fps` sets that sequence rate. Each image occupies one frame.
- One video input uses the video stream, raster and rate from probing. The video look's orientation and stream-selection limitations are described in the [README](../README.md).
- `--preview` on direct `look` selects simpler look settings where supported; it does not supply a resolution-downscale setting. `framekit look-sheet` uses small 240-pixel-wide tiles to compare sketches, not final output. The project `preview` command is the separate low-resolution video render.
- Keep source and destination distinct. Video, still, image-sequence video and contact-sheet outputs all use the shared staging and declared-input protection. Image sequences create a single video file; multi-file patterns and segmented playlists are not published as a partial bundle.

## Presets

| Look | Mechanics |
| --- | --- |
| `photoreal` | Clean filmic curve, detail preserved |
| `cinema` | Stronger film curve, teal shadows, warm highlights, light grain |
| `oil-baroque` | Kuwahara impasto, Caravaggio chiaroscuro, linen canvas |
| `church-fresco` | Warm plaster, faded mineral pigments, fresco tooth |
| `church-byzantine` | Gold-leaf glaze, iconic flats, dark contours |
| `church-stained-glass` | Leaded jewel mosaic |
| `church-stained-glass-articulated` | **Experimental:** source-guided panes and local light/detail (see [quality gate](stained-glass-quality.md#articulated-look-experiment)) |
| `renaissance-sanguine` | Red-chalk tone, cross-hatching, laid paper |
| `dessin-charcoal` | Graphite/charcoal hatching and crisp contours |
| `ukiyoe` | Flat mineral quantization, source-color-guided ink, washi grain |
| `pointillism` | Seurat-style stippled dots |
| `watercolor` | Soft wash, wet-edge pooling, cold-press paper |
| `illustration` | Cel quantization and ink contours |

Palettes are original numeric studies of material families. framekit does not ship scanned masterworks, pickle caches, or third-party style scripts.

The ukiyo-e contour experiment changes ink placement: it now follows local source RGB boundaries rather than boundaries introduced by quantization. Palette values, wash, texture and ink color/strength are unchanged. It can suppress false contour marks on smooth gradients, but cannot infer an artist's intended linework, guaranteed noise rejection, or calibrated pigment behavior. See the experiment criteria in [reference notes](look-reference-notes.md).

These are procedural post-processing looks, not recreations of historical
painting or printing methods. The input's lighting, perspective, layout, and
subject shape remain decisive. Color quantization uses squared RGB distance,
not a perceptual or pigment model. Preview/contact-sheet images are small
drafts; inspect the full-resolution result before adopting a look. See the
[reference observations and validation status](look-reference-notes.md), including the [stained-glass reference and CPU gate](stained-glass-quality.md) and [stable local tone filter](stable-tone-filter.md).

## Recipe YAML

```yaml
look: ukiyoe
weather:
  rain: 0.4
  wind_angle: 16
  wind_strength: 0.4
  wetness: 0.35
```

`--look` on the CLI overrides the recipe.
