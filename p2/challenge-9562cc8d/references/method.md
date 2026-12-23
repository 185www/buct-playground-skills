# Method and interface reference

## Scope

This workflow converts actual delimited files, JSON records, Excel sheets, or SQLite tables/queries into scientific figures with an auditable data-to-ink mapping. It supports five intents: group comparison, ordered time trends, continuous distributions, x/y relationships, and unordered category composition. It does not infer a dataset schema from a dataset name.

It is not an image editor, microscopy scale-bar tool, causal-inference engine, or general statistical consulting system. Office/slide/diagram generation is outside the script. If another tool creates editable Office or diagram artifacts, the task still requires real rendered PDF/PNG previews and an honest export check.

## Input and provenance

`inspect` reads `/input/case.json` and `/input/task.md`, then recursively discovers CSV, TSV, TXT, JSON/JSONL/NDJSON, XLSX/XLS, SQLite, DB, and SQLite3 inputs. XLSX uses openpyxl; legacy XLS uses xlrd. A missing format-specific engine is a visible source-load failure, not an empty table. The two instruction files are never treated as data tables. SQLite databases are opened read-only. If `case.json` contains a query object with an `sql` string beginning with SELECT or WITH, that query is executed; otherwise every non-internal table/view is read with a quoted identifier.

Every source receives a SHA-256 hash. Each observation receives its source identifier and one-based source data-row number (the CSV header is not a data row). `work/source-snapshots/` preserves the loaded raw tables and `work/cleaned/` preserves analysis types. `output/data/` contains the cleaned tables and their raw/cleaned hashes. The mapping JSON stores the original file, source hash, SQL query where applicable, filters, cleaning policies, aggregation, statistics, encodings, axis labels/scales, legend definitions, and error-interval definition. Point-based comparisons additionally save `<figure>.observations.csv` with every actual raw point's source row, original y value, jittered x position, series label, color, and marker; the aggregate CSV stores mean/interval positions and encodings.

## Data quality rules

- Numeric parsing occurs only when every non-missing value is parseable after trimming and thousands-separator removal. Datetime parsing requires a date/time-like column name and at least 80% parseable values. Every conversion is recorded.
- Exact duplicates and 1.5×IQR outliers are counted and retained by default. `duplicate_policy: "drop_exact"` is the only supported removal and must be explicitly specified; no duplicate averaging occurs.
- Missing rows and nonfinite numeric values (`+inf/-inf`) are excluded separately for each figure using only that figure's required columns. Missing has precedence, making the two exclusion categories mutually exclusive. The accounting identity is `rows_after_filter = plotted_rows + excluded_missing_rows + excluded_nonfinite_rows`; source row identifiers, per-column reasons, and groups left with no finite complete observation are retained.
- Numeric profiles use finite observations for `finite`, examples, extrema, quantiles, IQR fences, and outlier counts, while separately reporting `missing`, `nonmissing`, and `nonfinite`. Raw/source and cleaned CSV snapshots retain the original nonfinite values for audit; no nonfinite number enters plot-data or aggregate statistics.
- A figure never applies a global `dropna`, silently removes extremes, or replaces a raw distribution with its mean. Finite group `n`, means/intervals, mapping, plot-data, legends, captions, and result statistics derive from the same filtered rows.
- Empty inputs and empty query results produce `no_data`, not a blank successful PNG. A non-empty table with no finite complete observations for the requested figure produces `partial`; both `run` and `verify` then return exit code 2.

## Figure selection

Before generating a specification, the workflow scans task.md clauses into a requirement registry with stable `requirement_id`, figure intent, evidence, source/variable mapping, and unresolved reasons. Scatter plus distribution, trend plus group comparison, and requirements routed to distinct input tables remain separate denominator items. A single intent produces no extra figure. Ambiguous figure type, source table, or variable role stays `unresolved`; the workflow does not select the first table or an arbitrary numeric column to fill a spec. `quality/task-requirements.json` stores the denominator and `quality/task-coverage.json` compares it with the actual figure registry. `complete` requires every registered requirement to be fulfilled; the six-figure bound can still truncate a larger set honestly.

| Data design and intent | Default encoding | Reason and important limits |
|---|---|---|
| Continuous value by unordered group | Raw points + group mean and 95% CI; deterministic horizontal separation leaves a central gap around the mean, including n=1 and odd-n groups | Preserves distributions and group sample sizes without hiding a raw point at the mean's exact coordinates. Point/interval position avoids bar-length distortion. More than 30 groups requires explicit task-justified filtering/panels. |
| Ordered time + numeric value | Chronologically ordered line, with color + marker + line style for each series | Time is not treated as an unordered category. Repeated time/group keys under `aggregation="none"` remain raw unconnected points and force partial. Only explicit `aggregation="mean"` plus declared independent replicate unit and repeat structure permits means and intervals. Missing intermediate observed time keys interrupt the line without interpolation. |
| One continuous variable | Histogram; individual points when any plotted group has n<5 | Shows the distribution rather than substituting a mean. Histogram bins and all source-row memberships are saved. |
| Two continuous variables | Complete-pair scatter; optional categorical color/marker or continuous viridis color scale | No causal or fitted relationship is implied. Continuous color uses the observed range and low-to-high direction. |
| Unordered category counts/sums | Horizontal bars from zero, sorted by magnitude | Position/length is more accurate than pie angle/area. Above 20 categories, 19 are retained and the remainder is explicitly combined with all source rows and counts preserved. |

