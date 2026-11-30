---
name: evidence-closed-introduction-related-work
description: Draft, revise, audit, or bilingually adapt evidence-linked Introduction and Related Work sections from actual papers, fact sheets, manuscripts, bibliographies, and writing constraints. Use for 写引言、整理相关工作、补引用、核对研究空白或贡献、claim–citation binding、method-route comparison、research-gap derivation、contribution-to-results alignment. Preserves exact source locators, change records, uncertainties, and the case output_contract without prepared answers.
---

# Evidence-closed Introduction and Related Work

## Purpose and boundary

Use one typed claim–evidence–gap–contribution graph to produce paper-ready prose whose factual clauses can be traced to actual supplied sources. The scientific judgment is performed by the Agent; the bundled workbench performs deterministic inventory, locator checks, citation rendering, structural audits, and final schema projection.

This Skill does **not** supply official-case answers, claim global literature coverage from a finite input set, infer experimental results from labels or abstracts, or treat mechanical validation as proof of semantic fidelity. Case instructions in `/input/task.md` and `/input/case.json` control the requested operation, audience, language, length, citation style, and output fields.

## Runtime and resources

- Skill root: `S=/skills/weekly-skill`; resolve resources from `S`, never from the caller's current directory.
- Core script: `$S/scripts/evidence_workbench.py`, version 1.0.0; Python 3.10+ standard library only.
- PDF text extraction uses the declared preinstalled `pdftotext`. Use the declared PDF render/OCR tools for scanned or failed text extraction. Do not assume a text sidecar exists.
- Core operation needs no network, package installation, personal files, or writes inside the Skill directory. External retrieval is optional only when the case permits it and a retrieval tool is available.
- Before editing `draft.json`, read `$S/references/draft-schema.md` and `$S/references/method.md` once. After the first build, use `$S/references/checklist.md` for one focused semantic and coherence review. Consult `$S/references/minimal-example.md` only when the invocation or record shape is unclear; do not reread the full documentation between revisions.

## Required execution sequence

### 1. Initialize and preserve a partial result immediately

```bash
S=/skills/weekly-skill
python3 "$S/scripts/evidence_workbench.py" init \
  --input /input --work /app/work --output /app/output
```

Run this before expensive source review. It writes `/app/output/result.json` before extraction, inventories every non-symlink input file independently, hashes originals, and extracts bounded text. The aggregate extraction guard defaults to 180 seconds; targeted inspection remains available for deferred sources. Re-running `init` in the same directories resumes without replacing an existing build. Use fresh directories for a different case.

Read `/input/task.md`, `/app/work/run.json`, and `/app/work/source_index.json`. Identify the exact `case_id`, all `output_contract` fields (including nested fields and required types), the requested deliverable, and all explicit constraints. Never invent a missing identifier.

### 2. Read actual evidence, not filenames or domain labels

Use bounded reads and literal searches:

```bash
python3 "$S/scripts/evidence_workbench.py" show --work /app/work --source S003 --start-line 1 --max-lines 180
python3 "$S/scripts/evidence_workbench.py" show --work /app/work --source S003 --page 4 --max-lines 180
python3 "$S/scripts/evidence_workbench.py" search --work /app/work --query "limitation" --limit 10
```

Confirm source roles from content and record them in `source_decisions`. Declare the actual target/source paper(s) in `target_source_ids`. For every inventoried source choose `cite`, `target`, `exclude`, `instruction`, or `unreadable`; exclusions require a reason. This independent inventory is the coverage denominator, including works that were omitted.

For cited-work conclusions, read the actual work or an explicitly supplied evidence/fact record. Bibliographic metadata alone establishes identity, not a finding. Mark `access_scope` as `abstract_only` when only an abstract was read. A decision can narrow but cannot upgrade actual extraction status.

If a PDF has no usable text, render and OCR the relevant actual pages. Save the resulting text under `/app/work`; preserve physical page boundaries with lines `=== PDF_PAGE: 1 ===`, `=== PDF_PAGE: 2 ===`, and so on. Then register the real extraction:

```bash
python3 "$S/scripts/evidence_workbench.py" register-text \
  --work /app/work --source S003 --text-file /app/work/ocr/S003.txt --status ocr
```

If this cannot be done, mark the source unreadable, record the limitation, and do not use invented quotations or detailed claims from it. Inspect rendered tables/figures whenever row, column, units, or graphical comparisons matter.

### 3. Build the typed evidence graph before polishing prose

