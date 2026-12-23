---
name: scientific-data-visualization
description: >-
  Use when an Agent must turn actual CSV/TSV/TXT, JSON records, Excel sheets, or SQLite tables/queries under /input into scientific figures with verified numerical mappings, source-row provenance, standalone captions, and real PNG/SVG/PDF exports (group comparison, time trend, distribution, x/y correlation, category composition; 300 dpi, column width, CJK/font handling). Do not use for photo editing, microscopy scale bars, causal inference without a supported design, or when no actual data source exists.
---

# Scientific data visualization

Turn the actual case data into a verified, reproducible figure set. Produce the figure and caption early, then improve only demonstrated defects. Correct data-to-ink mapping and honest partial output take priority over figure count or decoration.

## Read this first

Goal: deliver real figures, captions, and exports whose every element maps to actual source rows and whose statistics come from the archived cleaned data.

Hard constraints:

1. Read `/input/task.md` and `/input/case.json` first. Never infer columns, figure types, or expected outputs from a dataset name.
2. The `task.md` requirement registry is the denominator. Every requested figure must be fulfilled; an unresolved, missing, or partial requirement prevents `complete`.
3. Never hand-write statistics, plot-data, or captions. Change the specification and re-run so mapping, plot-data, captions, and `result.json` share one source.
4. Keep raw evidence: source hashes, one-based source rows, original values, and figure-specific exclusions. Never silently drop, average, interpolate, or convert a censored `<x` mark to zero.
5. Significance tests require an explicit request (negation means no test) and a declared observation unit plus independent/paired design. Paired tests require a valid one-to-one `pair_id` and exactly two conditions.

Shortest path — writes an honest partial `result.json` checkpoint before rendering, then renders and checkpoints after every figure:

```bash
python3 /skills/weekly-skill/scripts/visualize.py run \
  --input /input --work /app/work --output /app/output
```

## 1. Inspect the actual task and inputs

Read `/input/task.md` and `/input/case.json`, including units, observation unit, task intent, constraints, and every `output_contract` field. Do not infer columns or expected outputs from a dataset name.

```bash
python3 /skills/weekly-skill/scripts/visualize.py inspect \
  --input /input --work /app/work
```

Read `/app/work/inspection.json` and `/app/work/plot-spec.auto.json`. In `inspection.json` check `sources` (loaded or `failed` with the real error), `profiles` (actual row counts, inferred types, missing/nonfinite counts, finite numeric observations, duplicate counts), `unit_map`, `task_requirements`, `unresolved_requirements`, `source_load_failures`, and every proposed figure. The requirement denominator comes from `/input/task.md`, not from the generated figure list. Do not dump full tables into the conversation.

Pass: every needed source is either loaded with its hash or recorded as a visible load failure; every proposed variable is named in the task or uniquely resolvable; any ambiguity is already listed in `unresolved_requirements`. If it fails: read the recorded error or unresolved reason and go to **Common failures and recovery**; do not pick an arbitrary column to make the run look complete. `inspect` exits 0 even when a source fails, so check `source_load_failures` rather than the exit code alone.

## 2. Confirm the minimum figure specification

If `plot-spec.auto.json` matches every task requirement, use it directly. Otherwise copy it to `/app/work/plot-spec.json` and change only the necessary source, columns, figure type, filters, units, intervals, inference design, panel labels, font, or export settings. Preserve each `requirement_id`. The schema and figure-choice rules are in [references/method.md](references/method.md). Never drop an unresolved requirement from the denominator or choose an arbitrary numeric column to make the run appear complete.

- **Group comparison:** raw points + mean and 95% CI by default; deterministic horizontal separation avoids the mean's exact x position, including n=1 and odd-n groups, so a raw point is not hidden beneath the mean marker. Use points/intervals rather than bars when group differences are the focus.
- **Time:** chronologically ordered lines, never unordered categories. With repeated time/group keys, `aggregation="none"` preserves raw points without connecting lines and forces honest partial; it never silently averages. Mean aggregation and SD/SE/CI require explicit `aggregation="mean"`, an independent replicate `observation_unit`, and a declared repeat structure. Lines break at observed intermediate time keys lacking finite observations; no interpolation bridges those gaps.
- **Distribution:** histogram for adequate samples, individual points when any group has n<5.
- **Relationship:** complete-pair scatter; use categorical color + shape or a continuous sequential color scale according to the variable type. Spearman is recognized before generic “correlation coefficient”; captions use Pearson `r` versus Spearman `ρ` correctly. A generic “correlation”/scatter request alone does not add an unrequested coefficient.
- **Composition:** horizontal zero-baseline bars, not a default pie chart. Any remainder aggregation must remain explicit and source-row traceable.

