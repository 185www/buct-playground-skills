# Method and evidence rules

## 1. Independent completeness checklist

Read the requested scope before applying this baseline. Mark a category not applicable only with a task-specific reason; otherwise a missing category remains visible in the audit. A documented gap counts as coverage of that category because it records why a factual value cannot be supplied.

For a narrowly scoped task, record explicit exclusions in `/app/work/coverage.json` instead of adding irrelevant prose. Group names are fixed by the baseline:

```json
{
  "steps": {"status": "not_applicable", "reason": "The task requests only a parameter-source table."},
  "experimental_settings": {"status": "not_applicable", "reason": "Outside the requested parameter-table scope."},
  "parameters": {"status": "not_applicable", "reason": "Use only when another task-specific reason excludes parameters."},
  "datasets_splits": {"status": "not_applicable", "reason": "Outside the requested scope."},
  "controls_comparisons": {"status": "not_applicable", "reason": "No comparison was requested."},
  "reproducibility_limitations": {"status": "not_applicable", "reason": "Use only when genuinely outside the task."}
}
```

Include only groups that need an override; do not mark a group not applicable merely to silence an audit warning. These warnings are scope prompts, not proof that every case needs all six sections.

| Category | Items to seek independently | Scope that must stay attached |
| --- | --- | --- |
| Steps | Ordered operations, inputs, outputs, preprocessing, decisions, quality controls | Procedure/version, specimen or model, execution order |
| Experimental settings | Training/validation/test protocol, hardware, software and dependency versions, environment, seeds, repetitions | Run, phase, model, device, deterministic setting |
| Parameters | Name, exact value, unit, role/object, effective/default/override status | Config/code/log location, run, model, optimizer, phase |
| Datasets and splits | Name, version/accession, size, inclusion/exclusion, preprocessing, split ratio/count, randomization, subset use | Dataset release, split, fold, seed, task |
| Controls/comparisons | Baseline identity/version, controlled factors, equal/unequal budgets, metrics, aggregation, uncertainty/statistical tests | Compared systems, data split, budget, metric definition |
| Reproducibility/limitations | Code revision, environment, data access, exact commands, expected outputs, failure conditions and applicability | Executed versus reported/derived, operating regime, failure scenario |

Add task-specific items from `case.json` and `task.md`. The output-contract field list is an independent denominator; a nonempty manuscript does not prove field coverage. The helper takes fields from `properties`, `fields`, simple mappings, and schema `required` entries (including required-only contracts); preserve their expected types and supply unknown values through the normal drafting/`result_extra.json` workflow rather than inventing content. In a `fields` list, entries are value-required by default; an object entry with `required: false` or `optional: true` is optional. Common aliases (`manuscript_markdown`, `manuscript_md`, `editable_manuscript`, `fact_source_map`, `control_comparisons`, and `reproducibility_checklist`) map to their canonical artifacts. This naming convenience does not infer the semantics of an unfamiliar task-specific field.

## 2. Source and scope discipline

Read actual file content. Paper prose supports what the authors report; a config supports a configured value; an execution log supports an observed logged value; source code supports implemented behavior or defaults. None alone proves an unrecorded effective run value. Author notes can supply author-confirmed facts when explicitly identified.

Keep `train`, `validation`, and `test` separate. Likewise separate baseline from proposed method, model variants, datasets, folds, runs, specimens/batches, instruments, figure panels, and units. A value is not transferable between scopes without explicit evidence. Do not resolve a conflict by source prestige or fluency: record the competing claims and, if the materials explain an override, record that relationship with its own evidence.

After identifying a task-relevant material in `source_catalog.json`, use `candidates --source <source_id> --output <distinct.jsonl>` to avoid rescanning unrelated files. Unknown material IDs fail cleanly. Candidate output is replaced on each invocation; filtered candidates remain unverified until their original context and scope are checked.

