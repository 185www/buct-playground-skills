# Interface and method reference

## Dependencies and paths

The XML workflow requires Python 3.10 or newer and uses only the standard library. PDF text extraction requires Poppler's `pdftotext`. OCR fallback additionally requires `pdftoppm` and `tesseract` with the `eng` language model. No network access, API key, or Python package installation is required by the Skill.

In the evaluator, the Skill is installed at `/skills/weekly-skill`. Inputs are under `/input`, mutable state under `/app/work`, and actual deliverables under `/app/output`. For local use, replace these paths with readable/writable equivalents. All paths passed to the script are explicit; the submission contains no personal-file dependency.

## 1. Prepare and checkpoint

```bash
python3 /skills/weekly-skill/scripts/translation_workbench.py prepare \
  --input /input --work /app/work --output /app/output \
  --scope /app/work/scope.json
```

`prepare` writes an honest partial `/app/output/result.json` before source parsing. It then creates:

| File | Purpose |
|---|---|
| `case.json`, `task.md.json` | Actual case and task snapshot used by the run |
| `manifest.json` | Case ID, source hash, target language, selectors, selected whole-document paragraph IDs and prepared sentence-ID denominator |
| `inventory.json` | Independent document-order block inventory, including unselected blocks |
| `paragraphs.json` | Selected source blocks, normalized inline XML, token maps, source hashes |
| `sentences.json` | Stable sentence records and XML/PDF locators |
| `terminology.json` | Merged supplied and Agent-curated terminology |
| `translations.json` | Accepted translation state; initially empty |
| `changes.json` | Actual prepare/apply/override events |
| `result_overrides.json` | Contract-specific fields that cannot be derived from translations |

The script supports one primary paper per run. If multiple XML/PDF candidates exist, it stops and requests `--source`; it does not silently choose by filename or a domain label.

### Scope selectors

Use an explicit UTF-8 JSON file:

```json
{"selectors": ["id:g001", "id:g002"]}
```

Selectors are ORed and may be repeated with `--select` instead of `--scope`:

| Selector | Meaning |
|---|---|
| `main` | Default: article title/subtitle, keywords, abstract, body, floats, back matter, and supplementary material; reference entries themselves are excluded, while in-text citation markers remain |
| `all` | Every inventoried block, including reference entries |
| `id:ACTUAL_ID` | Blocks contained by the element with this exact XML `id`; inspect the actual XML rather than shortening publisher IDs |
| `path:body[1]/sec[2]` | Exact element path or its descendants; paths come from `inventory.json` |
| `section:Methods` | Blocks whose nearest section context has this title |
| `kind:figure_caption` | A specific block kind from the inventory |
| `tag:article-title` | A specific JATS tag |
| `references` / `refs` | Reference-list blocks |
| `supplementary` / `supp` | Supplementary-material blocks |
| `page:2-4,7` | PDF pages; `--pages 2-4,7` is equivalent |

For a full-document request, omit selectors to use `main`. For a restricted request, never substitute `main`. An empty scope is a partial result with an explicit warning, not a successful translation. Resolve IDs and paths from the actual source. XML paragraph IDs are assigned before scope filtering, so selecting `g001` does not renumber preceding source material.

### Block and sentence conventions

- XML blocks include paragraph text, article/section titles, figure/table/supplementary labels and captions, table cells/headers, display formulae, and requested references.
- Nested blocks are not emitted twice. For example, an equation label inside a paragraph remains in that paragraph's protected source instead of becoming a second paragraph.
- IDs have the form `P00018` and `P00018.S003`. They are deterministic for the unchanged source and extraction version.
- `source_path` is a one-based element path such as `body[1]/sec[2]/fig[1]/caption[1]/p[1]`. PDF locators have the form `pdf/page[3]/block[2]`; merged cross-page blocks carry multiple page locators.
- `source` retains normalized inline XML. `source_text` is a plain-text view used for reading and terminology matching.
- Inline `italic`, `bold`, and `xref` tags are represented by start/end tokens, allowing visible cross-reference text to be translated while preserving attributes. Subscripts, superscripts, inline formulae, TeX, and MathML are atomic tokens.

