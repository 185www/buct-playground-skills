# Runtime data contracts

These are **process schemas** for the toolkit, not a replacement for the case's `output_contract`. Use runtime paths. Do not copy development-machine paths into a result.

## Independent science inventory

Write `/app/work/science-inventory.json` before editing images. Its denominator comes from `/input/case.json`, `/input/task.md`, and direct inspection of every supplied figure, not from the generated candidates.

```json
{
  "case_id": "exact-case-id",
  "style_requirements": {
    "style_id": "confirmed-series-style",
    "palette": {"primary": "#123B5D"},
    "font": {"family": "DejaVu Sans", "size": 26, "weight": "400", "color": "#102A43"},
    "line": {"color": "#123B5D", "width": 3},
    "background": "#FFFFFF"
  },
  "series_asset_usage": [{"asset_id": "reactor-r1-v1", "exact": 3}],
  "figures": [{
    "figure_id": "F01",
    "operation": "existing",
    "source_path": "/input/figures/F01.png",
    "source_sha256": "optional-but-recommended-real-sha256",
    "orientation": {"axis": "horizontal", "direction": "left-to-right"},
    "objects": [{"node_id": "F01_R1", "semantic_id": "reactor_r1", "stage_id": "activation", "asset_id": "reactor-r1-v1"}],
    "edges": [{"edge_id": "F01_E1", "source": "F01_FEED", "target": "F01_R1", "directed": true}],
    "texts": [{"text_id": "F01_TEMP", "text": "350 °C", "role": "condition", "associated_node_id": "F01_R1", "nearest_to_associated": true}],
    "asset_usage": [{"asset_id": "reactor-r1-v1", "exact": 1}],
    "outputs": {"svg": "figures/F01.svg", "png": "figures/F01.png"},
    "requires": {"editable_svg": true, "png": true},
    "immutable": ["node identities/counts", "edge endpoints/directions", "layout orientation", "labels/numbers/units"]
  }]
}
```

Use one entry per scientific node instance; do not merge specimens or samples because they look alike. For every condition or annotation whose meaning depends on its object, set `associated_node_id` in both inventory and figure label. When the case has no leader-line exception, `nearest_to_associated: true` also checks that its coordinates are not closer to another node; set it false only for a documented leader-line/offset layout and review the leader visually. Text-content equality alone does not establish correct scientific binding. `operation` is `existing`, `replace`, or `add`. Supported directions are `left-to-right`, `right-to-left`, `top-to-bottom`, and `bottom-to-top`; for a different explicit layout, preserve its coordinates in the spec and perform the geometric review manually rather than inventing a direction. Record panels, legends, scale bars, and other immutable items in the inventory even if the simple renderer does not draw them; retained-base figures still require visual verification.

## Reusable asset map

Write and deliver `/app/output/asset-map.json`; keep the validated source in work. Each final asset has a stable `asset_id`, real source and SHA-256, applicable object/stage, variant, and provenance. Never assign an asset merely because it looks similar.

```json
{
  "case_id": "exact-case-id",
  "schema_version": "1.0",
  "assets": [{
    "asset_id": "reactor-r1-v1",
    "path": "/app/work/assets/reactor-r1-v1.png",
    "delivered_path": "assets/reactor-r1-v1.png",
    "sha256": "real-sha256-of-both-files",
    "source": "provided or real-tool-generation-with-derivation",
    "variant": "canonical-v1",
    "applicable_semantic_id": "reactor_r1",
    "applicable_stage_ids": ["activation", "reaction"],
    "generation_record_ids": ["gen-asset-r1-r1"],
    "license": "provided evidence or not asserted",
    "notes": "identity, crop/edit derivation, uncertainty"
  }],
  "mapping_rule": "Bind by explicit object identity and stage; visual similarity never authorizes substitution."
}
```

`delivered_path` is relative to `/app/output`; when present, `check` requires that file and its hash. Keep rejected candidates out of final figures and mark `used_in_final: false` if they remain in the process map. Copy every final asset to its delivered path.

## Series style

Write and deliver `/app/output/style.json`. It must contain the same `case_id`, a unique `style_id`, the explicit reference requirements, and semantic bindings for object rendering, icons, line/arrow rules, font family/size/weight, background, panels, and legends. `text_roles` may define title/label/condition variants. Explicit case and reference rules take precedence over aesthetic preferences and over every example in this Skill.

The renderer reads `font`, `text_roles`, `line`, `arrow`, and `background`. The checker compares `style_requirements` as a deep subset and verifies actual SVG text, connector attributes, background fill, arrow-marker fill, and editable primitive shape fill/stroke/stroke-width (`shape` values or `line` defaults). Changing only the configuration while leaving stale pixels is not a pass.

