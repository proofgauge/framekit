# Offline previewer: recipe timing, not rendered playback

Open [previewer.html](../src/framekit/web/previewer.html) locally in a browser. Choose a project JSON file or paste its contents into the text area and leave the field to refresh. The page does not upload files. A still image is optional. While a project file is being read or JSON is being edited, the previous timing chart and still sketch are cleared. If parsing or the basic object/track/clip shape check fails, the status shows the error and preview controls are disabled until a valid recipe is entered; the text editor and selected still remain available.

## Reading the timeline

- All tracks share one nominal program time scale in seconds, with zero at the program start. Bars show the visible interval with no artificial minimum width.
- Without a project-level `duration`, the axis uses the greatest resolved effective clip end. If every end is at or before zero, there is no positive automatic time scale. With a positive project duration, the axis uses that value. Intervals outside the program are clipped or omitted from the chart, not from the textual timing list.
- Explicit starts, including zero, retain their nominal placement. Gaps remain empty. Simultaneous requested intervals appear in separate display lanes within the same track; these are not additional compositing tracks or proof that a visual overlap is allowed.
- Implicit placement follows the previous clip's nominal end minus its outgoing `xfade`. A cut contributes no overlap. The default xfade duration is 0.5 seconds, capped at the preceding clip duration minus 0.04 seconds (at least zero). Between adjacent picture clips on a video track, the incoming clip length imposes the same limit.
- For audio clips on audio tracks, a signed `offset` shifts the displayed effective interval (positive = later, negative = earlier); it does not shift later nominal implicit starts. Automatic duration includes shifted audio ends. The bar is clipped at time zero or the hard project end, while the list retains the effective interval and, for nonzero shifts, its nominal start and offset.
- Images, colors and title/lower-third clips with omitted duration default to three seconds. Audio or video without an explicit duration needs an asset probe. This page leaves unknown intervals unresolved rather than inventing durations; a positive outgoing picture xfade into an unprobed picture may also leave its implicit start unknown. An explicit start can reestablish placement. Without a hard project duration, no proportionate chart is shown if any interval remains unresolved.
- Expand **Clip timings** for labels and timing in seconds, including tiny, overlapping and out-of-range clips. Labels are rounded for readability; widths use the unrounded numeric recipe intervals. The list is separate from the bars, so a larger touch target cannot imply a longer clip.

This is a local JSON timing sketch, not schema validation or a final FFmpeg timeline. Python's `timeline.py` and the compiler remain authoritative; the browser derives its axis, bars and labels once from JSON-visible nominal timing. The renderer validates picture overlap/order and uses output frame-grid boundaries and audio delay/crop timing resolutions. A nominal subframe bar need not occupy a rendered frame; an incompatible overlap or interval can be rejected. This page does not model frame/sample quantization, transition pictures, source-media availability or subtitle cues. See [project parameters](parameters.md), run `framekit validate project.json`, and inspect an actual `framekit preview project.json -o preview.mp4` and final render before delivery.

## Still sketch and grade editing

The canvas stays at 960 × 540 (16:9). It sketches the optional selected still with the first camera's from/to poses in a fixed three-second loop and five basic project grade sliders, not the rendered timeline. A failed still decode clears the previous still and shows a status message. The picker and JSON editor use native labeled controls; pending old image reads cannot replace a newer selection.

The grade controls use the corresponding project recipe ranges and display their actual step-aligned values. Sliders change the sketch only. Click **Use shown grade values in JSON** to update those five values in the editor while preserving preset, LUT, other grade fields, clip grades, and the remaining recipe. Copy or save the edited JSON yourself. The editor action writes no project file. Invalid supported grade values or unknown grade presets show an error rather than leaving a misleading old sketch.

This local 8-bit RGB formula is not FFmpeg's grade filter chain. The canvas does not follow project aspect, full camera/keyframe paths, per-clip grading, LUT, art-history look, audio or weather. The optimized channel-tone lookup preserves the previous scalar math while evaluating 256 powers per grade pass rather than three per pixel; actual browser speed must be measured separately. Final output is produced by `framekit render`.

## Regression and verification

The dependency-free JavaScript harness can be run directly with Node.js 18+ (the existing pytest suite also runs it if Node is on PATH, otherwise skips that wrapper with a reason):

```sh
node --test tests/preview_timeline.test.cjs
```

It runs the embedded page script with a DOM stub to check numeric positions, lane separation, transition defaults and incoming fade limits, unresolved media, signed audio placement, hard duration, small positive durations, safe text insertion, invalid-JSON and shape recovery, failed/pending file loads and camera control state. It is not a real-browser layout or render test.

For a browser check, paste this JSON into the previewer and leave the field:

```json
{
  "name": "timing-check",
  "duration": 10,
  "tracks": [
    {"id": "picture", "type": "video", "clips": [
      {"type": "color", "start": 0, "duration": 2},
      {"type": "color", "start": 4, "duration": 3, "transition_out": {"type": "xfade", "duration": 0.4}},
      {"type": "color", "start": 6.75, "duration": 0.5},
      {"type": "color", "start": 9, "duration": 3},
      {"type": "color", "start": 12, "duration": 1}
    ]},
    {"id": "titles", "type": "text", "clips": [
      {"type": "title", "text": "Short title", "start": 5, "duration": 0.1}
    ]}
  ]
}
```

Check the 0, 5, 10-second axis; picture bars at 0–20%, 40–70%, 67.5–72.5% (second lane), and 90–100%; the final picture clip should be listed but have no bar. The title bar should be at 50–51%. The empty gap and relative positions must persist on a narrow screen as well as at desktop width. Expand the clip list and confirm full timings, including the clipped and off-axis intervals. Then load an optional still and verify that all five grade sliders and camera play/pause still work. With a new video/audio clip lacking duration, the page must not invent a three-second bar. Then edit the JSON to an incomplete opening brace or null tracks and leave the field: no previous timeline or camera sketch may remain active. Repair the JSON and leave the field: the correct timeline, still and preview controls must return.

Validation history: the standalone preview candidate at `3d87597faf1b3a124308c952e6cc5243b423ed15` completed [CI run 51578870750](https://github.com/proofgauge/framekit/actions/runs/51578870750), verifying all eight JavaScript DOM-stub tests in each Python 3.11/3.12 job, with zero failures or skips, plus lint, Python tests and CLI smoke checks. The subsequent integration changes for incoming picture fades and audio offsets add two regression cases and were evaluated by the subsequent integrated CI listed below; those changes were not part of the first run. Actual browser interaction, CSS layout, full-resolution before/after comparisons and aesthetic acceptance are still separate, unverified checks.

The subsequent integrated preview candidate at `7f8dd7044daaa4fb738a7ba7b3914b18c665a61b` passed [CI run 51580110544](https://github.com/proofgauge/framekit/actions/runs/51580110544): ten JavaScript cases passed in each Python 3.11/3.12 job (zero failures or skips). This usability candidate adds native-control, grade-value transfer, image-load recovery and scalar-vs-lookup regression cases; verify the new candidate's own CI separately. Real keyboard navigation, screen reader behavior, 320px layout, canvas color differences and browser performance remain acceptance checks on the actual browser.