Example tokenization:

```text
Source XML: <italic>K</italic><sub><italic>m</italic></sub>
Translation input: [[T000]]K[[T001]][[T002]]
T000 = <italic>
T001 = </italic>
T002 = <sub><italic>m</italic></sub>
```

Every token appearing in a source sentence must occur exactly the same number of times in its translation. Token numbers have at least three digits, so `[[T1000]]` and later tokens remain protected in markup-heavy paragraphs. `apply` restores the original normalized XML deterministically. Missing, duplicated, or unknown tokens cause rejection of that sentence, never silent deletion.

## 2. Terminology maintenance

Supplied terminology may be embedded in `case.json` under `glossary`, `terminology`, or `terms`, or provided as JSON, CSV, TSV, Markdown table, tab-delimited text, or `source => target` text. JSON accepts the canonical `source`/`target` names and common aliases including a direct `{"term": "...", "translation": "..."}` object. Explicit `--glossary PATH` takes precedence over filename discovery.

Canonical JSON entry:

```json
{
  "term_id": "TERM0001",
  "source": "credible interval",
  "target": "可信区间",
  "source_aliases": ["credible intervals"],
  "forbidden_targets": ["置信区间"],
  "locked": true,
  "note": "Bayesian posterior interval"
}
```

Only `source` and `target` are required in a new entry. `locked` defaults to `true`. Use `source_aliases` for source-language variants. Use `forbidden_targets` only when that variant is not licensed by another source term in the same sentence; the auditor explicitly handles overlapping terms such as credible/confidence intervals. Do not invent a source translation to complete a missing glossary. Mark a genuinely unsettled term `locked: false`, add a note, and record it for review.

To add terms after `prepare`, merge entries into `/app/work/terminology.json` without deleting supplied entries. Alternatively, create `/app/work/terminology_additions.json` before `prepare`. Add justified terms as they are encountered; a separate whole-paper glossary pre-scan is unnecessary. Every `next` and `apply` reloads current terminology, and audits apply newly locked terms retroactively to all accepted translations. Repair earlier sentences with normal patches; do not rerun `prepare` after translation because it intentionally resets run state.

## 3. Translate bounded batches

```bash
python3 /skills/weekly-skill/scripts/translation_workbench.py next \
  --work /app/work --max-chars 10000
```

The command prints and saves `/app/work/current_batch.json`. It includes only pending sentences, their locators, relevant terms, protected-token previews, and a patch template. `expected_terms` are locked; `suggested_terms` are unlocked proposals and are not mandatory. Protected values longer than 100 characters are truncated with an ellipsis in the preview only; restoration always uses the untruncated map in `paragraphs.json`, and the Agent never needs to reconstruct a formula from its preview.

`--max-chars` accounts for each serialized batch item, including terms and token previews, rather than only visible source length. A single indivisible sentence can exceed the limit; this is flagged as `contains_oversized_indivisible_item` instead of splitting its markup. Lower `--max-chars` for markup-dense or difficult text. Exit code `0` means a batch was emitted; exit code `3` means no pending translations remain and is a normal completion signal. Explicit `untranslated` records are terminal for batching but remain error-level coverage items, so completion of batching does not imply `status: success`.

Write a patch such as `/app/work/patch_001.json`:

```json
{
  "batch_id": "B_P00018.S003",
  "translations": [
    {
      "sentence_id": "P00018.S003",
      "translation": "……希尔方程（A2）表示的协同动力学……",
      "status": "translated",
      "note": ""
    }
  ]
}
```

Rules:

