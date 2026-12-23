# Method and artifact contracts

## One canonical lineage

The Agent supplies interpretation and explicit rules in `plan.json`; `scripts/workflow.py` owns deterministic computation and writing. Stage outputs live under `/app/work/stages/{import,clean,analyze,visualize,report}/`. Stable IDs are `source_id`, joined `record_id` (`R00000001`, …), `rule_id`, `analysis_id`, `figure_id`, and `response_id`. IDs with letters, digits, `_`, and `-` are recommended; projection paths use dots and optional numeric list indices.

The canonical object follows `schemas/canonical-result.schema.json`. The manifest follows `schemas/manifest.schema.json`. Stage-result envelopes additionally contain stable `artifacts` paths and the following payloads:

| Stage | Payload | Principal artifacts |
|---|---|---|
| import | `record_count`, `sources`, `queries`, `joins`, `field_mapping` | `records.jsonl`, `sources.json`, `queries.json`, `join-report.json`, `field-mapping.json` |
| clean | `summary` with row/missing/exclusion counts and change records | `cleaned.jsonl`, `ledger.jsonl`, `summary.json` |
| analyze | `analyses` keyed by `analysis_id`, analysis issues | `analyses.json` |
| visualize | `figures` keyed by `figure_id`, local figure issues | `figures.json`; published PNG/SVG/plot-data CSV |
| report | actual optional exports and export issues | `exports.json` |

Every stage also has `stage-result.json`. The manifest hashes these declared artifacts. Downstream composition stops at the first incomplete/failed current stage, so an old later-stage success cannot leak into a new run.

## Source declarations

A minimal source has `source_id`, `path`, and `columns`. Each canonical column declaration supports:

```json
"response": {
  "source_name": "response_g",
  "type": "numeric",
  "unit": "g",
  "description": "Measured response"
}
```

`type` is normally `numeric`, `categorical`, or `string`. The shorthand `"canonical": "source_column"` is normalized to `{"source_name": "source_column"}` before any unit, type, or filter binding; it does not declare a unit, so a conversion requiring unit confirmation fails with `unit_conflict`. Omitted `columns` retains columns under their original names without adding semantics; required analyses still need correctly typed fields. CSV defaults to UTF-8 with BOM tolerance, comma delimiter, and header row zero. Set `delimiter`, `encoding`, `header`, or `column_names` when the actual file differs. `header: null` plus `column_names` handles headerless files. XLSX uses `openpyxl`; legacy XLS uses `xlrd`; `sheet` selects a worksheet. JSON input is a list of objects or an object with a `records` list.

`primary_key` may be a string or list. Import reports null and duplicate key rows. `primary_key_strict: true` turns either into an import failure. A non-strict candidate key does not silently deduplicate; the cleaning duplicate policy still applies.

SQLite declarations replace `columns` source names as usual and add:

```json
{
  "format": "sqlite",
  "query": "SELECT sample_id, value FROM measurements ORDER BY sample_id",
  "max_rows": 10000,
  "allow_empty": false
}
```

Only one SELECT/WITH is accepted. A single optional unquoted trailing terminator is removed; semicolons inside SQL quotes, quoted identifiers, or comments do not count as extra statements. The original query becomes a subquery with `LIMIT max_rows`. Both SQL strings, database SHA-256, row bound, returned rows, and read-only status are recorded. Query failure, empty required results, interruption, and unavailable databases are not replaced with empty synthetic data.

## Joins and cardinality

The bounded join chain starts with the first join's `left` source. Every subsequent join uses that same left chain. Required fields are `left`, `right`, `left_keys`, `right_keys`; options are `how` (`left` or `inner`), `validate` (`many_to_one`, `one_to_one`, or `one_to_many`), and `allow_row_expansion`.

Actual key multiplicities are calculated before joining. Many-to-one and one-to-one reject right fan-out; one-to-one and one-to-many reject duplicated left keys. Any right fan-out also requires explicit `allow_row_expansion: true`. Canonical non-key column collisions fail rather than being silently suffixed. `join-report.json` stores keys, validation, unmatched-left rows, maximum key counts, rows after join, and expansion authorization. Each joined record retains all original source/row references.

