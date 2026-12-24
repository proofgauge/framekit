# Stable local tone filtering

The previous float32 summed-area box filter could subtract four large prefix sums to calculate a small local average. On large frames, cancellation can alter a nominally constant tone depending on its image position. This is unrelated to an artist's intended shading and may be particularly apparent in broad painted backgrounds.

The corrected separable filter uses float64 prefixes in 128-line strips, then returns float32 local means. The strip bound limits scratch allocations while preserving edge padding, output dimensions, radius semantics, and zero-radius no-op. No new dependency or model is needed. Direct-reference tests compare small RGB/grayscale arrays, large constant fields, and gradient points across strip boundaries. A diagnostic reports measured old/new constant-field error; shared CI does not establish full-resolution rendering speed or a perceptual artistic improvement.

These tests correct numerical accuracy, not the design of a particular historical painting style. Compare complete old/new rendered images before judging a change in appearance.

Observed on the exact candidate's [CI run 51583173284](https://github.com/proofgauge/framekit/actions/runs/51583173284): both Python environments measured a maximum constant-tone error of 0.01583335 (old) and 0.00000000 (new) on the 1080×1920 scalar test field. These are numerical-error measurements, not subjective image quality scores. All candidate software and CPU render tests passed; combined-look regressions remain required.
