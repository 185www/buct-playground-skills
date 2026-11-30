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

Add task-specific items from `case.json` and `task.md`. The output-contract field list is an independent denominator; a nonempty manuscript does not prove field coverage. The helper takes fields from `properties`, `fields`, simple mappings, and schema `required` entries (including required-only contracts); preserve their expected types and supply unknown values through the normal drafting/`result_extra.json` workflow rather than inventing content.

## 2. Source and scope discipline

Read actual file content. Paper prose supports what the authors report; a config supports a configured value; an execution log supports an observed logged value; source code supports implemented behavior or defaults. None alone proves an unrecorded effective run value. Author notes can supply author-confirmed facts when explicitly identified.

Keep `train`, `validation`, and `test` separate. Likewise separate baseline from proposed method, model variants, datasets, folds, runs, specimens/batches, instruments, figure panels, and units. A value is not transferable between scopes without explicit evidence. Do not resolve a conflict by source prestige or fluency: record the competing claims and, if the materials explain an override, record that relationship with its own evidence.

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

## 4. Writing complete Methods and Experiments

### 4.1 Deliverable and drafting order

Follow the requested language, venue, operation, and length. For Chinese academic prose, use formal impersonal wording such as `本文` or `本研究`, full-width punctuation, and established Latin abbreviations defined on first use. For English, follow the target venue's tense and voice conventions without changing claim strength.

For a full-chapter request, the main deliverable is coherent, editable scholarly prose that a reader can use without reconstructing the argument from JSONL. Do not output an outline, evidence ledger, parameter table, or list of missing fields as a substitute. Start a complete-in-scope first draft once the central evidence is verified, save it, and then fill consequential omissions with targeted reads. Integrate gaps into the relevant narrative; do not append an indiscriminate disclaimer section. For a narrow generation or revision request, retain the requested scope rather than forcing all parts below into the answer.

### 4.2 Content coverage map

Use this map while drafting, not as a requirement to invent every field. Include a value when supported; if it is requested and consequential but unavailable, state the bounded uncertainty and its effect. Example headings may be adapted to the venue and research procedure.

| Part | Integrate into the prose | Scope and uncertainty to preserve |
| --- | --- | --- |
| Materials and data | Identify specimens, reagents, instruments, models, code/configurations, or datasets as applicable; give versions/accessions, source or selection criteria, sample/observation counts, exclusions, and preprocessing order. | Distinguish specimens from observations and raw from processed counts. Keep dataset release, subset, units, and preprocessing stage attached. Do not infer availability or version from a filename. |
| Data partitions | State train/validation/test or other partition sizes and ratios, membership or randomization procedure, seed, fold structure, and each subset's use. | Separate counts from rounded derived percentages and predefined from newly randomized splits. Counts alone do not reconstruct membership. Keep fold-specific and subset-specific values separate. |
| Procedure and training | Write the ordered input–operation–output sequence, quality controls and decision criteria; for learning systems include model/algorithm version, initialization, objective, optimizer, parameter values and units, schedule, and stopping or checkpoint rule when reported. | Distinguish code defaults, configured values, command-line overrides, and logged observations. A configured value is not automatically the effective run value. Do not compress several operations into a vague sentence. |
| Validation and model selection | Explain tuning, model/checkpoint selection, early stopping, and the role of validation data separately from final testing. | Do not imply that validation was used for selection, or that test data remained untouched, unless the order and subset roles are supported. Record leakage or selection ambiguity as a specific gap. |
| Evaluation | Name the evaluated system, data split, evaluation/inference mode, relevant thresholds or decoding settings, metric definition/direction/unit, and associated table, figure, or panel. | Keep training and inference budgets separate. An unassigned metric value cannot be attributed to the proposed method or a baseline. Preserve negative and unfavorable outcomes. |
| Controls and comparisons | Identify each baseline/control and its version or implementation, shared preprocessing and metrics, controlled factors, differing conditions, and data/compute/training/inference budgets. | Call conditions equal or controlled only with evidence. If conditions differ, state the difference instead of hiding it for a cleaner comparison. Do not infer superiority from an unpaired or unassigned value. |
| Repetitions and statistics | State what was repeated, the number and nature of experimental units, seeds or independent runs, per-unit/per-run results when supplied, aggregation level and statistic, dispersion or confidence/credible intervals, tests, and multiplicity correction. | Distinguish independent/biological replicates from technical replicates, folds, epochs, and repeated measurements. If only a repeat count is known, do not invent mean±SD/SE, intervals, or significance. Non-significance is not equivalence. |
| Reproducibility and limitations | Connect code revision, environment/dependencies, hardware, data access, seeds, exact commands, and expected outputs to the relevant run; identify actual execution, supplied-but-unexecuted commands, and derived calculations. | State the concrete step or regime that fails or remains unresolved, not a generic “results may vary”. Preserve source qualifiers, applicability limits, and author interpretations as such. |