## Figure specification

Store one `/app/work/figure-specs/FIGURE_ID.json` per inventory figure:

```json
{
  "case_id": "exact-case-id",
  "figure_id": "F01",
  "style_id": "confirmed-series-style",
  "canvas": {"width": 1200, "height": 675},
  "orientation": {"axis": "horizontal", "direction": "left-to-right"},
  "base_image": {"path": "/app/work/generated/F01-base.png", "bounds": {"x": 0, "y": 0, "width": 1200, "height": 675, "preserveAspectRatio": "none"}},
  "masks": [],
  "nodes": [{"node_id": "F01_R1", "semantic_id": "reactor_r1", "stage_id": "activation", "asset_id": "reactor-r1-v1", "path": "/app/work/assets/reactor-r1-v1.png", "bounds": {"x": 380, "y": 250, "width": 400, "height": 180}}],
  "edges": [{"edge_id": "F01_E1", "source": "F01_FEED", "target": "F01_R1", "directed": true, "points": [[240, 340], [380, 340]]}],
  "labels": [{"text_id": "F01_TEMP", "text": "350 °C", "role": "condition", "associated_node_id": "F01_R1", "nearest_to_associated": true, "x": 580, "y": 530, "anchor": "middle"}],
  "generation_record_ids": ["gen-f01-r1"],
  "editability": "state precisely which elements remain raster"
}
```

`base_image` and `masks` are optional. A node can instead have `shape` (`rect`, `circle`, or `ellipse`) for an editable primitive, or no path when its content is retained in the base. Keep node groups and bounds even for retained-base content. All labels must be real SVG text and all connectors real SVG polylines when editable SVG is required. A PNG inside an SVG wrapper is not an editable substitute.

## Real generation log

Append only after an observed tool call. Save the exact prompt first. A successful record requires an existing output, its actual hash, and all actual reference images. `tool_version` can be `not exposed by tool result` when that is true; never invent a version. `operation` is `generate` or `edit`; deterministic composition is recorded separately by `render`.

```json
{
  "record_id": "gen-f01-r1",
  "figure_id": "F01",
  "round": 1,
  "operation": "edit",
  "tool_name": "generate_image",
  "tool_version": "not exposed by tool result",
  "status": "success",
  "parameters": {"detail": "standard", "reference_image_count": 2},
  "prompt_path": "/app/work/prompts/F01-r1.txt",
  "references": [{"path": "/input/figures/F01.png", "role": "original"}, {"path": "/input/style/reference.png", "role": "style"}],
  "output_path": "/app/work/generated/F01-raw.png"
}
```

Use `status: failed` with the real error and no output for a failed call. Every `generation_record_ids` or `asset_generation_record_ids` reference must resolve to a real successful log entry with a matching output hash; use an empty list for a supplied asset with no in-run generation claim. `record` verifies paths and hashes; it cannot prove a call happened, so the agent must not write hypothetical records.

## Per-figure render record

`render --render-record` writes one record per figure; `check --render-record-dir` (optional) binds the current spec and delivered SVG/PNG to it. A mismatch means stale output: rerun `render` and `check`; never edit the record by hand. Omit the flag only when an explicitly partial run has no rendered figure.

```json
{
  "figure_id": "F01",
  "record_type": "deterministic_svg_composition_not_image_generation",
  "spec": "/app/work/figure-specs/F01.json",
  "spec_sha256": "hash-of-current-spec",
  "svg": "/app/output/figures/F01.svg",
  "svg_sha256": "hash-of-delivered-svg",
  "png": "/app/output/figures/F01.png",
  "png_sha256": "hash-of-delivered-png",
  "renderer": "cairosvg",
  "dimensions": [1200, 675]
}
```

## Result contract and process status

`result.json` always starts with the exact top-level `case_id`. Satisfy every field in the current case's `output_contract` and nothing forbidden by it. If it is a supported JSON Schema, `validate-result` reads it directly. Otherwise transcribe its exact field names, requiredness, types, nesting, and closure to `/app/work/result-contract.json` and pass `--schema`; `x-output-file: true` marks an absolute file path that must exist. Do not turn an example-shaped contract into guessed JSON Schema without reading the case.

If the contract is closed, do not add `status`, `sources`, `uncertainty`, `change_records`, or convenience fields. Put those in `/app/work/status.json`, `/app/work/sources.json`, `/app/work/change-records.jsonl`, and the visual review, or in fields explicitly allowed by the case. A process `partial` or `blocked` state never licenses a false completed result.