1. Translate the complete proposition, not a summary. Retain enumerations, panel labels, citation markers, equation numbers, numeric precision, units, conditions, negation, hedging, causation, and concession.
2. Keep each `[[Tnnn]]` exactly once. Do not translate a token, change its digits, or reorder its tags into invalid nesting. Translate visible `xref` text when appropriate while retaining its protected start/end tags and reference number.
3. Apply each expected term in its source sentence. One source sense has one target throughout titles, body, captions, tables, and conclusions.
4. Use `note` only for a genuine translation decision or ambiguity. Do not create a large repetitive review table. If the sentence-item contract requests `rationale`, `translation_basis`, or `basis`, the note is projected to that field.
5. If content is genuinely unreadable or cannot be determined, use `{"translation": null, "status": "untranslated", "reason": "specific source problem"}`. The reason is propagated to the aligned sentence and `source_untranslated` issue. Do not use an empty placeholder or copy the source as a successful translation.
6. `status: needs_review` retains a translation but adds an explicit review item; supply `reason`.
7. Additional non-reserved sentence-entry keys are retained as `contract_fields` for an unusual item schema. They cannot replace deterministic IDs, source/locator fields, hashes, status, or translation internals. A required unrecognized item field remains `null` and produces a contract error until a genuine patch value is supplied.

Apply incrementally:

```bash
python3 /skills/weekly-skill/scripts/translation_workbench.py apply \
  --work /app/work --output /app/output --patch /app/work/patch_001.json
```

Every apply updates `result.json`, `bilingual.md`, `alignment.jsonl`, `terminology.json`, and `audit.json`. Accepted entries are saved even when other entries are rejected. Exit code `2` means at least one entry was rejected or the patch was invalid; inspect `last_rejected.json`, repair only those IDs, and apply again. Duplicate IDs, unknown IDs, null translated values, invalid statuses, and protected-token mismatches are rejected. Existing valid translations remain intact when a replacement is rejected.

For XML, acceptance also requires well-formed restored content. The validator reconstructs source open-tag context across sentence boundaries, rejects crossed/mismatched tags and changed cross-sentence context, disallows raw tags added outside protected tokens, and parses the balanced fragment to catch invalid entities. Thus a legal italic span crossing two sentences is supported without accepting malformed nesting. Literal `<` or `>` in translated text must be represented as `&lt;` or `&gt;`.

## 4. Audit semantics and coverage

```bash
python3 /skills/weekly-skill/scripts/translation_workbench.py audit \
  --work /app/work --output /app/output
```

The XML audit re-parses the actual source, verifies its SHA-256, recomputes both selected paragraph and sentence denominators, and compares them with mutable extraction state and translated output. It locates missing, unexpected, and duplicate sentence IDs as errors; deleting a sentence from `sentences.json` therefore cannot shrink the denominator or produce false success. PDF audits verify the same source hash and use the prepared sentence/page-block inventory because reparsing cannot establish visual reading order. The audit's `sentence_denominator` field distinguishes these evidence sources and explicitly labels legacy state without a stored sentence denominator. Selected PDF pages with insufficient text are error-level extraction limitations after targeted OCR, not silently complete pages. Selected graphic-only XML tables/formulae without textual alternatives are likewise error-level items; ordinary figure images receive a visual-review warning when image-embedded text is in scope.

Per-sentence checks include:

- protected inline markup token equality;
- numeric multisets within the same sentence, including decimal precision and percent signs; `.5` and `0.5` are equivalent spellings, while `.5` versus `5` and `.50` versus `0.5` remain mismatches; ASCII and Unicode minus signs are also equivalent in exponents (`.5e−2` = `0.5e-2`), but a changed or omitted exponent is a mismatch;
- common number-bound scientific units, with equivalent Celsius spellings (`deg C`, `degrees Celsius`, `°C`, `℃`) normalized to `°C` and equivalent Fahrenheit spellings normalized to `°F`; Celsius and Fahrenheit never normalize to each other;
- bracketed citation markers;
- locked source/target term binding and forbidden variants;
- for Chinese targets, missing negation/limitation cues, causal/concessive cues, hedging cues, and likely untranslated multiword text.

Numeric and citation comparisons are local to the same sentence, not global membership tests. Warnings identify specific source assertions for Agent or human comparison; they do not prove an error. Passing the audit is not proof of semantic equivalence. Conversely, a warning should be resolved by inspecting the source and revising the translation or recording why the wording is correct, not by deleting the check.

`audit` exits `0` when required coverage and error-level checks pass, otherwise `2`. Warnings remain visible in `uncertainty` and `needs_human_review` even when the run is structurally complete.

## 5. Contract-specific answers and finalization