A bar encoding always includes zero. Non-zero position scales are allowed for points/intervals because they do not encode magnitude by length. Log-scaled zero-baseline bars are rejected. Log requests are checked after figure-specific complete-case handling; every non-positive plotted value is reported and none is silently removed. Dual axes are not generated.

Mixed-type categories are compared by original value, not string coercion. If integer `1` and string `"1"` coexist, their display labels include the type and their rows remain distinct.

## Statistics and captions

Group SD is the sample SD (`ddof=1`), SE is `SD/sqrt(n)`, and the 95% CI is `mean ± t(0.975, n−1) × SE`. No interval is fabricated for n=1. Every error bar, sample size, correlation estimate, and caption reads the same saved statistics object used to generate plot-data.

Significance testing is off unless explicitly requested and not negated by the task. The actual case/specification must establish the observation unit and independent or paired design; the automatic specification leaves an undeclared design null rather than assuming independence. Design declarations are read as words/phrases: paired, within-subject(s), within-participant(s), repeated-measures, matched, and the corresponding Chinese terms establish a paired design; independent, between-subject(s), between-participant(s), unpaired, and the corresponding Chinese terms establish an independent design. Conflicting paired/independent declarations fail closed rather than picking one. Missing/conflicting semantics yield `inference.status="needs_review"` and a partial descriptive result. Independent two-group contrasts use Welch's t-test. Multi-group pairwise contrasts use Holm adjustment within the figure's complete pairwise family. One-way ANOVA is available only when explicitly selected and its checks pass. Paired tests require exactly two conditions, a valid one-to-one `pair_id`, at least three complete pairs, and evaluable differences; pair IDs, paired differences, and source rows are saved. Incomplete pairs are omitted from the paired test calculation by the one-to-one pivot; the remaining complete-pair count is recorded.

For t/ANOVA paths, groups must have n≥3 and non-zero variance. Shapiro–Wilk checks are recorded; ordinary ANOVA additionally checks Levene's test. A failed or unevaluable prerequisite suppresses the test and records the reason instead of substituting an unrequested method. Paired multi-condition inference is not implemented. Exact adjusted p-values are preferred; stars appear only when requested and are defined in the caption. No decorative significance symbols are added.

Each caption states the study object/table, plotted and excluded row counts, marks, aggregation, units or missing-unit status, interval definition and independent replicate unit where aggregation requires one, group n, inference or non-inference statement, source hash, exports, and limitations. Pearson coefficients are labeled `r`; Spearman coefficients are labeled `ρ`. Captions are written as individual Markdown files and as `captions.md`; no figure receives a caption claiming a test that was not performed.

## Export and checks

The default is PNG at 300 dpi plus SVG. `output_contract` can require PDF, physical width, or higher DPI. Lower formal DPI is raised to 300 unless `allow_low_dpi` explicitly marks a preview. PNG is checked by decoding real pixels, PNG signature, physical size, and DPI metadata; physical size tolerates ±1 pixel for inch-to-pixel rounding. SVG is parsed as XML. PDF must have a PDF header; `pdffonts` checks embedded fonts when available.

Exports are written to a unique temporary work directory, validated, and atomically moved to `/app/output/figures`. Existing target files are removed before each attempted format. A failed format is absent from the successful export list, while earlier real formats are retained. `verify` checks hashes and freshness so stale PNG/PDF files cannot be reported as current successes.

Automatic visual audits cover available glyph support, actual CJK font assignment, canvas text bounds, active tick collisions, ordered legend labels, actual legend/point/line/error-bar/filled-artist intersections, minimum font size, actual artist color/marker/linestyle/counts, and bar baselines. Long comparison tick labels are wrapped without dropping characters; point-comparison legends are outside the axes, with one to three columns according to label length and group count. Tick or legend/data collisions make the figure and run `partial`. These checks do not prove aesthetic or publication quality, and a partial PNG is not automatically a visual pass. The Agent must view the final PNG and applicable SVG/PDF renderings at the intended physical width. Record any unavailable viewing tool, renderer-specific limitation, or unresolved issue honestly.

`verify` additionally recomputes comparison statistics from the archived cleaned data using the same finite-case rule and compares mapping, aggregate and raw-observation plot-data, available `result.statistics`, caption denominators, SD/SE/CI definitions, raw y values, and source rows. This detects synchronized edits to mapping and plot-data that disagree with the source snapshot. All generated JSON is written with nonfinite serialization disabled; verification rejects `Infinity`, `-Infinity`, `NaN`, and overflow-derived nonfinite numbers.

## Resolved specification