A reproducible procedure identifies inputs, operations, outputs, and decision criteria. Do not turn correlation into causation or a proposed explanation into an observed mechanism. Do not add citations, DOI values, software versions, parameter values, dataset versions, commands, or outcomes from memory.

### 4.3 Evidence positions and claim binding

Draft claims and evidence bindings together. For every material numeric, procedural, comparative, or quoted claim, retain the source ID, exact locator, shortest sufficient quote, scope, and an exact `target` substring from the final prose. A sentence combining several facts may be the shared target only when each fact genuinely supports its own part; do not use one broad paragraph target to conceal a missing row, phase, model, or unit. Recheck targets after editing or reordering paragraphs.

Use verbs that expose evidence status: a paper **reports**, a configuration **specifies**, code **implements or defaults**, a log **records**, and an author **confirms**. These statements are not interchangeable proof of an effective run value. Label arithmetic or unit conversion as derived, retain the original inputs and denominator where useful, and keep the transformation traceable. Put source IDs/locators inline only when requested; otherwise keep formal prose clean and use the separate mapping. Never manufacture a bibliographic citation to make a source pointer look scholarly.

For a numerical result in Experiments, make its display evidence visible to the reader: when supplied, cite the source's own table, figure, or supplementary-item number and the relevant row, column, or panel, while keeping the value beside the systems, split, evaluation condition, metric, and aggregation basis it describes. A difference or ratio between two supported values is a derived result: retain both inputs, do not calculate across incompatible scopes, and disclose any differing conditions instead of presenting the contrast as controlled. These scientific cross-references are distinct from ledger IDs and must not be invented when the source has no numbered display item; in that case, retain the exact source locator in the evidence map. A fact-level `target` alone does not replace this reader-visible result–condition–display link.

### 4.4 Uncertainty in the manuscript

A consequential uncertainty belongs both beside the affected manuscript claim and in `gaps.jsonl`. The prose should identify what is unknown, the affected run/comparison/scope, and the practical consequence in one or two sentences; the ledger retains all competing sources and the targeted author question. Distinguish:

- **not reported:** relevant supplied sources were checked but the information is absent;
- **not applicable:** a task- or experiment-specific reason excludes the item;
- **unreadable/tool failure:** the material may contain it but the available extraction did not establish it;
- **conflict:** preserve every competing value and location, leaving the effective value unresolved unless an evidenced override explains it;
- **not executed:** a command or workflow is supplied or planned but was not run here;
- **inferred/derived:** label the reasoning or calculation separately from direct observation.

Do not resolve a conflict by selecting the more plausible value, and do not hide a missing aggregation or unassigned result by writing a generic comparison. Equally, disclosed source gaps do not prevent a complete-in-scope manuscript: finish all requested prose and structured fields while retaining the uncertainties.

### 4.5 Final reader check

Read the saved manuscript once as a standalone artifact. A reader should be able to follow the procedure in order, distinguish training/validation/test roles, identify the effective or unresolved parameters, understand what each control establishes, and tell what `n`, aggregation, and uncertainty represent. Check that each requested section has substantive prose, each important value appears with the correct scope and unit, each material claim still has an evidence target, and each unresolved issue has a concrete reproduction or interpretation consequence. Use one targeted correction pass for genuine omissions; this reader check is not a new deterministic rejection rule or a reason for repeated cosmetic rewrites.

## 5. Verification and figure comparison

Use original numerical data when supplied. Record extraction or conversion rules, including unit conversions and axis transforms, in case-specific code. Distinguish digitized values from original tabulated values and state the digitization source/panel. Never infer unreadable values from a desired curve.

A comparison should identify the original file/page/panel, generated file, corresponding variables and conditions, numerical metric where computable, and unresolved visual or data limitations. Matching appearance alone is insufficient; a numerical mismatch is not hidden by a similar image. If a computation cannot run, provide the exact failure and partial artifacts rather than a fabricated run log or numerical result.

## 6. Audit interpretation and budget

The helper checks structure and selected provenance relations. Exact fact identity, statement, source, quote, locator, target, and scope-object failures are duplicated in `blocking_warnings` and prevent `complete` from being claimed; the artifacts are still saved as `partial`. Numeric-token warnings can have legitimate explanations (for example, a unit conversion), and disclosed conflicts or scope-dependent coverage prompts do not automatically block completion; inspect and explain rather than editing evidence to silence a warning. Conversely, a value appearing somewhere in a source does not establish the correct row, column, phase, or model.

Save a substantive partial result before optional figure work or extensive polishing. Prefer targeted searches and short source windows. Avoid repeated full manuscript rewrites, whole-table expansion, and repair loops triggered only by low-value warnings. Local tests and audits do not predict platform scores.
