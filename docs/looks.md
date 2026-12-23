# Art-history looks

Looks run on the CPU with NumPy and Pillow after the timeline is composed. Titles and subtitles are burned afterwards so type stays readable.

```bash
framekit look plate.png --look ukiyoe -o plate-ukiyoe.png
framekit look clip.mp4 --look oil-baroque --rain 0.4 -o clip-baroque.mp4
framekit look-sheet plate.png -o looks.png
framekit render recipe.yaml --look cinema -o out.mp4
```

## Presets

| Look | Mechanics |
| --- | --- |
| `photoreal` | Clean filmic curve, detail preserved |
| `cinema` | Stronger film curve, teal shadows, warm highlights, light grain |
| `oil-baroque` | Kuwahara impasto, Caravaggio chiaroscuro, linen canvas |
| `church-fresco` | Warm plaster, faded mineral pigments, fresco tooth |
| `church-byzantine` | Gold-leaf glaze, iconic flats, dark contours |
| `church-stained-glass` | Leaded jewel mosaic |
| `renaissance-sanguine` | Red-chalk tone, cross-hatching, laid paper |
| `dessin-charcoal` | Graphite/charcoal hatching and crisp contours |
| `ukiyoe` | Flat mineral quantization, sumi outlines, washi grain |
| `pointillism` | Seurat-style stippled dots |
| `watercolor` | Soft wash, wet-edge pooling, cold-press paper |
| `illustration` | Cel quantization and ink contours |

Palettes are original numeric studies of material families. framekit does not ship scanned masterworks, pickle caches, or third-party style scripts.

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