`run` uses `/app/work/plot-spec.auto.json` when `--spec` is absent. For precise task compliance, copy that file to `/app/work/plot-spec.json`, adjust only the necessary figure definitions, and pass `--spec /app/work/plot-spec.json`.

```json
{
  "version": 1,
  "seed": 20261214,
  "max_figures": 6,
  "figures": [
    {
      "id": "group_comparison",
      "type": "comparison",
      "source": "measurements",
      "group": "group",
      "value": "response",
      "mark": "point",
      "aggregation": "mean",
      "error": "95% CI",
      "units": {"response": "a.u."},
      "duplicate_policy": "retain",
      "inference": {"requested": false},
      "formats": ["png", "svg"],
      "dpi": 300,
      "width_in": 7.2,
      "height_in": 4.5
    }
  ]
}
```

The example is schematic and synthetic, not an official answer. Other figure types use `x`/`y` (correlation), `time`/`value` (time), `value` (distribution), or `category` with `aggregation: "count"` (composition). Optional `filters` use `{"column": ..., "op": "==|!=|>|>=|<|<=|in", "value": ...}`. Optional `panel` and `title` supply panel identifiers and task-specific titles.

## Output contract and statuses

`result.json` is constructed by recursively projecting every field declared in the actual `case.json.output_contract`. Both compact `fields` and JSON-Schema `properties` are supported, including nested objects and array `items`. Standard aliases bind to script-owned values for case ID, status, figures, captions, statistics, sources, uncertainty, change records, checks, plot-data, and environment. Exact-name custom fields can retain a legal value supplied in `case.json`, including a non-empty `custom_note`.

For `additionalProperties: false`, the projected result contains only declared properties at that object, with no subsequent merge of the working context. `quality/inspection.json` archives the contract and `quality/contract-validation.json` records unpopulated fields and required-field paths. Optional unknown fields remain null without inventing narrative; open contracts also identify them in `uncertainty`. Required unpopulated fields force `partial` consistently for `run` and `verify`. `verify` independently checks nested required fields, basic types, array items, and every closed object's exact key set; deliberate nested extra properties are rejected.

Without a closed contract, the full evidence context remains available, including `case_id`, `status`, `sources`, `uncertainty`, and `change_records`.

- `complete`: every requested figure and required analysis/export was completed and passed checks. Explicitly accounted missing/nonfinite exclusions do not by themselves prevent a legal finite-only figure from being complete.
- `partial`: at least one requested figure, required analysis/export, or required contract field is unmet, a visual collision remains, or the figure list was truncated by the bound. Real earlier artifacts remain available.
- `no_data`: no readable non-empty source/query could support a figure.

The run writes a partial `result.json` before rendering and checkpoints after every figure. `run` and `verify` return 0 only for `complete`, otherwise 2. The hard default is six figures, with fixed seed 20261214. Do not manually overwrite computed statistics or captions. Re-run from a corrected specification instead.

## Dependencies and reproducibility

Python 3.10+ with NumPy, pandas, Matplotlib, SciPy, and Pillow is required; openpyxl is required for `.xlsx` and xlrd for legacy `.xls`. The tested development environment was Python 3.12.4, NumPy 2.3.2, pandas 2.3.1, Matplotlib 3.10.9, SciPy 1.16.1, Pillow 12.2.0, openpyxl 3.1.5, and xlrd 2.0.2 for the real XLS test. Actual runtime versions are written into `result.json`. No network download is performed by the script. A CJK font such as Noto Sans CJK is required for Chinese text; missing fonts/glyphs cause an explicit partial result rather than tofu reported as success.

`output/reproduce.sh`, `output/run-spec.json`, and `output/code/` support a clean re-run. Use fixed input, a new work directory, and a new output directory. Reproducibility evidence should compare plot-data and raster hashes while allowing run IDs and timestamps in JSON to differ.

## Known limits

- Figure intents are limited to the five types above (comparison, time, distribution, correlation, composition). An unrecognized or ambiguous request stays `unresolved`/`partial`; the default hard bound of six figures can truncate a larger set honestly.
- Censored marks such as `<0.1` are not converted to zero or to an imputed value; the affected requirement stays unresolved/`partial` because no censored-data model is implemented.
- Colors use the fixed Okabe–Ito palette with redundant markers/line styles; histogram groups are distinguished by color only. The script does not parse a custom palette request from task text, and it does not run an automatic grayscale simulation. The Agent must still view the export for grayscale/color-vision distinguishability.
- Fonts come from an explicit spec `font_path` or the automatic CJK fallback chain (Noto Sans CJK/WenQuanYi). A font family named only in task prose or `output_contract` is not auto-parsed; set `font_path` in the resolved specification when a specific font is required.
- Paired inference drops incomplete pairs via the one-to-one pivot and records the complete-pair count; it does not write a separate list of dropped pair identifiers.
- `verify` recomputes comparison statistics from archived cleaned data and compares mapping statistics with plot-data for time/composition figures; it does not re-render PNG/SVG/PDF or run `pdftoppm`. PDF rendering and visual viewing remain manual checks recorded by the Agent.