Bars encoding magnitude must include zero. Do not use a non-zero baseline to exaggerate bar lengths, meaningless dual axes, or stacking that hides the requested comparison. Log requests require a reason and positive plotted values after complete-case handling. Missing units must be shown as `unit not reported`, not invented.

Pass: every resolved requirement has one figure with source, variables, figure type, and requirement id; unresolved requirements remain explicit. If it fails: fix the specification mapping (source, columns, type, units, filters, inference) or leave the requirement unresolved; do not delete it.

## 3. Execute the complete pipeline

Automatic specification:

```bash
python3 /skills/weekly-skill/scripts/visualize.py run \
  --input /input --work /app/work --output /app/output
```

Confirmed specification:

```bash
python3 /skills/weekly-skill/scripts/visualize.py run \
  --input /input --work /app/work --output /app/output \
  --spec /app/work/plot-spec.json
```

Optional `--max-figures N` lowers the hard rendering bound; the default and maximum are six figures.

The command discovers actual tables/SQLite, audits quality, writes raw and cleaned snapshots, computes statistics, saves plot-data, renders figures and captions, and projects the dynamic output contract into `/app/output/result.json`. It writes an honest partial checkpoint before rendering and after every figure. Keep successful earlier artifacts if a later figure or format fails.

Read `/app/output/result.json` (`status`, `figures[*].status`, `exports`, `export_errors`, `uncertainty`) and `/app/output/quality/task-coverage.json`. Pass: `run` exits 0 with `status="complete"`, all requirements fulfilled, and every figure `complete`. Exit 2 is expected for an honest `partial` or `no_data`; inspect the reason instead of re-running blindly.

Do not hand-write a second set of means, SD/SE/CI, sample sizes, p-values, or captions. Change the specification and re-run so all values have one source. Exact duplicates and IQR outliers are retained by default. Missing rows and numeric `+inf/-inf` are excluded only per figure, with mutually exclusive categories, source rows, fully excluded groups, and the post-filter denominator recorded. Profiles, finite group `n`, statistics, mapping, plot-data, legends, captions, and `result.json` all use those same finite observations. Strict JSON output never contains `Infinity`, `-Infinity`, or `NaN` numeric constants.

If it fails: keep the real outputs already written, read the per-figure `error` / `export_errors` or `uncertainty`, fix the specification or environment, and re-run into a clean output directory for a final reproducibility comparison.

## 4. Apply statistical guards

Do not perform significance testing unless the task explicitly requests it. Negated requests such as “do not perform a significance test” mean no test. A requested test also needs an established observation unit and independent/paired design read from actual case/spec semantics; never default to independent. Design declarations accept paired/within-subject/within-participant/repeated-measures/matched and independent/between-subject/between-participant/unpaired; conflicting declarations fail closed. Paired tests additionally require a valid `pair_id` and exactly two conditions. Missing or conflicting semantics produce `inference.status="needs_review"`, preserve the descriptive figure, and make the run partial. Multi-group pairwise tests use Holm adjustment over the full figure family.

If sample size, variance, pairing, or distributional prerequisites are inadequate, preserve the descriptive figure and record why no test was performed. Never add decorative stars, substitute an unrequested test, mislabel SD as SE/CI, or infer pairing from row order. See [references/method.md](references/method.md) for the implemented tests and assumptions.

Pass: each requested test has `inference.status="complete"` with saved tests, assumptions, and (for paired) pair ids/source rows/differences; or `needs_review` with the reason and a partial descriptive figure. If it fails: add the real design semantics (`observation_unit`, `statistical_design`, `pair_id`) from the case, or accept the honest partial.

## 5. Inspect real exports

Default output is a real PNG at 300 dpi and SVG; the actual contract may add PDF or physical dimensions. Check that the final image exists in this run, then view it or a rendered preview at target column width. If PDF is requested, render it with an available tool such as `pdftoppm` and inspect that rendering. Use `pdffonts` when available.

