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
The new usability candidate still needs its own CI run and real-image
before/after and perceptual checks.