Use the shortest sufficient contiguous quote that contains the relevant subject, operation/value, qualifiers, and unit. For a table, include row and column identity; render the original when text order is ambiguous. DOCX extraction writes one line per row with generated `Table N Row M` and `Cell K` annotations; use these labels to prevent cross-row binding, but do not present the annotations as words from the source. Merged/nested cells and visually encoded meaning still require inspection of the original. For a multi-line command or nested configuration, a contiguous block may be necessary. Page/line locators and quotations serve different roles and both are required. Use the first extracted line of the quote as its locator (`L<n>` or `P<page>:L<n>`); the audit checks that location rather than accepting a quote found elsewhere in the same file.

## 3. Ledger formats

All ledger files are UTF-8 JSON Lines with one object per line. Do not use comments or trailing commas.

### `facts.jsonl`

Required fields:

```json
{
  "fact_id": "F001",
  "category": "parameter",
  "name": "short canonical name",
  "statement": "complete scoped factual statement",
  "value": "scalar, array, object, or null when not applicable",
  "unit": "source unit or null",
  "scope": {"phase": "train", "model": "source name", "run": "source identifier"},
  "source_id": "S001",
  "locator": "L12 or P3:L42",
  "quote": "shortest sufficient verbatim source excerpt",
  "target": "exact substring of chapter.md using this fact",
  "status": "reported"
}
```

Use categories `step`, `setting`, `parameter`, `dataset`, `control`, `reproducibility`, or `limitation`. Additional task-specific categories are allowed. `scope` may contain only relevant keys; omit unknown keys rather than guessing. `target` must be an exact, distinctive chapter substring. Several facts may share a target when one sentence legitimately combines them.

For a parameter, preserve the exact name, value, unit, object/phase, run and whether the source establishes a default, configured value, override or logged observation. For a split, use separate facts when train/validation/test sizes, ratios, randomization or subset uses come from different locations; a total count is not a substitute for split membership. For a control/result, attach system and version, evaluation split, metric and budget to their actual evidence. Use separate facts for each system's result and for any evidence that budgets or preprocessing were actually matched. If repetition count, aggregation, variance or statistical testing is absent, record that specific gap rather than converting a single score into a robust ranking.

`status` is normally `reported`. Use `author_confirmed` only for explicit author/user confirmation and `inferred` only for a clearly labeled inference with supporting evidence. Conflicts and missing values belong primarily in `gaps.jsonl`; competing reported values may each remain in `facts.jsonl` with their own scope and source.

### `gaps.jsonl`

```json
{
  "gap_id": "G001",
  "category": "reproducibility",
  "kind": "missing | conflict | unreadable | tool_failure | author_confirmation",
  "source_id": "S001 or null for a cross-source/global gap",
  "description": "what is absent, contradictory, or unreadable",
  "affected_claims": ["F001"],
  "competing_sources": [{"source_id": "S001", "locator": "L12", "value": "verbatim value"}],
  "reproduction_impact": "specific step or comparison that cannot be repeated/decided",
  "needed_from_author": "one targeted, answerable question",
  "severity": "blocking | material | minor",
  "status": "open"
}
```

Do not write generic limitations. Name the operating regime or failure scenario, such as an unknown split seed preventing exact reconstruction, rather than “results may vary”. `source_id` is optional for manually written gaps. An `unreadable`/`tool_failure` gap with a source ID acknowledges that source's automatic extraction gap; an unrelated `missing` or `conflict` note does not. Finalization also promotes each otherwise unaddressed exact-scope value conflict to an `AUTO-CONFLICT-*` row with all competing fact IDs, values, sources, and locators.

### `changes.jsonl`

```json
{
  "change_id": "C001",
  "before": "exact original text or null for insertion",
  "after": "revised text",
  "reason": "source alignment, completeness, format, or requested language change",
  "fact_ids": ["F001"]
}
```

For deletions, explain the evidence or task reason. For translations, preserve numbers, negation, qualifiers, panel labels, and statistical meaning; record terminology decisions when consequential.

### `result_extra.json`

Use a JSON object for task-specific output-contract fields not represented by the chapter, facts, gaps, changes, artifacts, or verification. Preserve the contract's expected types. This file is also the route for structured question-answer fields. It must not override the real `case_id`. Canonical fields absent from the contract are protected from replacement; a contract-declared field may be supplied here when its required structure differs from the canonical projection. With `additionalProperties: false`, undeclared extras are schema errors and are not valid deliverables.