## Cleaning rules

`cleaning.required_fields` checks canonical schema even for a zero-row query. Rules execute in this order:

1. `unit_conversions`: match `from_unit` to the imported data dictionary, multiply non-missing values by a nonzero declared `factor`, and retain before/after values. A missing or conflicting dictionary unit fails.
2. Numeric typing: parse declared numeric columns. Missing tokens remain missing. Other invalid values fail unless `invalid_numeric: "to_missing"` is explicitly set.
3. `filters`: explicit `eq`, `ne`, `in`, `gte`, `lte`, `gt`, or `lt` sample-inclusion rules. Comparisons read the cleaned canonical `values.<column>` after unit conversion and numeric typing; numeric thresholds are therefore expressed in the post-conversion unit, while `source_fields` retains the original source-column binding. Ordered operators require a declared numeric column and a finite numeric threshold. Numeric `eq`/`ne`/`in` thresholds are numeric as well, and `in` always requires a JSON array. A missing value in a declared numeric column satisfies none of these numeric filters, including `ne`; categorical `eq`/`ne` use exact cleaned-value equality/inequality. Unknown operators, absent columns, invalid threshold types, and unit conflicts fail explicitly. Each filter change record reports its operator, threshold/unit, eligible-row counts before/after, and newly excluded rows; `summary.row_counts` preserves the full cleaning sequence through the analysis denominator.
4. `duplicates`: default `error`; `keep_all`, `exclude_exact` (no keys), or `exclude_duplicate_keys` (with keys) must be chosen deliberately. The first source-order record is retained by exclusion rules and the duplicate's target is recorded.
5. `exclude_if_missing`: explicit column-level exclusions. Otherwise missing rows remain available for analyses with per-analysis complete cases.
6. `range_checks`: declared numeric domain bounds with `flag`, `exclude`, or `error`.
7. `outlier_flags`: 1.5×IQR flags only. No statistical-outlier rule deletes rows.

`cleaned.jsonl` retains both `raw_values` and current `values`, source references, inclusion state, exclusion reasons, and flags. `ledger.jsonl` binds each rule/action to original records. Published `cleaned.csv` and `cleaning-ledger.csv` are generated from these files, not a second cleaning implementation.

## Statistical definitions

All analyses report cleaning exclusions, missing values in their own columns, actual $n$, and the record IDs contributing numeric values. Available kinds:

- `descriptive`: `columns`, optional one-column `group_by`; n, mean, sample SD, median, min/max, Q1/Q3, SE, and a two-sided Student-t 95% mean interval when $n\geq2$. An SD/interval is explicitly undefined for smaller samples. An intentionally empty schema-valid source yields n=0 and null summaries rather than a missing-column error.
- `group_comparison`: `outcome`, `group`, `design`, and `test`. Independent Welch requires at least two observations per group and reports group descriptions, Welch t/df/p, first-group-minus-second mean difference and 95% CI. Mann–Whitney requires nonempty groups and reports U/p and rank-biserial correlation, but no unimplemented CI. ANOVA requires positive residual df; Kruskal–Wallis requires nonempty groups. A single one-observation or zero-variance group is allowed when the requested omnibus statistic remains finite and defined. ANOVA reports eta squared; Kruskal–Wallis reports epsilon squared. Omnibus effect intervals are marked not implemented. Shapiro diagnostics are reported only when estimable and do not trigger an automatic test switch.
- `correlation`: `x`, `y`, `method`, optional `design` (default `independent`); complete pairs, Pearson r or Spearman rho and p. Pearson uses a Fisher-z 95% interval when $n\geq4$ and $|r|<1$. A Spearman interval is not fabricated. A non-independent `design` returns `unsupported` with the complete-pair count and no p-value or interval.
- `linear_regression`: numeric `outcome` and `predictors`; complete-case OLS with intercept, rank check, coefficients, SE/t/p, coefficient 95% intervals, residual df, R²/adjusted R², design rank and condition number. Design-relevant diagnostics add Breusch–Pagan LM/df/p for heteroskedasticity, leverage and Cook's-distance flags with stable record IDs, and Durbin–Watson in record order. Thresholds are leverage $2p/n$ and Cook's $D>4/n$; screening never deletes a row or changes the fit. A BP flag does not auto-select a model or substitute robust SE. Independence remains an explicit limitation: no statistic proves it, and conventional OLS SE/CI require independent, homoskedastic errors. Categorical predictors require an explicit prior encoding rather than hidden one-hot decisions. Rank deficiency and zero residual variance are unsupported.

