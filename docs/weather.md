# Atmospheric weather

The weather pass is CPU-only and deterministic for a given seed and frame index.

| Parameter | Range | Effect |
| --- | --- | --- |
| `rain` / `rain_intensity` | 0..1 | Density and opacity of falling streaks |
| `wind_angle` | -80..80 | Lean from vertical, degrees |
| `wind_strength` | 0..1 | Streak length and drift |
| `wetness` | 0..1 | Darker albedo, higher contrast, specular lift |

```bash
framekit render project.json --rain 0.6 --wetness 0.5 --wind-angle 22 --wind-strength 0.5 -o rain.mp4
```

If `rain` is set and `wetness` is omitted, wetness rises with rain so the plate looks progressively rained-on.

YAML:

```yaml
weather:
  rain_intensity: 0.6
  wind_angle: 22
  wind_strength: 0.5
  wetness: 0.45
```
