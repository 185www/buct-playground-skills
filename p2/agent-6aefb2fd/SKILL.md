---
name: lineage-scientific-data-analysis
description: Use when /input/case.json and task.md request multistep tabular, spreadsheet, JSON-record, or read-only SQLite scientific data cleaning, statistics, figures, and a reproducible report with a dynamic output_contract. Do not use for PDF-only extraction, literature writing, or tasks with no tabular/database analysis.
---

# Lineage scientific data analysis

## Required operating sequence

Treat `/input/case.json`, `/input/task.md`, the discovered files, and their data dictionaries as the only case facts. Never infer content or expected answers from a dataset name. Work in `/app/work`; publish actual deliverables in `/app/output`. Do not manually write or patch computed values in `result.json`, `analysis-results.*`, figure metadata, or `report.md`.

Set `S=/skills/weekly-skill` and use the real CLI below. The usual Agent budget is four computational calls plus focused plan authoring: discover once, run once, audit once, and resume only when needed.

### 1. Discover and initialize

```bash
python3 "$S/scripts/workflow.py" discover \
  --input /input --work /app/work --output /app/output
```

Read `/app/work/discovery.json`, not whole tables. It contains actual input hashes, bounded samples, inferred columns, SQLite schemas, ignored stale output paths, the exact `case_id`, and all `output_contract` fields. Discovery already writes an honest `in_progress` result and preliminary report; an empty shell is not success.

### 2. Bind the task to a plan

Write `/app/work/plan.json` following `schemas/plan.schema.json` and `references/method.md`. Before running, establish:

- every `source_id`, actual relative path, format, field alignment, type, unit, meaning, primary/candidate key, and row bound;
- join keys, cardinality, match expectations, and whether any row expansion is intended;
- explicit missing, duplicate, domain-range, unit-conversion, sample-inclusion, and outlier-flag rules;
- the question, outcome, design, grouping unit, statistical method, and required figures;
- a mapping for every organizer-specific contract field that has no automatic canonical mapping.

The plan's `case_id` must exactly match the discovered case. Use only discovered source paths. Do not use `output/`, `work/`, or stale `result.json` files in the input tree as data. Numeric task responses must use `value_path` into computed analyses; literal numeric answers and literal `output_mapping` values are rejected.

### 3. Execute the five-stage chain

```bash
python3 "$S/scripts/workflow.py" run \
  --input /input --work /app/work --output /app/output \
  --plan /app/work/plan.json --deadline-seconds 780
```

The same command performs **import → clean → analyze → visualize → report**. After every valid stage it updates the canonical result, closed `result.json`, and current report. Core artifacts therefore exist before optional exports. A first successful run normally needs no separate stage calls.

### 4. Audit and, if needed, resume

```bash
python3 "$S/scripts/workflow.py" audit \
  --input /input --work /app/work --output /app/output \
  --plan /app/work/plan.json
```

Audit rechecks current input hashes, every stage output hash, the exact canonical projection, closed keys, required-field types, analysis JSON/CSV, figure files and plotting-data hashes, and deterministic report rendering. It can reject a manually changed number even when the JSON remains syntactically valid.

After a diagnosed plan or environment correction, use:

```bash
python3 "$S/scripts/workflow.py" resume \
  --input /input --work /app/work --output /app/output \
  --plan /app/work/plan.json --deadline-seconds 780
```

To force one stage and all downstream stages to rebuild, add `--invalidate clean` (or another stage name). Do not delete the manifest or copy an old success over a failed/partial run.

## Non-negotiable analysis semantics

### Import and joins

CSV/TSV, XLSX/XLS, JSON records, and SQLite are supported within documented limits. Inspect schema and units before statistics. SQLite accepts only a single `SELECT`/`WITH`; the engine opens the database with `mode=ro`, applies `PRAGMA query_only=ON`, wraps the query with an outer row limit, and records original/executed SQL and database hash. An empty required source fails; `allow_empty: true` is required for an intentionally empty legal result.

Joins default to left/many-to-one. Validate actual key counts. Unexpected right-side fan-out fails before row multiplication. A legal one-to-many join needs both `validate: "one_to_many"` and `allow_row_expansion: true`; match/unmatched counts and post-join rows remain in the join report.

### Cleaning and lineage

Missing values remain missing unless a rule explicitly excludes them. Never convert missing to zero or impute a mean by default. Invalid numeric text fails unless `invalid_numeric: "to_missing"` is explicitly chosen. Exact/key duplicates default to an error; choose an explicit keep/exclude action only after examining their meaning. IQR outliers are flagged and retained, never automatically deleted. Domain-range exclusions require declared bounds.