For `group_comparison`, `correlation`, and `linear_regression`, `design: "paired"`, `"repeated"`, or `"clustered"` is intentionally not analysed as independent data. Unsupported inference retains descriptive evidence where available and sets a limitation; it is not a successful p-value calculation.

## Figures

- `histogram`: `column`, optional `bins`; exact retained numeric values and missing count.
- `box`: categorical `x`, numeric `y`; quartile box, 1.5×IQR whiskers, mean marker, and individual observations.
- `scatter`: numeric `x`, `y`; one point per complete retained pair, no hidden aggregation.
- `bar`: categorical `x`, numeric `y`; group means and declared `ci95`, `sd`, `sem`, or `none` error. CI error bars use the same descriptive function as the statistics.

The figure metadata binds source cleaned-table SHA-256, plot-data SHA-256, image/vector hashes, units, caption, and record count. Plot-data rows contain record IDs for raw-point plots or contributing record IDs for aggregated bars. A failed local figure is labelled and does not delete analysis outputs.

## Dynamic output projection

The engine accepts an output contract as a JSON Schema-like object with `properties`/`required`, a direct field dictionary, a list of field names/specifications, or a `fields` variant. Every contract field is projected. `case_id` is added only when required by Harbor and absent from the contract; no other extra top-level key is allowed. Projection and validation recurse into nested object `properties` and `required` and array `items`; a top-level object field keeps its own JSON-Schema `required` list instead of having it replaced by the top-level requirement flag. With `additionalProperties: false`, only declared nested keys are emitted and injected extras are rejected by audit. A resolved null is accepted when `type` includes `null` or `nullable: true`; an unresolved required path or a disallowed null remains an error. A key named in `required` but absent from `properties` is still required: at top level it is projected as null and left unresolved (blocking `success`), and inside a nested object it fails audit as `required field is empty`.

Automatic aliases include `status`, `sources`, `uncertainty`, `change_records`, `cleaning_summary`, `statistical_results`, `figures`, `queries`, `artifacts`, `quality`, and `report`. Contract `type: array` converts a canonical keyed object to its value list. An unmapped optional field remains null without blocking success; an unresolved required field prevents success. Explicit mapping is preferable for organizer-specific names:

```json
"output_mapping": {
  "primary_difference": {"path": "analyses.primary.effect_size.mean_difference"},
  "review_notes": {"path": "task_responses.review_notes.value"}
}
```

For a narrative response, declare `task_responses` with a literal nonnumeric `value` and `analysis_ids` and/or `source_refs`. For a numeric response, use `value_path`, for example `analyses.primary.statistic`. Literal numeric responses and literal output mappings are rejected. This prevents a late Agent edit from becoming a second source of numeric truth.

## Fail-closed and recovery rules

Discovery ignores input-tree `output`/`work` directories and stale `result.json`, `run-manifest.json`, and `audit.json`. All other actual inputs are hashed. Discovery rewrites `plan.draft.json` from current source availability only while that file still declares `draft: true` and `scientific_design.status: needs_confirmation`; a drafted formal plan is never overwritten. A stage fingerprint includes the stage name, current input/plan/code basis, and dependency fingerprints/output hashes. Reuse requires matching run revision, dependencies, status, and every cached output hash. A missing/corrupt cache or an upstream rebuild invalidates all downstream stages.

After each stage, the engine publishes the current canonical projection and deterministic preliminary report. On hard failure, the manifest records category/stage and the last valid upstream results remain usable. Any existing HTML export is refreshed from the current partial/failed Markdown so it cannot retain an old success status. Later stale stages are excluded. Resume repeats validation and final audit; it never copies an old success solely because `result.json` exists.
