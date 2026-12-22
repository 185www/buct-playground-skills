---
name: scientific-data-visualization
description: >-
  Use when an Agent must turn actual CSV/TSV/TXT, JSON records, Excel sheets, or SQLite tables/queries into scientific figures with verified numerical mappings, source-row provenance, standalone captions, and real PNG/SVG/PDF exports. Supports schema-driven group comparison, time trends, distributions, x/y relationships, and category composition under /input/case.json and /input/task.md. Do not use for photo editing, microscopy scale bars, causal inference without a supported design, or when no actual data source exists.
---

# Scientific data visualization

Produce the figure and caption early, then improve only demonstrated defects. Correct data-to-ink mapping and honest partial output take priority over figure count or decoration.

## 1. Read the actual task and inspect inputs

Read `/input/task.md` and `/input/case.json`, including units, observation unit, task intent, constraints, and every `output_contract` field. Do not infer columns or expected outputs from a dataset name.

Run:

```bash
python3 /skills/weekly-skill/scripts/visualize.py inspect \
  --input /input --work /app/work
```

Read `/app/work/inspection.json`, `/app/work/plot-spec.auto.json`, and the independent `task_requirements` registry. Check source load errors, actual row counts, inferred types, missing and nonfinite counts, finite numeric observations, duplicate counts, units, every proposed figure, and every unresolved requirement. The requirement denominator comes from `/input/task.md`, not from the generated figure list. Do not dump full tables into the conversation.

## 2. Confirm the minimum figure specification

If the automatic specification matches every task requirement, use it directly. Otherwise copy `plot-spec.auto.json` to `/app/work/plot-spec.json` and change only the necessary source, columns, figure type, filters, units, intervals, inference design, panel labels, or export settings. Preserve each `requirement_id`. The schema and figure-choice rules are in [references/method.md](references/method.md). Never drop an unresolved requirement from the denominator or choose an arbitrary numeric column to make the run appear complete.

- **Group comparison:** raw points + mean and 95% CI by default; deterministic horizontal separation avoids the mean's exact x position, including n=1 and odd-n groups, so a raw point is not hidden beneath the mean marker. Use points/intervals rather than bars when group differences are the focus.
- **Time:** chronologically ordered lines, never unordered categories. With repeated time/group keys, `aggregation="none"` preserves raw points without connecting lines and forces honest partial; it never silently averages. Mean aggregation and SD/SE/CI require explicit `aggregation="mean"`, an independent replicate `observation_unit`, and a declared repeat structure. Lines break at observed intermediate time keys lacking finite observations; no interpolation bridges those gaps.
- **Distribution:** histogram for adequate samples, individual points when any group has n<5.
- **Relationship:** complete-pair scatter; use categorical color + shape or a continuous sequential color scale according to the variable type. Spearman is recognized before generic “correlation coefficient”; captions use Pearson `r` versus Spearman `ρ` correctly. A generic “correlation”/scatter request alone does not add an unrequested coefficient.
- **Composition:** horizontal zero-baseline bars, not a default pie chart. Any remainder aggregation must remain explicit and source-row traceable.

Bars encoding magnitude must include zero. Do not use a non-zero baseline to exaggerate bar lengths, meaningless dual axes, or stacking that hides the requested comparison. Log requests require a reason and positive plotted values after complete-case handling. Missing units must be shown as `unit not reported`, not invented.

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

The command discovers actual tables/SQLite, audits quality, writes raw and cleaned snapshots, computes statistics, saves plot-data, renders figures and captions, and projects the dynamic output contract into `/app/output/result.json`. It writes an honest partial checkpoint before rendering and after every figure. Keep successful earlier artifacts if a later figure or format fails.

Do not hand-write a second set of means, SD/SE/CI, sample sizes, p-values, or captions. Change the specification and re-run so all values have one source. Exact duplicates and IQR outliers are retained by default. Missing rows and numeric `+inf/-inf` are excluded only per figure, with mutually exclusive categories, source rows, fully excluded groups, and the post-filter denominator recorded. Profiles, finite group `n`, statistics, mapping, plot-data, legends, captions, and `result.json` all use those same finite observations. Strict JSON output never contains `Infinity`, `-Infinity`, or `NaN` numeric constants.

## 4. Apply statistical guards