Edit `/app/work/draft.json`; the initializer creates the full skeleton. Follow `$S/references/draft-schema.md` exactly. The essential records are:

- `claims`: atomic `external_fact`, `external_limitation`, `target_method`, `target_result`, `synthesis`, or `author_proposal` statements. External and target claims bind minimal verbatim evidence to `source_id` and a physical PDF page or text section/line locator. Numeric table evidence also needs `table`, `row`, and `column` context.
- `references`: exact citation key, title, authors array, year, venue/source, and source identity. Copy metadata from supplied material; do not invent DOI, venue, year, or authorship.
- `related_work_groups`: organize by problem setting, methodological route, or technical assumptions. Compare works on shared dimensions such as task, route, data/evaluation, and limitations. A multi-work group needs a synthesis claim based on at least two claims; headings alone do not constitute comparison.
- `gaps`: derive each scoped gap from at least one documented `external_limitation` (directly or through a synthesis), explain why it matters, and link contributions that address it. Make `addressed_by_contribution_ids` and each linked contribution's `gap_ids` describe the same actual relationship; shared keywords alone do not establish that a contribution responds to a gap. Absence of mention is not evidence of absence. Do not write “no prior work”, “for the first time”, “首次”, or equivalent field-wide novelty from the supplied corpus.
- `contributions`: bind every method/empirical/theoretical/resource contribution to actual target-paper claims and section references. In the prose, identify the specific gap condition the contribution addresses without claiming that the whole problem is solved. Precise or comparative empirical contributions require `target_result` evidence, not a method description or proposal. Preserve the measured sample, comparator, metric, units, and scope.
- `source_decisions`, `changes`, and `uncertainties`: record actual decisions, edits, conflicts, missing materials, and items needing author confirmation. Revision mode requires substantive before/after records.

A claim whose support is an inference must set `support: "inference"` and provide explicit `scope` and `qualifier`. Preserve contradictory evidence instead of converting it into consensus.

### 4. Write the requested manuscript with internal bindings

Write the actual requested Introduction and Related Work body in `manuscript.sections`; do not substitute an outline, headings, evidence tables, or graph records for developed prose. Use paragraph roles `background`, `related_work`, `gap`, and `contributions`. Case-specific structure, length, and audience override the default headings and paragraph organization, but retain these roles for audit. When the case does not prescribe a template, use this compact narrative:

1. an Introduction opening that establishes the concrete research context and technical/problem constraints, with citations on specific clauses;
2. a development paragraph that compares the main supplied routes or findings and exposes the unresolved condition;
3. a scoped gap paragraph that separates cited limitation premises from the inference, states why the condition matters, and avoids field-wide novelty;
4. an approach/contribution paragraph that names the condition being addressed and presents only evidence-aligned contributions;
5. coherent Related Work paragraphs, normally one per meaningful route/problem group, that compare assumptions, methods, evaluation, and limitations rather than summarize one paper at a time.

These are argument moves, not a mandatory paragraph count. Merge or shorten moves for a small evidence set; never pad, duplicate summaries, or invent sources to fit the pattern. Each developed paragraph should have a clear topic, evidence-bearing development, and—where useful—a closing comparison or transition. Connect paragraphs through real contrast, shared limitations, consequences, or responses rather than boilerplate. Related Work must deepen the comparison instead of repeating the Introduction.

Place markers immediately after the exact clause they audit. If a sentence contains independently sourced propositions, split it or bind each proposition separately; a marker at sentence or paragraph end must not stand for all preceding statements. Cite each work at its source-specific premise, and put a synthesis marker only on the comparison actually derived from those premises. In a gap paragraph, mark the limitation evidence and the inferred gap separately. In a contribution paragraph, bind the target method/result and the exact contribution statement:

```text
A precise paraphrase of the cited finding. [[claim:C001]]
The cited limitation premise. [[claim:C002]] The scoped gap inferred from it. [[gap:G001]]
The exact contribution sentence responding to that condition. [[claim:C006]] [[contribution:K001]]
```

The `statement` in a claim/gap/contribution record must be an exact clause in its marked primary-manuscript paragraph. Use `[[claim:...]]` instead of hand-numbering generated citations. The builder renders `numeric`, `author-year`, `pandoc`, or `none` citations in first-appearance order and removes internal markers from clean prose.