The default result contains `case_id`, `status`, paragraph and sentence alignments, terminology, source hashes/locators, uncertainty, review items, audit counts, and change records. The script also reads the actual `case.json -> output_contract` and projects common field names into JSON-schema-like objects, including nullable arrays and requested sentence/paragraph item fields. It then validates declared value types and required fields. An unresolved required field—or an unresolved field named as an answer/result/summary/question—forces `partial`; unresolved optional fields remain warnings. Translation coverage alone cannot make a missing task-specific answer successful.

No schema projection can infer a task-specific scientific answer. If the case asks additional questions or uses unusual field names, write `/app/work/result_overrides.json` as a JSON object keyed by exact contract field. Each added answer must carry its own source locator and honest uncertainty. Script-owned fields—including case/input ID, computed status, translation/alignment arrays, terminology, sources/provenance, uncertainty/review queues, audit/coverage, changes, and artifact lists—cannot be replaced by overrides. Such entries are omitted, the deterministic values are retained, and a `protected_override_rejected` error forces `partial`; remove the unsafe entry and finalize again to recover. Use ordinary translation patches to correct translation content.

```bash
python3 /skills/weekly-skill/scripts/translation_workbench.py finalize \
  --work /app/work --output /app/output \
  --overrides /app/work/result_overrides.json
```

`finalize` rebuilds all artifacts, performs the complete audit, and always exits `0` after successful serialization; inspect its returned counts, `audit.passed`, and `result.status`. A second `audit` is redundant in the normal finalization path. Use standalone `audit` when a nonzero shell status is specifically needed or after changing state without finalizing; it returns nonzero for incomplete results. A successful run requires nonzero expected sentences, complete scope coverage, and no error-level issue. Warnings and translator notes remain explicit. A partial result must name the missing IDs or source limitation and where a human can resume.

## Output artifacts

| Artifact | Content |
|---|---|
| `result.json` | Contract-projected structured actual result, including `case_id`, honest status, sources, uncertainty, and changes |
| `bilingual.md` | Human-readable sentence-level source/target alignment with stable locators |
| `alignment.jsonl` | One editable JSON object per sentence |
| `terminology.json` | Actual maintained terminology used by the run |
| `audit.json` | Independent coverage counts, missing IDs, and check summary |

These are runtime products, not resources to pre-populate in the Skill submission.

## Limitations and failure handling

- **Missing or partial PDF text layer:** every selected page with fewer than 40 non-whitespace extracted characters triggers targeted OCR when the required tools exist. Page selection limits OCR work. `pdftotext`, rendering, and OCR calls have 60/30/45-second timeouts; at most eight low-text pages are OCRed per run, with skipped pages explicitly reported. Pages still below the threshold are extraction errors and prevent `success`. OCR text and all PDF reading-order/table/formula concerns remain review items. Inspect rendered source pages when they bear on the requested translation. Do not describe an OCR guess as verified text.
- **Damaged XML or absent source:** when `case.json` and the output directory are usable, `prepare` leaves all five artifacts with `status: partial`, the concrete preparation error in `result.json`/`bilingual.md`, and a failed `audit.json`; `alignment.jsonl` is empty and no source coverage is claimed. Resolve the source problem and rerun in a new work directory. A malformed/unreadable `case.json` or unwritable output directory can prevent even this emergency scaffold. Record a contract-specific failure field through overrides only after a work state exists.
- **Mixed languages:** detect the requested target from the case/task and pass `--target-language` when necessary. Chinese-specific semantic cue checks are disabled for other targets. Translate only the requested source language spans; retain intentional multilingual quotations or mark uncertainty.
- **Images of equations/tables:** selected graphic-only tables/formulae without textual alternatives are detected as extraction errors. Other figures/images receive review warnings when their embedded text is relevant. Identify the figure/table/page and mark the affected content for visual or human review rather than inventing cells or symbols.
- **Term conflict:** conflicting supplied targets are retained as a glossary error with both values noted. Do not choose silently.
- **Repeated runs:** IDs and extraction are deterministic for an unchanged source. Timestamps and actual change events naturally differ. Never claim a runtime benchmark or comparison score that was not measured.
