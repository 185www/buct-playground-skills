---
name: lineage-scientific-data-analysis
description: "Use when /input/case.json and /input/task.md require multistep tabular, spreadsheet, JSON-record, or read-only SQLite scientific data work: explicit cleaning and lineage, statistics, figures, and a reproducible report projected into a dynamic output_contract. Do not use for PDF-only extraction, literature writing, or cases with no tabular/database data."
---

# Lineage scientific data analysis

## Start here

Goal: turn the actual `/input` records into reviewable deliverables in `/app/output` (closed `result.json`, cleaning ledger, analyses, figures, report) where every number is computed by `scripts/workflow.py` from one canonical lineage.

Hard constraints:

1. Treat `/input/case.json`, `/input/task.md`, the discovered files, and their data dictionaries as the only case facts. Never infer content, units, or expected answers from a dataset name, label, or stale output file.
2. Work in `/app/work`; publish actual deliverables in `/app/output`. Never hand-write or patch computed values in `result.json`, `analysis-results.*`, figure metadata, or `report.md`.
3. Discover first, then write a formal `plan.json`. `/app/work/plan.draft.json` is an unconfirmed skeleton; `run`/`resume` deliberately reject it.
4. A failed source is not an empty table. Keep its explicit failure; other usable sources may continue and the run stays an honest `partial`.
5. Unsupported inference (paired/repeated/clustered design, too-small n, zero variance, rank deficiency) must be reported as `unsupported`, never forced into a p-value or interval.

Shortest path — one call saves an honest early result, then plan → run → audit:

```bash
S=/skills/weekly-skill
python3 "$S/scripts/workflow.py" discover --input /input --work /app/work --output /app/output
# read /app/work/discovery.json and /app/work/plan.draft.json, then save /app/work/plan.json
python3 "$S/scripts/workflow.py" run --input /input --work /app/work --output /app/output \
  --plan /app/work/plan.json --deadline-seconds 780
python3 "$S/scripts/workflow.py" audit --input /input --work /app/work --output /app/output \
  --plan /app/work/plan.json
```

The usual Agent budget is four computational calls plus focused plan authoring: discover once, run once, audit once, and resume only after a concrete correction. Authoritative CLI options, outputs, dependencies, degradation, statuses and error categories are in `references/interface.md`; full statistical, cleaning and contract definitions are in `references/method.md`.

## Workflow

### 1. Discover and initialize

- Do: run `discover` (first command above).
- Read `/app/work/discovery.json`, not whole tables. It contains actual input hashes, bounded samples, inferred columns, SQLite schemas, ignored stale output paths, the exact `case_id`, all `output_contract` fields, and per-source `available`/`failed` status plus errors.
- Pass: exit 0 and `available_sources` is non-empty, or every recognized tabular source is explicitly listed in `failed_sources`.
- Fail: a malformed or dependency-blocked source is recorded as `failed`; its explicit error stays in `errors`, `source_status`, the result profile and report. Continue only with available sources and expect `partial`. If all recognized sources fail, the early result is `failed`; stop and report the actual errors instead of inventing a source.

Discovery also writes an honest `in_progress` (or `failed`) `result.json`, a preliminary `report.md`, and `/app/work/plan.draft.json` with actual available paths and hashes bound in discovery. While the draft file still declares `draft: true` and `scientific_design.status: needs_confirmation`, each discovery refreshes it from current source availability; copy it to `/app/work/plan.json` before editing. The draft has no scientific design, so `run`/`resume` reject it. A formal plan derived from it must set `draft: false` and `scientific_design.status: confirmed` only after task, estimands, sampling units, cleaning and outputs have actually been reviewed.

### 2. Bind the task to a plan

- Read `schemas/plan.schema.json`, `references/method.md`, and `/app/work/discovery.json`.
- Do: write `/app/work/plan.json`. Establish every `source_id`, actual relative path, format, field alignment, type, unit, meaning, primary/candidate key and row bound; join keys, cardinality, match expectations and intended row expansion; explicit missing, duplicate, domain-range, unit-conversion, sample-inclusion and outlier-flag rules; the question, outcome, design, grouping unit, statistical method and required figures; and a mapping for every organizer-specific contract field that has no automatic canonical mapping.
- Sampling unit: treat each retained row as one independent sampling unit only when that is actually true. If observations are paired, repeated, clustered, or otherwise not independent, set the analysis `design` explicitly; the engine reports `unsupported` rather than silently analysing them as independent.
- Pass: `case_id` exactly matches the discovered case; only discovered source paths are used; numeric task responses use `value_path` into computed analyses; every required contract field resolves through an alias or `output_mapping`.
- Fail: `run` exits 2 with `task_contract_failure` for draft/unconfirmed plans, unknown mapping keys, literal numeric answers/mappings, unknown sources, or multiple SQL statements. Correct the plan; do not bypass validation. Do not use `output/`, `work/`, or stale `result.json` files in the input tree as data.