Do not perform significance testing unless the task explicitly requests it. Negated requests such as “do not perform a significance test” mean no test. A requested test also needs an established observation unit and independent/paired design read from actual case/spec semantics; never default to independent. Paired tests additionally require a valid `pair_id` and exactly two conditions. Missing or conflicting semantics produce `inference.status="needs_review"`, preserve the descriptive figure, and make the run partial. Multi-group pairwise tests use Holm adjustment over the full figure family.

If sample size, variance, pairing, or distributional prerequisites are inadequate, preserve the descriptive figure and record why no test was performed. Never add decorative stars, substitute an unrequested test, mislabel SD as SE/CI, or infer pairing from row order. See [references/method.md](references/method.md) for the implemented tests and assumptions.

## 5. Inspect real exports

Default output is a real PNG at 300 dpi and SVG; the actual contract may add PDF or physical dimensions. Check that the final image exists in this run, then view it or a rendered preview at target column width. If PDF is requested, render it with an available tool such as `pdftoppm` and inspect that rendering. Use `pdffonts` when available.

Check Chinese and mathematical glyphs, actual CJK font assignment, clipping, adjacent tick and legend/data overlap, small text, legend entries versus series colors/markers, panel order, zero baselines, color-bar range/direction, and grayscale/color-vision distinguishability. Long comparison labels are wrapped without truncation; point-comparison legends are placed outside the data area, with multiple columns for larger group sets. Do not reduce fonts below 8 pt to hide crowding. Redundant markers or line styles must remain readable when color is removed. A `partial` status never substitutes for viewing the PNG: an obscured or unreadable export remains a defect. Automatic checks do not establish “publication quality”; if no image-viewing tool exists, record that visual review was not possible.

## 6. Verify and finish honestly

```bash
python3 /skills/weekly-skill/scripts/visualize.py verify \
  --output /app/output
```

Review `/app/output/result.json`, `figures/`, `captions.md`, `captions/`, `plot-data/`, `data/`, `quality/`, `code/`, `run-spec.json`, and `reproduce.sh`. `verify` checks current hashes/freshness, real PNG dimensions/DPI, finite-observation accounting, captions, series/error definitions, comparison statistics recomputed from archived cleaned data, strict JSON numbers, and the archived output contract recursively.

`complete` is valid only when every requirement in the independent task.md registry has a corresponding complete figure and every required analysis/export completed; unresolved, missing, partial, or failed requirements prevent `complete`. A legal finite-only figure with explicitly accounted exclusions can still be complete. `partial` preserves real artifacts and identifies unmet requests, unresolved variable/source mappings, truncation, font/export failures, visual collisions, or inference limitations. `no_data` is used for empty/unreadable inputs; never substitute a blank successful image. `run` and `verify` both return exit code 0 only for `complete`, and exit code 2 otherwise.

The result is constructed by contract projection, not by deleting extra keys afterward. With `additionalProperties: false`, only declared properties are emitted, including at nested objects and array items. Case-supplied custom fields such as a non-empty `custom_note` are preserved verbatim. Unknown optional fields remain null and are listed in `quality/contract-validation.json`; when the contract is open they are also identified in `uncertainty`. A required but unpopulated field is recorded by full path and forces consistent `partial` status rather than fabricated content or contract-extra keys.

The default seed is 20261214 and the hard rendering bound is six figures. Keep tool output compact and avoid unnecessary re-renders under the 64-request/900-second budget. The script requires Python 3.10+, NumPy, pandas, Matplotlib, SciPy, and Pillow; `.xlsx` additionally requires openpyxl and legacy `.xls` requires xlrd, with format-specific load errors rather than false empty data. It performs no downloads and records actual runtime versions and fonts. Missing dependencies or fonts require an honest failure, not an undeclared installation or false success.

## Minimal synthetic example

The text-only example in [examples/minimal-synthetic/](examples/minimal-synthetic/) contains six synthetic rows, a data dictionary, task, and dynamic output contract. It is not an official case or prepared answer.

```bash
python3 /skills/weekly-skill/scripts/visualize.py run \
  --input /skills/weekly-skill/examples/minimal-synthetic \
  --work /app/work/minimal-example \
  --output /app/output/minimal-example
```

Expected schematic outcome: one raw-point group-comparison figure with mean and 95% CI, PNG/SVG exports, source-linked plot-data, a caption explicitly stating that no significance test was performed, and `result.json`. Inspect the actual generated files rather than assuming this schematic outcome succeeded.
