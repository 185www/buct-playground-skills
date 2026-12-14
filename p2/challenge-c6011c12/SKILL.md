---
name: series-figure-asset-style
description: Use when /input/case.json and task.md ask to unify, replace, or extend a series of scientific figures while reusing specified assets, preserving scientific content and layout, calling real image generation/editing, and delivering editable SVG/PNG, reusable asset/style configurations, and result.json. Do not use for caption writing, data analysis without figure editing, or an unconstrained one-off illustration with no series or asset contract.
---

# Series scientific figures: conserve content, reuse assets and style

Produce the actual files, not drawing advice. The current case and its `output_contract` override every example here. Read [references/schemas.md](references/schemas.md) and [references/review.md](references/review.md) before editing. Set `S=/skills/weekly-skill`, `W=/app/work`, and `O=/app/output`; create those work/output directories.

## 1. Lock the scientific denominator before generation

1. Read `/input/case.json`, `/input/task.md`, every figure, object description, asset, and reference. Inspect `environment/resources.yaml` and the actual image-tool and renderer schemas when present. Do not assume a tool or input limit from another runtime.
2. Run:

   ```bash
   python3 "$S/scripts/serieskit.py" scan --input-dir /input --work "$W"
   ```

3. View the originals. Transcribe `$W/science-inventory.json` using the process schema. For every figure/panel/stage, lock node IDs, object identities and counts, specified `asset_id` and use counts, edge endpoints/directions, layout axis/orientation, every original label/number/unit, condition/annotation-to-node associations, and immutable panels, legends, scale bars, or annotations. Include existing, replaced, and added figures in one denominator. Do not treat a condition as correctly preserved merely because its text appears somewhere else in the figure.
4. Resolve explicit conflicts between case text and source pixels; do not silently choose a convenient interpretation or infer missing science. Do not add mechanisms, swap specimens/samples, merge look-alike nodes, reverse a flow for aesthetics, or normalize different layouts into one.

## 2. Confirm asset-to-stage mapping and series style

- Build `$W/asset-map.json` with stable asset IDs, original path and SHA-256, source, applicable semantic object and stage, variant, usage requirements, derivation, generation record IDs, and evidence-based license/notes. Hash the file before and after editing. Appearance alone never authorizes substitution.
- Build `$W/style.json` from explicit case/reference rules. Map semantic objects to rendering/icon and confirmed asset, and define semantic colors, line/dash/width, arrowhead, font family/size/weight, background, panel, and legend rules. Reference style wins over personal taste; “top-journal style” is not a requirement unless the case states it.
- New/replacement figures use the confirmed mapping and the same `style_id`; they do not revive a source figure's obsolete style. Semantic consistency does not require identical layout.
- Copy final assets to `$O/assets/`, record their relative `delivered_path`, and copy the two configurations to `$O/asset-map.json` and `$O/style.json`. Use case-specified paths instead if it states different ones.

## 3. Really generate/edit every figure

Inspect the exposed tool first. When `generate_image` is available, call that agent tool with a complete prompt, output `file_path`, necessary `reference_images` within its actual limit, and supported detail setting; it is not a shell CLI. Save each exact prompt under `$W/prompts/` before calling.

1. Identify each reference by role. Constrain exact object count, identities, positions/orientation, confirmed asset use, and prohibited additions. Prefer local edits or a node-only figure base followed by reviewable vector labels/connectors. Never generate the whole series once and assume scientific content survived.
2. Save each raw output under `$W/generated/`. Immediately append the observed call with real references, parameters, tool/version disclosure, and output/hash:

   ```bash
   python3 "$S/scripts/serieskit.py" record --record "$W/generation-records/gen-f01-r1.json" --log "$W/generation-log.jsonl"
   ```

   Do not write a success record before a real output exists. Keep failed calls and real errors; retry transient concurrency failures sequentially.