Filters run after unit conversion and numeric typing and before duplicate handling. Their thresholds use the cleaned canonical field's post-conversion unit; the change record binds that field back to its source columns and reports eligible rows before/after. Ordered comparisons require a declared numeric column and finite numeric threshold. Missing numeric values do not satisfy `eq`, `ne`, `in`, `gte`, `lte`, `gt`, or `lt`; categorical `eq`/`ne` use exact cleaned-value equality/inequality. Unknown operators, absent columns, nonnumeric thresholds, and conversion conflicts fail explicitly rather than passing all rows. `cleaning_summary.row_counts` records each step through the analysis denominator.

Every converted, excluded, or flagged row has a stable `record_id`, original source/row references, before/after values, rule ID, action, and reason in `cleaning-ledger.csv`. Analyses use only retained rows and separately report missing and excluded counts.

### Statistics

Choose methods from the actual task and design; do not run every available test. Supported deterministic analyses are descriptive statistics, independent two-group Welch or Mann–Whitney comparison, one-way ANOVA or Kruskal–Wallis comparison, Pearson/Spearman correlation, and full-rank numeric OLS with intercept. SD uses $n-1$. Mean intervals use a two-sided Student-t interval. Welch reports the mean difference and its 95% interval; correlation and OLS report defined intervals as documented in `references/method.md`.

When a requested statistic is undefined—for example Welch with fewer than two observations per group or zero pooled standard error, rank-deficient OLS, an unsupported paired/repeated design, or an undefined interval—produce `unsupported`/descriptive-only results with a reason. Nonempty small groups and a single zero-variance group do not by themselves block an otherwise defined ANOVA, Kruskal–Wallis, or Mann–Whitney result; non-finite omnibus statistics remain unsupported. Do not force a p-value, invent an interval, or silently switch to another estimand. Preserve descriptive results and downgrade the run to `partial` where required inference cannot be supported.

### Figures and report

Figures read only the current validated cleaned analysis table. Each completed figure has an actual PNG, editable SVG, exact `.plot-data.csv`, source-table hash, units, grouping/aggregation, error definition, sample size, and generated caption. `bar` supports `ci95`, `sd`, `sem`, or `none`; do not substitute one error meaning for another. A local figure failure does not erase statistics.

The report and all contract fields are rendered from one canonical result. If the case requests DOCX/PPTX, list it under `report.formats`; the engine attempts an editable conversion and real PDF plus first-page PNG preview using LibreOffice and `pdftoppm`. Missing tools or failed conversion/rendering produce an honest `partial`, not a fabricated Office file or preview. Runtime binaries stay in `/app/output`, never in the text Skill package.

## Contract, status, and recovery

`result.json` contains exactly the fields projected from the actual `output_contract`, plus the Harbor-mandated `case_id` when it was not already listed. Known aliases map automatically; organizer-specific fields need an explicit canonical path. Unknown fields remain unresolved and prevent `success`. Do not add arbitrary keys to make a partial result look complete.

- `success`: all five stages complete, no unresolved required fields or analysis/export limitations, and final audit passes.
- `partial`: valid upstream artifacts exist, but a later stage, requested inference, figure, optional export, or required contract field is incomplete. The limitation is explicit.
- `failed`: no usable imported source chain exists or input/task contracts cannot be read.
- exit `2`: stage/input/tool/permission/budget failure; exit `3`: final semantic/contract audit failure.

Each manifest stage binds run ID, revision, code/plan/input hashes, dependency fingerprints, output hashes, attempts, timestamps, and error category. Reuse requires an exact match and valid cached bytes. Any input, plan, code, or dependency change advances/invalidate the chain. A rebuilt or corrupted-cache stage forces all downstream stages to rebuild even if deterministic bytes happen to match. Recovery still runs the final audit.

Error categories distinguish `input_unreadable`, `required_field_missing`, `data_issue`, `unit_conflict`, `query_failure`, `task_unsupported`, `task_contract_failure`, `run_conflict`, `cache_invalid`, `tool_failure`, `permission_failure`, and `time_budget_exhausted`. Retry at most once after a concrete correction; repeated deterministic failures require diagnosis, not loops.

## Budget and dependencies

Use the 780-second engine deadline to reserve roughly 120 seconds of the 900-second case budget for inspection and recovery. Keep source row bounds finite (default/max 100000), inspect profiles rather than repeatedly transferring tables, and avoid repeated full-report reviews. The default deadline and stage checkpoints bound runtime; SQLite uses a 5-second connection timeout and deadline progress callback; Office subprocesses have 60-second timeouts.

Required runtime packages are Python 3, NumPy, pandas, Matplotlib, and SciPy; openpyxl is needed for XLSX and xlrd for legacy XLS. LibreOffice and `pdftoppm` are optional Office-preview dependencies. Versions and degradation behavior are in `references/interface.md`. Do not assume network installation during evaluation.

A fully labelled synthetic example and its expected independently checkable invariants are in `references/example.md` and `examples/minimal-synthetic/`; they are not official cases or prepared answers.
