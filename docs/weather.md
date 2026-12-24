# Atmospheric weather

The weather pass is CPU-only. For a fixed seed, dimensions, and weather settings,
its rain field is deterministic at a given time in seconds, independently of the
frame index or rendering order. Rain pixels intentionally change from the 1.0.0
implementation; the no-rain and wetness-only paths retain their behavior.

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

## Motion and its limits

Rain streaks are a procedural **2D screen-space effect**, not a calibrated
fluid, atmospheric, or optical simulation. Each streak has a fixed seeded
identity, length, opacity and speed variation. Its position advances with
elapsed time along its own streak direction; both axes wrap in a domain
padded beyond the visible canvas so a point returns only after its whole
streak has left the image. This avoids frame-by-frame independent respawning
and the disappearance of the rain field during a long, windy shot.
The renderer retains no history across frames; the particle table has the
same bounded count as the previous implementation. Different canvas sizes
or weather settings need not give identical pixels. The effect's screen-space
motion is not a measurement of wind velocity or drop size.

Rain, wetness and active rain controls must be finite; the existing finite
rain/wetness/wind-strength clipping ranges are unchanged. When rain is absent,
unused wind and weather time controls do not affect the output. The supported
motion domain is ordinary video timestamps in seconds; extremely large times
beyond floating-point advection precision are not a meaningful use of this
screen-space effect.

[NASA's Global Precipitation Measurement FAQ](https://gpm.nasa.gov/resources/faq/how-fast-do-raindrops-fall)
describes the dependence of real raindrop motion on drop size and air motion.
That is a design motivation for varying apparent streak speeds, not a source
of pixel velocities or calibrated parameters for this effect.

## Acceptance checks before adopting the motion change

Run the targeted rain continuity tests, the existing weather render tests,
the full test suite and lint in an authorized executable environment.
The candidate tests check the same seed/time across frame indices, particle
identity and direction, invisible wrapping, coverage in both wind directions
out to one hour, and unchanged no-rain/wetness-only output. They do not by
themselves establish realistic cinematography.

Render old and new versions with the same source, settings, seed, resolution,
frame timestamps and CPU. Inspect ordinary viewing size and enlarged crops,
at 24/30/60 FPS, including an early interval and a late interval in a 15-minute
shot. Confirm continuous, consistently directed streaks without visible wrap
pops, loss of density, unintended flicker, or obscured subjects, then measure
runtime and peak memory at preview size and 1920×1080. Compare to appropriately
licensed real rain footage with comparable viewpoint and wind conditions
before claiming a visual realism improvement. A candidate reference is
[Rain 2.gif](https://commons.wikimedia.org/wiki/File:Rain_2.gif); its actual
imagery and motion have not been inspected for this change. Verify the
media-specific rights and suitability before reuse. No reference images
or clips are bundled.

The exact rain candidate passed the existing Linux CI on Python 3.11 and
3.12 (run [51578717178](https://github.com/proofgauge/framekit/actions/runs/51578717178)),
including the added stability tests. Combined-branch validation, matched output
comparison, and visual acceptance remain separate. This does not establish
photorealism.
