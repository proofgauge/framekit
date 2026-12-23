# framekit examples

Generate the synthetic stills, tone beds, captions, and LUT first:

```bash
python examples/generate_assets.py
```

Then validate and render:

```bash
framekit validate examples/slideshow.json
framekit preview examples/slideshow.json -o /tmp/slideshow-preview.mp4
framekit render examples/slideshow.json -o /tmp/slideshow.mp4
framekit render examples/photoreal_grade.json --dry-run
framekit look-sheet examples/assets/photo_a.png -o /tmp/look-sheet.png
framekit render examples/looks_rain.yaml -o /tmp/looks-rain.mp4
```