### 3. Execute the five-stage chain

- Do: run `run` with `--plan /app/work/plan.json --deadline-seconds 780`.
- What happens: the same command performs **import → clean → analyze → visualize → report**. After every valid stage it updates the canonical result, closed `result.json`, and current report, so core artifacts exist before optional exports. A first successful run normally needs no separate stage calls.
- Read: `/app/output/result.json` and `/app/work/run-manifest.json` (stage status, attempts, error category).
- Pass: exit 0 with status `success` or `partial`; or exit 3 only when the final semantic audit reported a real problem.
- Fail: exit 2 means a stage/input/tool/permission/budget failure. Read the manifest stage `error` (category and message), make one concrete correction, then `resume`. Do not delete the manifest or copy an old success over a failed/partial run.

### 4. Audit

- Do: run `audit` (third command above).
- Read `/app/output/audit.json` (`valid`, `problems`, `checks`).
- What it rechecks: current input hashes, every stage output hash, the exact canonical projection, closed keys, required-field types (recursively), analysis JSON/CSV, figure files and plotting-data hashes, and deterministic report rendering.
- Pass: exit 0 and `valid: true`.
- Fail: exit 3 means a semantic/contract mismatch (for example a manually changed number, missing nested required key, or extra closed key). Fix the underlying plan/data cause and recompute with `resume --invalidate <stage>`; never patch `result.json` to satisfy the audit.

### 5. Recover or extend

- Do: `resume` uses the same only-if-valid engine. Add `--invalidate clean` (or another stage name) to force that stage and every downstream stage to rebuild.
- Pass: a no-change resume reuses valid stages; any input, plan, code or dependency change advances/invalidates the chain; a missing/corrupt cached artifact rebuilds its stage and all downstream stages, even if deterministic bytes would match.
- Fail: recovery still runs the final audit and never copies an old success solely because `result.json` exists.

## Failure recovery

| Symptom | Cause | Action |
|---|---|---|
| `discover` exit 2, or `available_sources` empty | input directory unreadable, or no recognized tabular source | Read actual `case.json`/`task.md` and file formats; report `task_contract_failure`/`failed` honestly; do not invent a table |
| Legacy `.xls` source `failed` with missing `xlrd`, while CSV/SQLite is `available` | runtime dependency absent | Plan only from available sources; expect `partial` with the real `xlrd` error in `errors`/`source_status`; never fabricate rows |
| Malformed/undecodable CSV, bad JSON source, unreadable SQLite | broken source content | Keep that source `failed`; other sources continue; surface its error in result and report |
| `run` exit 2: `plan.draft.json is not executable` or `Scientific design remains unconfirmed` | draft used, or `scientific_design.status != confirmed` | Review task and data, then save formal `plan.json` with `draft: false` and `status: confirmed` |
| `run` exit 2: `required_field_missing`, `unit_conflict`, `data_issue` | wrong column mapping, missing/conflicting unit, invalid numeric text, duplicate default, join fan-out | Inspect manifest stage error and discovery profiles; fix the explicit plan rule; then `resume` |
| `run`/audit exit 3: unresolved contract field, type mismatch, `required field is empty`, `additional property is closed` | closed contract not satisfied, disallowed null, required key absent (including nested required), or manual edit | Make the canonical value resolve through a declared path/type; recompute; do not write values into `result.json` |
| Analysis status `unsupported` (paired/repeated/clustered, small n, zero variance, rank deficiency) | non-independent design or statistic undefined | Keep descriptive evidence and the limitation; use an independent design only if truly independent; never force a p-value/interval |
| Requested DOCX/PPTX/PDF preview missing | LibreOffice/`pdftoppm` unavailable or conversion failed | Deliver `partial` with the export issue; core statistics and Markdown report remain; no placeholder files |
| One figure failed | local plotting failure | Keep analyses; record the failed figure and issue; do not invent an image |
| `time_budget_exhausted` or deadline exit 2 | 780-second engine deadline reached | Inspect completed stages; use retained upstream artifacts and a focused `resume`; never report empty success |

