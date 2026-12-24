# Art-history post looks: reference observations and validation

## Public reference works

The following collection records and their primary display images were
visually examined on 2026-12-24. The observations below are descriptive, not a
claim of pixel measurements, calibrated color, or successful output matching.

- The Metropolitan Museum of Art, Caravaggio, [The Denial of Saint Peter](https://www.metmuseum.org/art/collection/search/437986),
  1610, oil on canvas, object 1997.167. A broadly dark setting isolates the
  illuminated faces and hands; the warm skin and clothing contrast with the
  subdued armor and surrounding shadows. Gesture and the selective placement
  of light carry the composition. The baroque look approximates some of the
  warm color relationships, contrast, and apparent texture through local
  smoothing, palette mapping, and a generated texture. It cannot place a
  coherent new light source, change pose or composition, or reproduce actual
  oil-paint layers and brush technique.

- The Metropolitan Museum of Art, Katsushika Hokusai, [Under the Wave off
  Kanagawa](https://www.metmuseum.org/art/collection/search/56353), ca. 1830–32,
  woodblock print, object JP2972. The distinct deep and light blue areas,
  reserved pale foam, delicate contours, broad sky, and the scale contrast of
  the foreground wave against distant Fuji organize the image. The ukiyo-e
  look simplifies color regions, emphasizes contours, and adds generated
  paper-grain texture. It cannot design the wave's outline, artist-selected
  line weight, registration of printing blocks, or the composition and scale
  relationships. Those must already be designed into the source image.

Both object pages identify their images as Public Domain. The Museum's
[Open Access image resources](https://www.metmuseum.org/policies/image-resources)
describe permitted use of Open Access images. These particular artworks are
reference links only here; no scan, extracted colors, partial tracing, or
derived image has been added to this repository.

## Candidate scope

The candidate fixes the mathematical nearest-palette selection to avoid
overflow when squaring large RGB component differences. It retains the
existing palette values, tie order, chunk size, and input/output shape and
dtype behavior. Squared RGB distance is not equivalent to perceptual color
distance under controlled viewing conditions. This mathematical correction
does not establish historical accuracy, artistic quality, or photorealism.

## Verification before acceptance

Run the new exact-distance regression tests and the complete software tests
in an authorized writable environment. Then compare before/after outputs on
the same authorized source stills, at matched output resolution and with the
same look settings, inspecting shadow detail, highlight retention, edge
shape, focal contrast, and temporal consistency in a short moving sequence.
Use the official source images only as references unless the specific image
rights and attribution requirements are established for the intended use.

The exact palette candidate passed the existing Linux CI on Python 3.11 and
3.12 (run [51578361109](https://github.com/proofgauge/framekit/actions/runs/51578361109)).
This does not verify the combined branch, full-resolution comparison, visual
superiority, historical fidelity, or commercial readiness.


## Small synthetic output check (usability candidate)

The Met's display images for [The Denial of Saint Peter](https://www.metmuseum.org/art/collection/search/437986)
and [Under the Wave off Kanagawa](https://www.metmuseum.org/art/collection/search/56353)
were revisited on 2026-12-24. Caravaggio's concentrated warm highlights on faces
and hands sit within subdued shadows; the armor and red sleeve remain distinct
instead of collapsing into the same dark mass. Hokusai's dark blue and paler
blue zones remain distinct alongside pale negative spaces and delicate contours.
These are qualitative visual observations, not calibrated measurements from the
web images, and neither artwork's pixels have been copied into this repository.

The small existing synthetic plate in `tests/test_looks.py` has a cool,
darker gradient and a warmer rectangle. A new regression exercises the real
still-image CLI and decodes its PNG outputs, checking whether the ukiyo-e
output retains broad blue/warm separation and the baroque output keeps the
focal region brighter than the ground. Its RGB luma proxy is not a calibrated
light measurement. Each CI job can print a bounded PNG diagnostic with
the source and two actual look outputs (a maximum of 32,768 PNG bytes, marked
`FRAMEKIT_USABILITY_LOOK_PNG_BASE64=`), using only the synthetic fixture.
This is source-versus-look inspection, not a baseline-versus-candidate
artistic reproduction test. Do not infer contour fidelity, painterly lighting,
real materials, historical accuracy or artistic acceptance from the fixture.
The usability candidate passed its own CI run [51581811001](https://github.com/proofgauge/framekit/actions/runs/51581811001) and integration run [51582275473](https://github.com/proofgauge/framekit/actions/runs/51582275473). Real-image before/after and perceptual checks remain pending.


## Experimental source-guided ukiyo-e ink

Baseline: `b76bf4d3aa72ceca23f35bdf2c2c741e920c9e49`. The prior synthetic CLI
diagnostic showed broad blue/pale palette separation, but some artificial
palette-step boundaries became dark lines while the warm rectangle's edge
merged into its background. Compare the actual Met display image of
[Hokusai's Great Wave](https://www.metmuseum.org/art/collection/search/56353):
fine and variably strong lines follow the wave and foam rather than each
nearby flat color region. The source is a reference link, not a bundled input
or a pixel-accuracy target.

This branch changes only the ukiyo-e ink mask. The prior code used Sobel on
the already-quantized palette luminance. The experimental mask instead takes
the maximum absolute source 8-bit RGB difference across directly adjacent
horizontal or vertical pixels, assigns each boundary's strength to both
adjacent pixels, and maps strength to `clip((difference - 12) / 80, 0, 1)`.
The signed arithmetic is safe for either contrast direction. Non-8-bit inputs
use a normalized 8-bit proxy for this mask. The palette mapping, wash, paper
texture, ink color/strength, and all other looks remain unchanged. This is a
screen-space contour rule, not hand-carved printmaking, calibrated color,
or a reconstruction of real outlines; it may still accentuate source noise
or exhibit pixel stair-steps.

The predeclared experiment checks:

- On the existing 96×64 synthetic gradient-and-rectangle fixture, count
  mask values above 0.2 on background pixels at least four pixels from the
  rectangle; the candidate rate must be at most 25% of the baseline's.
  The baseline must have some false background ink for this comparison to
  be meaningful.
- At the rectangle's two-sided boundary support, the candidate coverage above
  that same threshold must be at least 80%, and at least the baseline coverage.
- On separate synthetic nearly equal-luma hues and a thin diagonal color
  boundary, coverage must be at least 95% on the known boundary and zero
  off it. A quiet flat-color field with bounded ±5 byte noise must produce no
  ink. A greater source contrast must produce greater ink strength before
  saturation. These fixtures are controlled geometry, not artistic examples.
- Render the identical existing plate at seed 17 using the unchanged pre-change
  operations for the baseline and the actual candidate still CLI; decode the
  source and both PNGs at the same 96×64 resolution. Keep the established
  broad color-region gate; require exact output equality where both ink masks
  are zero, and deterministic shape, dtype and unchanged uninked regions for
  full and preview processing. Keep every existing look/CLI test.
  The comparison uses the prior ink formula from b76bf4d with the same
  shared helpers as the candidate in each run. The historical b76bf4d
  diagnostic was recorded in the independent candidate CI; the combined
  branch's stable box filter can change both sides, so it is not a frozen
  reproduction of the historical image. CI can emit a source/old/new synthetic PNG below 32,768 bytes
  with marker `FRAMEKIT_UKIYOE_CONTOUR_PNG_BASE64=` and the quantitative mask
  rates with `FRAMEKIT_UKIYOE_CONTOUR_METRICS`.
- Log the median of three same-run 1920×1080 synthetic ink-mask timings and
  separately tracked allocation peaks for the old and new mask stages.
  `tracemalloc` measures tracked allocations, not whole-process peak RSS;
  the tiled synthetic benchmark is not a full render or a Windows benchmark.
  Do not assert a wall-clock ratio on a shared runner; compare the actual
  reported results before acceptance.

The thresholds above were fixed before running this experiment. The source
and diagnostic images are synthetic and contain no real artwork or personal
content. The candidate's combined CI, visual comparison, arbitrary real-photo
noise behavior, full-resolution temporal quality, real-machine CPU/RAM, and
aesthetic suitability still require verification. Passing the masks and PNG
checks does not establish a museum-quality or commercially ready look.


## Experimental baroque shadow toe

On 2026-12-24 the Met's primary [display image](https://collectionapi.metmuseum.org/api/collection/v1/iiif/437986/1641164/main-image)
of Caravaggio's *The Denial of Saint Peter* (1997.167) was inspected again. The
nearly dark armor still has thin rim highlights; the red sleeve has subdued
folds, and the illuminated cheek and hands roll into shadow rather than
ending in a uniformly black region. These are visual observations, not
sampled color or calibrated measurements. The Met marks the image Public
Domain; this experiment copies no part of it into the repository.

The previous oil-baroque S-curve (contrast 1.22) clipped low channel values
to zero. The experimental change replaces only its lowest input interval
with a smooth monotone quadratic toe: for normalized input x below 0.20,
use 0.12x + 2.75x²; above that interval use the previous curve. Both meet
at 0.134 with slope 1.22. The 256-byte lookup retains the prior mid/high
byte mapping and avoids the prior full-frame floating-point curve pass.
Within the tone experiment, palette, Kuwahara settings, texture, seed, and geometry remain unchanged. The combined branch's stable box filter affects both comparison sides.
This can retain certain dark color distinctions; it does not remove all
palette boundaries, restore detail absent in the source, or reproduce
Caravaggio's paint or spatial lighting.

The test uses a generated low-key abstract plate with controlled dark
steps, a subdued reddish folded region, and a warm focal oval, not an
artwork reconstruction. It saves and decodes the same source, the prior tone formula from b76bf4d using the same shared helpers as the candidate,
and the candidate CLI output as PNG. Gates
require more distinct near-black steps, a restrained black point and
shadow lift, retained focal contrast and warm identity, and identical
mid/high lookup entries. Each CI job may print one bounded PNG diagnostic
(full-resolution small source/old/new panels, plus explicitly marked ×6
shadow-crop inspection panels). The old/new image comparison and a separate
visual review are required before accepting the experiment. These tests
are not full-resolution real-world color, motion, material, or speed
benchmarks.

### Candidate ukiyo-e diagnostic readback (2026-12-24)

On [CI 51583396182](https://github.com/proofgauge/framekit/actions/runs/51583396182), the old/candidate contact sheet was byte-identical across both Linux jobs. The old result lost the right/lower edge of the source rectangle and drew dark lines along artificial palette boundaries. The candidate preserved the rectangular perimeter while suppressing those background marks. Color steps and limited material detail remain visible. On this synthetic source the background ink rate went from 0.079291 to 0 and true-boundary coverage from 0.291096 to 1.0. The 1080p mask-only diagnostic measured 36.377 to 11.484 ms (one job), 31.119 to 14.026 ms (the other), and approximately 49.8 MB to 16.6 MB traced allocations; these are not end-to-end production speed or process RSS claims. The combined filter changes require new regression and visual readback.

### Candidate baroque diagnostic readback (2026-12-24)

[CI 51583795447](https://github.com/proofgauge/framekit/actions/runs/51583795447) printed a synthetic low-key source/old/new plate and enlarged shadow wedges. The new toe preserves modest differences between near-black steps and softens their clipping without changing the focal oval in the test. For the 3.11 full-look sample, distinct rounded values among the first five dark steps increased 1→4; focal-ground luma remained 150.31→149.09, with focal change 0.00. Red folds remain understated; hard palette divisions and simplified lighting in the oval still do not resemble painted spatial shading. This is a localized technical improvement, not Caravaggio fidelity. The shared stable filter in the integrated branch requires separate combined-image readback.