Check Chinese and mathematical glyphs, actual CJK font assignment, clipping, adjacent tick and legend/data overlap, small text, legend entries versus series colors/markers, panel order, zero baselines, color-bar range/direction, and grayscale/color-vision distinguishability. Long comparison labels are wrapped without truncation; point-comparison legends are placed outside the data area, with multiple columns for larger group sets. Do not reduce fonts below 8 pt to hide crowding. Redundant markers or line styles must remain readable when color is removed. A `partial` status never substitutes for viewing the PNG: an obscured or unreadable export remains a defect. Automatic checks do not establish “publication quality”; if no image-viewing tool exists, record that visual review was not possible.

Pass: the final PNG (and rendered PDF, if requested) is actually viewed at the target width and the visual items above are acceptable; or the defect is recorded and the figure is `partial`. If it fails: fix layout/font/spec and re-run; never report an unviewed or overlapping image as publication-ready.

## 6. Verify and finish honestly

```bash
python3 /skills/weekly-skill/scripts/visualize.py verify \
  --output /app/output
```

Review `/app/output/result.json`, `figures/`, `captions.md`, `captions/`, `plot-data/`, `data/`, `quality/`, `code/`, `run-spec.json`, and `reproduce.sh`. `verify` checks current hashes/freshness, real PNG dimensions/DPI, finite-observation accounting, captions, series/error definitions, comparison statistics recomputed from archived cleaned data, strict JSON numbers, and the archived output contract recursively.

`complete` is valid only when every requirement in the independent `task.md` registry has a corresponding complete figure and every required analysis/export completed; unresolved, missing, partial, or failed requirements prevent `complete`. A legal finite-only figure with explicitly accounted exclusions can still be complete. `partial` preserves real artifacts and identifies unmet requests, unresolved variable/source mappings, truncation, font/export failures, visual collisions, or inference limitations. `no_data` is used for empty/unreadable inputs; never substitute a blank successful image. `run` and `verify` both return exit code 0 only for `complete`, and exit code 2 otherwise.

The result is constructed by contract projection, not by deleting extra keys afterward. With `additionalProperties: false`, only declared properties are emitted, including at nested objects and array items. Case-supplied custom fields such as a non-empty `custom_note` are preserved verbatim. Unknown optional fields remain null and are listed in `quality/contract-validation.json`; when the contract is open they are also identified in `uncertainty`. A required but unpopulated field is recorded by full path and forces consistent `partial` status rather than fabricated content or contract-extra keys.

Pass: `verify` exits 0 with `"valid": true` and `status="complete"`, or exits 2 with a recorded honest `partial`/`no_data` reason that matches `result.json`. If it fails: never edit hashes or JSON by hand; fix the specification/environment and re-run into a clean output directory.

The default seed is 20261214 and the hard rendering bound is six figures. Keep tool output compact and avoid unnecessary re-renders under the 64-request/900-second budget. The script requires Python 3.10+, NumPy, pandas, Matplotlib, SciPy, and Pillow; `.xlsx` additionally requires openpyxl and legacy `.xls` requires xlrd, with format-specific load errors rather than false empty data. It performs no downloads and records actual runtime versions and fonts. Missing dependencies or fonts require an honest failure, not an undeclared installation or false success.

## Common failures and recovery