## Non-negotiable analysis semantics

Full definitions and thresholds are in `references/method.md`; the rules below never get weaker there.

### Import and joins

CSV/TSV, XLSX/XLS, JSON records, and SQLite are supported within documented limits. Inspect schema and units before statistics. SQLite accepts only one `SELECT`/`WITH`; the engine opens the database with `mode=ro`, applies `PRAGMA query_only=ON`, wraps the query with an outer row limit, and records original/executed SQL and database hash. An empty required source fails; `allow_empty: true` is required for an intentionally empty legal result. Joins default to left/many-to-one; validate actual key counts. Unexpected right-side fan-out fails before row multiplication. A legal one-to-many join needs both `validate: "one_to_many"` and `allow_row_expansion: true`; match/unmatched counts and post-join rows remain in the join report.

### Cleaning and lineage

Missing values remain missing unless a rule explicitly excludes them. Never convert missing to zero or impute a mean by default. Invalid numeric text fails unless `invalid_numeric: "to_missing"` is explicitly chosen. Exact/key duplicates default to an error; choose an explicit keep/exclude action only after examining their meaning. IQR outliers are flagged and retained, never automatically deleted. Domain-range exclusions require declared bounds. Filters run after unit conversion and numeric typing and before duplicate handling; thresholds use the cleaned canonical field's post-conversion unit, and the change record binds that field to its source columns with eligible rows before/after. Missing numeric values satisfy no numeric filter, including `ne`; unknown operators, absent columns, nonnumeric thresholds, and conversion conflicts fail explicitly. Every converted, excluded or flagged row has a stable `record_id`, original source/row references, before/after values, rule ID, action and reason in `cleaning-ledger.csv`. Analyses use only retained rows and separately report missing and excluded counts.

### Statistics

Choose methods from the actual task and design; do not run every available test. Supported deterministic analyses are descriptive statistics, independent two-group Welch or Mann–Whitney comparison, one-way ANOVA or Kruskal–Wallis comparison, Pearson/Spearman correlation, and full-rank numeric OLS with intercept. SD uses $n-1$; mean intervals use a two-sided Student-t interval; Welch reports the mean difference and its 95% interval; correlation and OLS report defined intervals as documented in `references/method.md`.

OLS additionally reports only design-relevant diagnostics: Breusch–Pagan heteroskedasticity screening, leverage/Cook's-distance influence screening, and Durbin–Watson in meaningful record order with an explicit independence limitation. These diagnostics do not auto-switch models, substitute robust standard errors, or delete observations. Conventional OLS SE/CI still assume independent, homoskedastic errors. `design: paired`, `repeated`, or `clustered` is unsupported for group comparison, correlation, and linear regression rather than being analysed as independent.

When a requested statistic is undefined—for example Welch with fewer than two observations per group or zero pooled standard error, rank-deficient OLS, a non-independent design, or an undefined interval—produce `unsupported`/descriptive-only results with a reason. Nonempty small groups and a single zero-variance group do not by themselves block an otherwise defined ANOVA, Kruskal–Wallis, or Mann–Whitney result; non-finite omnibus statistics remain unsupported. Do not force a p-value, invent an interval, or silently switch to another estimand. Preserve descriptive results and downgrade the run to `partial` where required inference cannot be supported.

### Figures and report

Figures read only the current validated cleaned analysis table. Each completed figure has an actual PNG, editable SVG, exact `.plot-data.csv`, source-table hash, units, grouping/aggregation, error definition, sample size, and generated caption. `bar` supports `ci95`, `sd`, `sem`, or `none`; do not substitute one error meaning for another. A local figure failure does not erase statistics. The report and all contract fields are rendered from one canonical result. If the case requests DOCX/PPTX, list it under `report.formats`; the engine attempts an editable conversion and real PDF plus first-page PNG preview using LibreOffice and `pdftoppm`. Missing tools or failed conversion/rendering produce an honest `partial`, not a fabricated Office file or preview. Runtime binaries stay in `/app/output`, never in the text Skill package.

## Contract, status, and recovery

