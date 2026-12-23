# Image-tool protocol and empirical review

## Before generation

Inspect the actual runtime tool schema and `/input` materials. If `environment/resources.yaml` exists, read it. The current `generate_image` interface accepts a complete `prompt`, a `file_path`, optional `reference_images`, and `detail`; its reference limit is five. Other runtimes can differ: their exposed schema wins. An image tool is an agent tool, not a shell command assumed by `serieskit.py`.

Check the renderer before the production run. CairoSVG is preferred because it supports SVG markers and Unicode reliably. If it is absent, install it with `python3 -m pip install 'cairosvg>=2.7,<3'` when package installation is available, or use `rsvg-convert`/Inkscape. ImageMagick is a fallback only after a glyph-and-arrow smoke test. A missing renderer is a real partial/blocked condition, not a reason to skip PNG inspection.

## Generate or edit each figure

Save the prompt before the call. Identify each reference by role in the prompt, give the exact node count, identities, positions/orientation, and confirmed assets, and forbid unspecified objects, mechanisms, labels, and connections. Prefer local edits or a node-only figure base with later vector labels/connectors. Do not send the whole series in one call and assume invariants survived. Limit references to the necessary original/layout, style, and confirmed object assets.

Generate every required figure once and save the raw output before aesthetic refinement. Record each real call immediately with `serieskit.py record`. Only revise a reproducible scientific, asset, text, clipping, or series-style defect. Recheck **all** invariants after each revision. For transient concurrency errors, use a sequential retry and retain the failed record; do not repeatedly redraw for taste. Stay within 64 model requests, 900 seconds, and 16,384 tokens per response.

A generated candidate is not automatically the final figure. If it adds a gauge, changes a sample, mirrors a layout, or corrupts text, reject or locally repair it. A valid final can combine a reviewed generated asset with confirmed editable vector assets and deterministic layout. Record rejected candidates and the reason. Never copy an original and call it generated, and never describe deterministic SVG rendering as a model call.

If no real generate/edit tool exists, stop dependent generation claims. Continue only independently possible inventory/mapping/SVG work, mark the generation test `blocked/untested` in process records and handoff, and do not use `--require-generation` to certify a partial run. The closed result contract still controls what may be stated in `result.json`.

## Mandatory visual review

Open every original beside every final PNG, then open the series contact sheet. Automated checks and pixel similarity are auxiliary. Record one row per figure and one series row in `/app/work/visual-review.md`:

| Scope | Required observations |
|---|---|
| Objects | exact instance count and identities; no added, omitted, swapped, duplicated, or residual equipment |
| Assets | specified `asset_id`, variant and use count; same confirmed object/stage binding; no look-alike substitution |
| Topology | every edge source/target and arrowhead direction; no new mechanism or conclusion |
| Layout | horizontal/vertical axis and flow direction; panels, legends, scale bars and required alignment |
| Text | every original label, number, unit, subscript/superscript; condition/annotation bound to the correct node rather than merely present elsewhere; no generated typo or glyph box |
| Rendering | readable PNG, no clipping, overlap, unintended masks, stale pixels, or watermark band in the delivered scientific content; editable shape fills/strokes, background, and arrow marker follow `style.json` |
| Editability | SVG text is `<text>`, connectors are vector elements, node groups exist; embedded rasters and other limits are stated |
| Render provenance | the per-figure render record binds the current spec and the delivered SVG/PNG hashes; rerender after any spec or output edit |
| Series | semantic drawing, icon language, palette, line/dash/arrow, font, background and new-figure style reuse |

Specific defects require a minimal fix and regression. Do not compensate for a failed visual review by adding more JSON fields or by claiming that automatic checks prove zero non-target change.

## Negative tests and comparison

Before freezing a reusable implementation, inject at least: cross-figure asset substitution, missing node, reversed layout, changed arrow, ignored reference color, old style on an added figure, generated/SVG typo, bitmap-only fake editable SVG, nonexistent asset path, stale PNG/spec after render, changed editable-shape/background/arrow-marker style, and a forbidden field in a closed result. Require both a nonzero exit and the intended diagnostic. Preserve the positive control.

For a with-Skill/without-Skill comparison, use the same synthetic input, requirements, available tools, and independent output directories. Compare objective mismatches, scientific changes, style inconsistency, and missing deliverables. Report model/tool differences and single-run limits; do not convert the exercise into a platform score.

Finally rerun from a clean directory, preserve commands, exit codes, elapsed time and outputs, and ask an independent read-only reviewer to inspect originals, final figures, the contact sheet, and mapping/style files. No concrete new defect means no additional rule proliferation.