| Symptom | Cause | Action |
|---|---|---|
| `.xlsx`/`.xls` source is `failed` with a `requires openpyxl`/`requires xlrd` message and the run may end `no_data` | Format-specific engine missing; the file was not treated as empty | Report the real dependency error; do not relabel the table as empty. Use an allowed environment install or a documented format conversion, then re-run; otherwise keep honest `no_data`/partial. |
| `inference.status="needs_review"` with “observation unit and independent/paired design were not established”, or conflicting design text | No declared design/observation unit, or conflicting paired/independent declarations | Read the actual case semantics and add `observation_unit` and `statistical_design` (plus `pair_id` for paired); never infer pairing from row order or assume independence. |
| `needs_review` with “paired design lacks a valid pair identifier”, duplicate pair-condition rows, or fewer than three complete pairs | Missing/duplicate `pair_id`, or incomplete pairs | Keep the descriptive figure and partial status; fix the `pair_id` mapping or data if the case genuinely provides it, otherwise record the limitation. |
| Time figure is `partial`, shows raw points without lines, and `aggregation` starts with `none; repeated` | Repeated time/group keys without explicit `aggregation="mean"` plus independent replicate unit/repeat structure | Keep the raw unaggregated points. Only set `aggregation="mean"` and declare `observation_unit` + `repeat_structure` when the case supports independent replicates; never average silently. |
| A requirement is `unresolved`/`missing` and `status="partial"` with no figure | Ambiguous figure type, source table, or variable role in the task text | Write an explicit `plot-spec.json` mapping for that `requirement_id` (source/columns/type) or leave it honestly unresolved; do not pick the first numeric column or first table. |
| Figure is `partial` with `Text extends outside the canvas`, `Missing font glyphs`, or legend/tick overlap candidates | Overflowing labels, missing glyph coverage, or crowded legend/ticks | Use a covering font (or set `font_path` in the spec), wrap/shorten labels, move the legend outside, widen the canvas, keep fonts ≥8 pt, then re-run and view the PNG. |
| `export_errors` names a failed format while earlier formats exist; PDF font warning from `pdffonts` | Export rendering/validation failed or a font lacks confirmed embedding | Keep the successful formats; fix the cause, re-run, render PDF with `pdftoppm`, and re-check `pdffonts`. SVG/PDF are not reported as successes when their checks fail. |
| `result.json` is `partial` because a required contract field is unpopulated, or `quality/contract-validation.json` lists `required_missing` | Closed contract requires a field the case did not supply | Record the exact field path; do not add undeclared keys or invent narrative. Supply a legal case value or keep consistent `partial`. |
| Empty table/query yields `no_data` instead of a figure | Empty/unreadable input, empty SQL result, or missing dependency | Check the actual path, query, and load error; never draw a blank successful image. |
| Paired/independent inference is skipped after a Shapiro–Wilk or Levene check, or a group has n<3 or zero variance | Statistical prerequisites are not met | Preserve the descriptive figure and recorded reason; never substitute an unrequested test or decorative stars. |

## Final checklist

- [ ] `/input/case.json` and `/input/task.md` were read; every needed source is loaded or its failure is recorded with a real error.
- [ ] `quality/task-requirements.json` matches the `task.md` clauses and `quality/task-coverage.json` shows every requirement fulfilled before `complete`.
- [ ] `result.json` status matches `run` and `verify` exit codes; a closed contract emits only declared keys and has no unpopulated required fields.
- [ ] Each figure caption states plotted/denominator rows, exclusions, units or `unit not reported`, error definition (SD/SE/95% CI/none), inference or “no test performed”, source hash, and exports.
- [ ] Caption symbol matches the statistic (Pearson `r`, Spearman `ρ`); no coefficient, test, or stars appear unless requested.
- [ ] Statistical semantics are declared (observation unit, independent/paired design, valid `pair_id` for paired); no silent independence or row-order pairing.
- [ ] Final PNG (and PDF rendering, if requested) was viewed at target width; CJK/glyphs, clipping, ticks, legend/series mapping, zero baseline, color-bar range/direction, and grayscale/color-vision distinguishability were checked.
- [ ] Plot-data and captions retain one-based source rows and original values; `verify` passes hashes, freshness, and statistical recomputation.
- [ ] Limits are recorded honestly (unresolved requirements, visual collisions, inference review, missing dependencies/fonts, partial/no_data), not hidden.

A passing checklist or `verify` only proves the checked rules; it does not prove scientific correctness. View the images yourself and spot-check values and source rows against the original data.

## Do not do

- Do not choose columns, figure types, or units from a dataset name, or select the first numeric column/table just to produce a figure.
- Do not hand-edit `result.json`, plot-data, statistics, captions, hashes, or checks to reach `complete`; change the spec and re-run.
- Do not add tests, stars, coefficients, or impute/average repeated time keys the task did not request, and do not infer pairing from row order.
- Do not present a `partial`/failed figure as publication-ready or drop an unresolved requirement from the denominator.
- Do not install packages, download data, or substitute empty/blank output silently when a dependency, font, or source fails.

## Minimal synthetic example

The text-only example in [examples/minimal-synthetic/](examples/minimal-synthetic/) contains six synthetic rows, a data dictionary, task, and dynamic output contract. It is not an official case or prepared answer.

```bash
python3 /skills/weekly-skill/scripts/visualize.py run \
  --input /skills/weekly-skill/examples/minimal-synthetic \
  --work /app/work/minimal-example \
  --output /app/output/minimal-example
```

Expected schematic outcome: one raw-point group-comparison figure with mean and 95% CI, PNG/SVG exports, source-linked plot-data, a caption explicitly stating that no significance test was performed, and `result.json`. Inspect the actual generated files rather than assuming this schematic outcome succeeded.