`result.json` contains exactly the fields projected from the actual `output_contract`, plus the Harbor-mandated `case_id` when it was not already listed. Known aliases map automatically; organizer-specific fields need an explicit canonical path. Projection and type validation recurse through object `properties`/`required`, array `items`, and closed `additionalProperties: false`; nested unknown keys are not emitted. A required key is enforced even when the contract omits its subschema (the result carries null and remains unresolved; a nested missing required key fails as `required field is empty`), or when the key sits inside a top-level object schema whose own `required` list must be preserved. A resolved null is legal only when `type` includes `null` (or `nullable: true`); a missing required path or disallowed null still blocks success. Unknown fields remain unresolved and prevent `success`. Do not add arbitrary keys to make a partial result look complete.

- `success`: all five stages complete, no unresolved required fields or analysis/export limitations, and final audit passes.
- `partial`: valid upstream artifacts exist, but a later stage, requested inference, figure, optional export, or required contract field is incomplete. The limitation is explicit.
- `failed`: no usable imported source chain exists or input/task contracts cannot be read.
- exit `2`: stage/input/tool/permission/budget failure; exit `3`: final semantic/contract audit failure.

Each manifest stage binds run ID, revision, code/plan/input hashes, dependency fingerprints, output hashes, attempts, timestamps and error category. Reuse requires an exact match and valid cached bytes. Any input, plan, code or dependency change advances/invalidates the chain. A rebuilt or corrupted-cache stage forces all downstream stages to rebuild even if deterministic bytes happen to match. Recovery still runs the final audit. The full error-category table, statuses and exit codes are in `references/interface.md`. Retry at most once after a concrete correction; repeated deterministic failures require diagnosis, not loops.

## Closing checklist

- [ ] `result.json` status is honest: `success` only when all five stages complete, no unresolved required field and no recorded error; otherwise `partial`/`failed` with explicit limits.
- [ ] Every `output_contract` field is present with its declared type, no extra top-level key exists, and `case_id` matches `case.json`.
- [ ] Any discovery `failed_sources` appear in `source_status`, `errors` and the report, and were never imported as empty tables.
- [ ] `cleaning_summary.row_counts`, `cleaning-ledger.csv` and `cleaned.csv` agree; no silent row loss, imputation, or auto-deletion.
- [ ] Each analysis reports actual n/missing/record IDs; unsupported analyses carry a reason and no invented statistic, p-value, or interval.
- [ ] Each completed figure has PNG, editable SVG, `.plot-data.csv`, matching caption/units/error definition, and a hash-bound source table.
- [ ] `audit.json` is `valid: true` (audit exit 0); `report.md` is the deterministic rendering and its numbers match `analysis-results.json`.
- [ ] No hand-edited values; `run-manifest.json` stage hashes and `provenance.json` input hashes match the current files.

Passing these checks does not prove the scientific design is correct: estimand choice, sampling unit/independence, test assumptions and the interpretation of a non-significant result still require your own judgment.

## Do not

- Do not infer data values, units, or expected answers from dataset names, labels, or stale output files.
- Do not hand-write or patch computed numbers in `result.json`, `analysis-results.*`, figure metadata, or `report.md`, and do not use literal numeric task responses or literal `output_mapping`.
- Do not turn a failed or missing source into an empty/zero-row table, impute missing values by default, or automatically delete outliers/flagged rows.
- Do not force p-values/intervals, silently switch estimands or tests, or analyse paired/repeated/clustered data as independent.
- Do not delete the manifest, copy an old success over a failed/partial run, loop on deterministic errors, or install packages/use the network during a case.

## Budget and dependencies

Use the 780-second engine deadline to reserve roughly 120 seconds of the 900-second case budget for inspection and recovery. Keep source row bounds finite (default/max 100000), inspect profiles rather than repeatedly transferring tables, and avoid repeated full-report reviews. Required runtime packages are Python 3, NumPy, pandas, Matplotlib, and SciPy; openpyxl is needed for XLSX and xlrd for legacy XLS. LibreOffice and `pdftoppm` are optional Office-preview dependencies. Versions and degradation behavior are in `references/interface.md`. Do not assume network installation during evaluation.

## Reference map

- `references/interface.md` — authoritative CLI options, outputs, runtime dependency table, degradation policy, statuses/exit codes and error categories.
- `references/method.md` — full import/join, cleaning, statistical, OLS diagnostic, figure and dynamic-contract definitions.
- `references/example.md` and `examples/minimal-synthetic/` — a fully labelled synthetic example with independently checkable invariants; not official cases or prepared answers.
- `schemas/plan.schema.json`, `schemas/manifest.schema.json`, `schemas/canonical-result.schema.json` — machine-readable plan, manifest and canonical result contracts.
