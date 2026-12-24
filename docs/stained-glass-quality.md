# Stained-glass look: reference and CPU gate

## Actual reference observations

The Metropolitan Museum of Art's illustrated [Let's Look at Stained Glass](https://www.metmuseum.org/de/-/media/files/learn/family%20map%20and%20guides/lets%20look%20at%20stained%20glass.pdf) spread (PDF page 2) was visually inspected on 2026-12-24. On the medieval Saint Vincent window (1244–47, 24.167a–k), dark came lines follow figure silhouettes and curved narrative medallions. The blue fields and red bands have a clear visual hierarchy; faces, garments and horses retain painted interior accents rather than being only grids of flat-colored tiles. On Tiffany Studios' Autumn Landscape (1923–24, 25.173), the irregular shapes track natural forms such as foliage, rocks and the stream; bright sky, blue distant ridges and warm autumn foliage maintain layered depth. Transmitted light varies markedly within pieces. See also the Met's [technical essay](https://www.metmuseum.org/it/essays/stained-glass-in-medieval-europe) on colored glass, painted details and lead cames.

The current procedural look forms a warped regular grid and snaps each cell's mean RGB to the fixed palette before adding dark cell borders. It is a stylized mosaic, not a reconstruction of stained-glass craft or historically accurate optics. No museum image is bundled or copied. A future visual improvement should separate silhouette-driven pane geometry, painted interior detail and transmitted-light variation; inspect real artifact references at full-frame and detail scales rather than adding arbitrary grain.

## CPU correction

The original implementation scanned a whole frame for each unique pane to compute a mean and assign a palette entry. The grouped implementation obtains inverse cell IDs once, reduces RGB by cell and gathers the chosen palette entries. It preserves the same geometry, seed, palette, tie order and border treatment. The exact comparison tests use uint8 fixtures and a retained previous-algorithm oracle. Non-uint8 direct callers retain the previous reduction path. No change of visual style is claimed.

A small CI diagnostic uses the existing synthetic fixture and reports previous/grouped cell-mapping wall time plus a bounded side-by-side source/output image. The image is not a real reference photograph and cannot establish aesthetic superiority. Timing on a shared runner is indicative only; no fixed speedup is guaranteed. Measure repeat runs at production resolution and compare decoded output on an authorized CPU environment before claiming production-scale performance.

## Observed diagnostic (2026-12-24)

The 3.11/3.12 CI candidate's initial [run 51581568300](https://github.com/proofgauge/framekit/actions/runs/51581568300) produced a public test-plate contact image. The source was a smooth colored gradient and the rendered half was a regular dark warped grid with abrupt green/purple/orange/yellow palette regions. In contrast to the museum windows above, it has no silhouette-driven panes or painted interior details; this diagnostic confirms the style limit rather than an artistic reconstruction. The measured cell-mapping sample from job 159424627597 was about 30.7 ms for the old mask loop and 1.36 ms for grouping, on a 256×144 input. This is one shared-runner sample, not an end-to-end or production-resolution speed guarantee. The subsequent tie-test revision does not alter the renderer; verify its exact CI independently.

## Articulated look experiment

`church-stained-glass-articulated` is a separate opt-in experiment; the existing
`church-stained-glass` preset retains its seed, geometry, palette, borders and
color treatment. The experiment operates on uint8 RGB (other direct input types
use the legacy path), uses the same warped-grid centers and palette, and makes
one local assignment among each pixel's current and eight neighboring seeds.
The cost is squared distance in cell units plus 3 times squared RGB distance
in normalized units, using a radius-two source blur. Current seed wins exact
ties. Only one row block of candidate costs is resident at a time. This is not
a connected-component or optical model: selected regions can be irregular or
disconnected; small or complex subjects can still lose detail.

The exact assignment pre-samples seed colors and shares three squared distances
per axis; it skips a neighboring seed when spatial cost alone cannot win,
because the RGB cost is non-negative. A retained direct-assignment oracle checks
identical pane IDs on synthetic and noisy inputs. The quality, timing and memory
acceptance gates are unchanged by this efficiency optimization.

The grouped mean is reused to select the palette and set local luminance gain
from low-frequency source variation, limited to 0.85–1.15. A separate
fine-detail darkening term (maximum 30%) preserves interior marks without
adding a second lead outline; the lead mask attenuates it at pane borders.
These are source-derived stylistic approximations, not a measurable glass
transmission model. No new stochastic field or frame history is used.

### Acceptance gates fixed before the experiment runs

Compare exactly the same original synthetic tilted blue silhouette, warm
field, curved dark interior mark and smooth source illumination, with fixed
seed and dimensions. Use the pre-blur pane border mask for structural metrics:

- Silhouette boundary pixels within a two-pixel Chebyshev radius of a pane
  border: at least 20 percentage points more coverage than the legacy look.
- Weighted pane foreground/background impurity must decrease; total lead
  pixel density must not exceed 115% of legacy density.
- At least eight common samples of the painted line, with neighboring
  pixels inside the same pane in both versions; interior contrast must
  increase by at least 0.05 normalized luminance. Raw lead coverage along
  the mark may grow by no more than 15 percentage points.
- On clean silhouette interiors, within-pane source/output luminance
  regression slope must increase by at least 0.04 and remain below 0.50.
  Output channel clipping must not increase by more than three points.
- Legacy formula and flat-color control remain identical, same source/seed
  across frame indices is deterministic, a uniform one-code-value source
  brightness shift keeps pane geometry, and a one-pixel silhouette
  translation changes lead occupancy in at most 8% of pixels outside a
  three-pixel band around the moving silhouette/mark.

The CI diagnostic reports every measured value and bounded source/legacy/
experimental PNG strips (whole view and detail crop), using only this original
synthetic plate. It also measures three-look median wall time and peak
process RSS in separate Linux processes at 1920×1080. The predeclared
production-screening limits are a 3× legacy median wall-time ratio and
1.5× legacy peak RSS ratio; shared-runner time is indicative and must be
repeated on the target CPU, not used as a flaky assertion. Failure of any
structural/temporal gate, excessive cost, or unconvincing side-by-side
appearance means this experimental configuration is not adopted.

No reference image, museum photograph, painted design or sampled pigment
is copied. Inspect the actual diagnostic image and full-resolution authorized
source footage, including movement and edge/fine-detail behavior, before
considering promotion. The experiment is not a stained-glass reconstruction,
licensed artwork reproduction or claim of commercial production quality.

### Experimental visual and cost readback (2026-12-24)

The original [run 51583269580](https://github.com/proofgauge/framekit/actions/runs/51583269580) passed the fixed image/structure gates but exceeded the predeclared 3× CPU screen (3.53× and 4.57×). It was not accepted. The final optimized [run 51584073860](https://github.com/proofgauge/framekit/actions/runs/51584073860) preserved the same contact image byte-for-byte and the same structure measurements while measuring 1.31× and 1.39× median 1080p time, with RSS ratios approximately 1.00. Synthetic ellipse boundary coverage rose 64.64%→100%, pane impurity 2.298%→0.465%, lead density ratio 1.0075. In the directly inspected full/crop output the rounded contour and faint interior mark became much more legible; regular grid divisions remain. This is an opt-in technological experiment and not a reproduction of stained glass, Tiffany's optical technique or an endorsed visual-production speed. The combined branch must remeasure the effect after the shared stable tone filter.