3. Produce one usable version of every figure before refinement. Then revise only reproducible content, asset, text, clipping, or series-style defects, normally one bounded revision. Recheck all invariants after every edit. Conserve the 64-request, 900-second, and 16,384-token budgets for figures and final verification.
4. A model candidate is not accepted merely because it looks polished. If it changes objects, adds instruments, mirrors layout, or corrupts labels, reject or locally repair it. A final may combine reviewed generated assets with confirmed editable vectors and deterministic layout; record rejected candidates and reasons. Never copy an original and call it generated.

If no real generate/edit capability exists, stop dependent completion claims. Continue only independently possible mapping/configuration/SVG work, mark generation `blocked/untested` in `$W/status.json` and handoff records, and omit `--require-generation` only for that explicitly partial check. Do not disguise this limitation in or outside a closed result contract.

## 4. Compose editable SVG and render PNG

Create one `$W/figure-specs/FIGURE_ID.json` per inventory figure, with the locked nodes, bounds, edges, exact labels, style ID, and real generation record IDs. Use a generated/original base only when its non-target content is acceptable. Use masks and vector overlays for localized repair, not to conceal unreviewed drift.

```bash
python3 "$S/scripts/serieskit.py" render \
  --spec "$W/figure-specs/F01.json" --assets "$W/asset-map.json" --style "$W/style.json" \
  --output-svg "$O/figures/F01.svg" --output-png "$O/figures/F01.png" \
  --render-record "$W/render-records/F01.json"
```

`render` is deterministic composition, **not image generation**. When editable SVG is required, labels must be actual `<text>`, connectors actual vector elements, and nodes identifiable groups. Original/generated raster assets can remain clearly disclosed embedded images; separate SVG assets should remain editable where supplied. Never call a bitmap-only SVG wrapper fully editable. Render and open the PNG to catch missing glyphs, arrowheads, clipping, masks, and overlaps. CairoSVG is the preferred backend; fallback renderers require a Unicode/arrow smoke test.

## 5. Verify science, series reuse, and the exact result

Run the full checker for a completed tool-enabled run:

```bash
python3 "$S/scripts/serieskit.py" check \
  --inventory "$W/science-inventory.json" --assets "$W/asset-map.json" --style "$W/style.json" \
  --spec-dir "$W/figure-specs" --output-dir "$O" \
  --generation-log "$W/generation-log.jsonl" --require-generation \
  --report "$W/validation-report.json"
python3 "$S/scripts/serieskit.py" contact-sheet \
  --inventory "$W/science-inventory.json" --output-dir "$O" --output "$W/series-contact-sheet.png"
```

The checker compares the independent inventory with every spec and actual SVG/PNG: node sets/counts, semantic/stage/asset bindings and usage, edge directions and geometry, exact text, style attributes, embedded asset hashes, delivered files, and real generation records, including dangling asset/shared-asset record IDs. It cannot establish that generated pixels contain no extra equipment.

**Actually view each original beside its final PNG and then the full contact sheet.** Record per-figure objects/assets/topology/orientation/text and per-series drawing/icon/palette/line/font checks in `$W/visual-review.md`. Check added/replaced figures specifically for confirmed asset/style reuse. If image viewing is unavailable, mark visual review untested rather than claiming it. Minimal-fix any concrete defect and rerun affected checks plus the series review.

Write `$O/result.json` with the exact case `case_id`, every current `output_contract` field, and real paths. If the contract is closed, add no `status`, `sources`, `uncertainty`, `change_records`, or other fields. Put process status/source/change records in `$W` or in contract-permitted fields only. Validate directly, or with an exact process transcription for a non-JSON-Schema contract:

```bash
python3 "$S/scripts/serieskit.py" validate-result \
  --case /input/case.json --result "$O/result.json" \
  --schema "$W/result-contract.json" --report "$W/result-validation.json"
```

Omit `--schema` when the case contract is directly supported JSON Schema. Do not finish with suggestions, placeholders, copied originals, missing required figures/configurations, or a result that asserts unperformed generation or review.