### `verification.json`

When applicable, use an object with `status` (`executed`, `partial`, `not_executable`, or `planned`), `code_files`, `commands`, `data_sources`, `numerical_comparisons`, `figure_comparisons`, and `limitations`. Only use `executed` for commands that actually ran in the case environment; record failures and unexecuted commands explicitly.

## 4. Writing rules

Follow the requested language and venue. For Chinese academic prose, use formal impersonal wording such as `本文` or `本研究`, full-width punctuation, and established Latin abbreviations defined on first use. For English, follow the target venue's tense and voice conventions without changing claim strength.

A reproducible procedure identifies inputs, operations, outputs, and decision criteria. Avoid compressing several operations into a vague sentence. Do not turn correlation into causation, non-significance into equivalence, or a proposed explanation into an observed mechanism. Preserve source qualifiers and unfavorable results. Do not add citations, DOI values, software versions, parameter values, dataset versions, commands, or outcomes from memory.

The main chapter should read as a scholarly artifact rather than a ledger. For a full Methods/Experiments request, a concise but complete normal path is:

1. **Methods:** ordered procedure stages with inputs, operations, outputs and decision criteria; effective settings and their run/phase/model scope; quality controls where reported.
2. **Data and experimental design:** dataset/version and preprocessing, separate train/validation/test sizes or ratios and uses, split randomization, baseline/proposed identities and versions, controlled factors and budgets.
3. **Evaluation and results where requested:** evaluation split, metric definitions/directions, repetitions, aggregation/statistical treatment, and actual compared values. Do not substitute “better” for the numbers or infer significance from two point estimates.
4. **Reproducibility and boundaries:** environment/versions, seeds, access route and exact commands, explicitly separating reported/planned/executed operations; concrete failure scenarios and unresolved conditions next to the affected procedure or comparison.

Use informative headings, coherent paragraphs and purposeful tables. Do not return only an outline, evidence table, list of gaps or generic headings when a complete chapter was requested. A disclosed source gap can coexist with an otherwise complete-in-scope chapter: state its concrete consequence without inventing the missing value. For a narrow rewrite/table/translation request, preserve the requested scope rather than forcing all four parts into the answer.

The separate evidence mapping carries exact sources and target text. When the task explicitly requests inline citations or evidence markers, follow that requirement instead.

## 5. Verification and figure comparison

Use original numerical data when supplied. Record extraction or conversion rules, including unit conversions and axis transforms, in case-specific code. Distinguish digitized values from original tabulated values and state the digitization source/panel. Never infer unreadable values from a desired curve.

A comparison should identify the original file/page/panel, generated file, corresponding variables and conditions, numerical metric where computable, and unresolved visual or data limitations. Matching appearance alone is insufficient; a numerical mismatch is not hidden by a similar image. If a computation cannot run, provide the exact failure and partial artifacts rather than a fabricated run log or numerical result.

## 6. Audit interpretation and budget

The helper checks structure and selected provenance relations. Exact fact identity, statement, source, quote, locator, target, and scope-object failures are duplicated in `blocking_warnings` and prevent `complete` from being claimed; the artifacts are still saved as `partial`. A required field that remains `null` or an empty-string placeholder without an explicit nullable type is reported in `unresolved_required_fields` and likewise prevents `complete`. Optional properties, explicitly nullable fields, and legitimate empty arrays/objects are not rejected by this rule; supply a real task-specific value through drafting or `result_extra.json` instead of renaming the field to evade the check. Numeric-token warnings can have legitimate explanations (for example, a unit conversion), and disclosed conflicts or scope-dependent coverage prompts do not automatically block completion; inspect and explain rather than editing evidence to silence a warning. Conversely, a value appearing somewhere in a source does not establish the correct row, column, phase, or model.

Save a substantive partial manuscript before optional figure work, exhaustive candidate mining or extensive polishing; the ledger must not consume the budget needed for the requested chapter. Prefer targeted searches, short source windows and source-filtered candidate extraction. Avoid repeated full manuscript rewrites, whole-table expansion, and repair loops triggered only by low-value warnings. Local tests and audits do not predict platform scores.