For revision, preserve unaffected text and replace only relevant existing citations with claim markers; record real before/after differences. For bilingual output, put parallel documents in `variants` (for example `en` and `zh`) using the same claim/gap/contribution IDs. Language-specific contract fields such as `manuscript_zh` are projected from the matching variant, never replaced by the primary language. In formal Chinese use an impersonal voice (`本文`/`本研究`), full-width punctuation, and evidence-calibrated verbs; do not use `我` or `你` in the manuscript.

### 5. Build early, audit semantics separately, and rebuild

```bash
python3 "$S/scripts/evidence_workbench.py" build --work /app/work --output /app/output
```

Run the first build as soon as all four components exist in minimally complete form. The builder always leaves a structured partial result when validation fails. It writes clean editable artifacts and an audit; it does not require repeated repair loops. Do not manually edit `result.json` or script-generated fields.

Then perform one focused semantic and coherence review using `$S/references/checklist.md`: verify source-to-clause meaning, negation, modality, causality, comparison direction, units, sample scope, table row/column identity, gap logic, gap–contribution correspondence, contribution strength, and the handoff between adjacent paragraphs. Read the clean manuscript once to catch repeated summaries or abrupt transitions that the graph audit cannot detect. Exact quote matching cannot detect a faithful quote attached to a reversed or unrelated claim. Remove or qualify unsupported statements and repair genuine logical breaks rather than cycling through cosmetic rewrites. Rebuild after substantive fixes.

Recommended budget allocation: finish inventory and essential reading by about 250 seconds; save a minimal complete draft by about 500 seconds; finish semantic review by about 750 seconds; reserve the remaining time for final build and disk checks. Avoid one request per reference, repeated whole-document review, or expanding entire tables into the model context.

### 6. Honor the original output contract and verify delivery

The builder preserves all declared `output_contract` fields, nesting, item types, enums, and `additionalProperties` behavior, and always copies the exact input `case_id`. Canonical fields are projected from validated artifacts. Use `result_overrides` only for genuine case-specific fields that have no canonical mapping; never add arbitrary fields to a strict contract or override canonical manuscript/evidence values.

Default editable artifacts under `/app/output` are:

- `manuscript.md` and any `manuscript_<variant>.md`;
- `evidence_map.json` and `evidence_map.md`;
- `sources.json`, `references.bib`, and `references.md`;
- `changes.json`, `uncertainties.json`, `audit.json`, and `result.json`.

If the case explicitly requests Office, LaTeX, slide, or diagram formats, create the real editable file with the declared installed tools and a real PDF/PNG preview, inspect the preview, and rerun `build` so current artifacts are listed. Do not claim a renderer or file exists without checking it.

Reopen `/app/output/result.json` and `/app/output/audit.json`. `complete` requires non-empty evidence/gap/contribution structures, all four manuscript roles, valid source/citation links, and no validation errors. Otherwise report `partial` (or the closest honest contract status) with concrete limitations. Ensure listed artifacts exist and contain current content. Local audit success is not a benchmark score or proof of improvement over the base Agent.

## Failure handling

| Condition | Required action |
| --- | --- |
| Missing target paper or results | Produce only supported background/related-work material; mark contributions or empirical claims unresolved and the result partial. |
| Empty bibliography | Do not invent references. Use only actual supplied evidence, state the citation-metadata gap, and remain partial if citations are required. |
| Metadata-only or abstract-only work | Restrict claims to what was read; never use it for precise results or detailed limitations. |
| Corrupt/scanned PDF | Attempt bounded declared render/OCR; otherwise mark unreadable and exclude its detailed claims with a reason. |
| Conflicting findings or metadata | Preserve both positions with locators and add a conflict uncertainty; do not silently select one. |
| Unknown journal style | Follow observed/source style or the selected supported style and record that venue compliance is unconfirmed. |
| Unsupported gap or novelty | Narrow to the reviewed/supplied studies and cite limitation evidence; otherwise remove the claim. |
| Malformed draft or build error | Preserve the last valid artifacts, set a non-complete result, record the actual error, and fix the specific field rather than restarting. |
| Unmapped required contract field | Supply a truthful `result_overrides` value from the case task; if unavailable, leave it explicitly unresolved and partial. |

## Minimal example and maintenance

See `$S/references/minimal-example.md` for a synthetic input, invocation, bound draft excerpt, and clearly labelled illustrative output. The Skill is discipline-agnostic but evidence-limited; it supports Chinese, English, and parallel variants, numeric/author-year/Pandoc citations, generation and revision. Maintenance should preserve the draft schema version, deterministic citation ordering, fail-closed evidence behavior, and the synthetic negative controls used during development.
