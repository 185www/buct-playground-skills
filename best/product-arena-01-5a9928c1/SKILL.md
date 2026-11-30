---
name: evidence-aligned-translation
description: Translate scientific XML/JATS or PDF literature into evidence-aligned bilingual output when a task requires a full document or explicit scope, stable paragraph/sentence correspondence, locked terminology, preserved inline formulas/references, and source paths or pages. Use for literature translation driven by case.json/task.md or equivalent files. Do not use for summary-only reading, unaligned general copyediting, or figure reproduction without translation.
---

# Evidence-aligned scientific translation

Produce a complete, faithful, and fluent bilingual translation for the **actual requested scope**, with stable evidence locators and explicit uncertainty. The translated prose is the primary deliverable, not a by-product of building ledgers. The workbench owns deterministic identifiers, source text, markup restoration, coverage accounting, and artifact assembly; the Agent supplies accurate, readable translations and genuine ambiguity notes.

Read [references/interface.md](references/interface.md) before the first run. A clearly synthetic end-to-end invocation is in [references/example.md](references/example.md); never present it as an official case result.

## Non-negotiable rules

1. Read `/input/case.json`, `/input/task.md`, and the actual source files. The requested scope and original `output_contract` override defaults. Never infer scientific content from a filename, label, prior example, or domain expectation.
2. Translate rather than summarize, selectively paraphrase, or substitute a glossary, alignment table, or issue list for the translation. Preserve every requested paragraph, title, label, caption, table header/cell, formula/number, in-text citation, panel marker, condition, negation, qualification, causal/concessive relation, numeric value, and unit.
3. Lock one target per supplied term sense across titles, abstracts, body, captions, tables, and conclusions. Apply the same decision to abbreviations and visible figure/table/equation references. Do not silently resolve conflicting glossary targets or a genuine change of technical sense.
4. Never alter deterministic source fields, IDs, coverage, evidence arrays, or computed status. Preserve every `[[Tnnn]]` token exactly once in its translated sentence (four or more digits are also valid when needed). Do not fabricate a value, reference, formula, page, XML path, translation, software state, or benchmark result.
5. **Complete the translation first; develop evidence in parallel.** Start translating immediately after `prepare`, save every accepted batch, and add terminology and notes as the text requires them. Finish one defensible translation for every in-scope sentence before optional polishing. Never spend the budget on an exhaustive pre-translation glossary, repetitive review tables, or rereading the full paper after every batch.
6. Unreadable, absent, conflicting, uncertain, and out-of-scope content are different states. Record the exact affected ID/location, source span, and practical consequence. Never silently omit an illegible span or convert an untranslated or uncertain sentence into a confident factual result.

## Deliverable and alignment standard

For a full-document request, the reader must receive the whole requested article as usable bilingual prose: all in-scope headings, paragraphs, captions, table content, formula labels, and supplementary material, in source order. `bilingual.md` and the structured `translation`/`target` fields must contain the actual target-language text; a coverage report, glossary, rationale collection, or `success` status cannot compensate for missing prose.

Keep exactly one aligned target for each emitted `sentence_id`, within its original `paragraph_id`, without merging, splitting, dropping, duplicating, or renumbering source units. Within that fixed alignment, use natural target-language word order and cohesive paragraphs rather than mechanically copying English clause order. Read enough local context to resolve pronouns and connective relations, and make consecutive sentence translations in the same paragraph read together without repeating shared content.

Faithfulness and fluency are joint requirements. Retain the scientific proposition, claim strength, conditions, comparisons, and uncertainty while producing idiomatic target-language syntax and punctuation. Do not add explanatory claims, omit caveats for elegance, or preserve awkward source syntax merely to appear literal.

## Runtime workflow

Set the installed paths (use their local equivalents outside the evaluator):

```bash
S=/skills/weekly-skill
W=/app/work
O=/app/output
mkdir -p "$W" "$O"
```

### 1. Establish the actual contract and scope

Read the case and task before extraction. Identify the source, target language, requested elements/range, supplied glossary, additional questions, and every original `output_contract` field. If several source papers are present, choose only from explicit task evidence and pass `--source`; do not guess.

Create `/app/work/scope.json` with explicit selectors for a restricted task, for example:

```json
{"selectors": ["id:g001", "id:g002"]}
```

Use the **actual XML IDs**, which may contain a publisher prefix. For a genuinely full-document request, omit `--scope` to select the main article (including article subtitle and keywords), supplementary material, and other default-scope content while retaining citation markers. Do not use full-document scope for a figure-only or section-only request. See the selector table in the interface reference.

### 2. Prepare and write the first partial result immediately

```bash
python3 "$S/scripts/translation_workbench.py" prepare \
  --input /input --work "$W" --output "$O" --scope "$W/scope.json"
```

Omit `--scope` when the task requests the default full article. Use `--target-language` if the case/task language is not detected correctly. The command writes an honest partial `result.json` before parsing and then inventories the source.

Inspect the concise preparation summary. If the selected count is zero, stop and resolve the scope against `inventory.json`; do not translate an unintended range. The inventory denominator is assigned across the whole source before filtering. XML preparation checks that denominator again from the original file during every audit.

Review `terminology.json` only long enough to understand supplied locks and conflicts, then begin translation. Merge newly justified domain terms into that file as they arise without deleting supplied entries; do not attempt a perfect whole-paper glossary before the first patch. Use `locked: true` only for a settled target in the current technical sense; use `locked: false` and a note for a proposal requiring review. Later audits apply new terms retroactively, so repair earlier translations with patches instead of rerunning `prepare` (which resets state). Keep the original term, chosen target, sense, and any consequential abbreviation decision traceable in the note.

### 3. Translate the next pending batch

```bash
python3 "$S/scripts/translation_workbench.py" next --work "$W" --max-chars 10000
```

Read the emitted batch and save a JSON patch containing **one complete translation entry per item**. The batch supplies only relevant source sentences, paths, section context, locked `expected_terms`, unlocked `suggested_terms`, and protected-token previews. Long previews are truncated only for display; restoration uses the original map in `paragraphs.json`. Use `--max-chars 4000` for dense markup or difficult prose. Exit `3` means no pending items remain and is normal completion, including when explicitly `untranslated` items remain as located errors; it never by itself means `success`.

For each sentence:

- Read the entire proposition before translating. Consult the shortest sufficient neighboring context in `paragraphs.json` for anaphora, ellipsis, lists, abbreviations, or cross-sentence relations; do not reread unrelated sections. Translate all clauses, appositives, enumerations, qualifications, and parenthetical content.
- First recover the scientific meaning, then write idiomatic target-language prose. Preserve the fixed sentence ID while allowing natural word order within it. Ensure that adjacent targets in a paragraph have consistent voice, connectives, terminology, and pronoun reference; do not mechanically reproduce English syntax or repeatedly spell out an established abbreviation.
- Use every `expected_terms` target whose source occurs. Keep one translation per sense across all article components unless the source itself changes meaning; document any justified sense distinction. Preserve established technical symbols and abbreviations, define an abbreviation on first target-language use when the source does so, and use the same form thereafter.
- Keep every protected token unchanged and exactly once. Translate visible cross-reference text but not its protected tag attributes or reference number. Never manually reconstruct subscript, superscript, formula, variable, Greek letter, or MathML content already hidden in a token. The apply validator also enforces legal nesting and source cross-sentence tag context; use `&lt;`/`&gt;` rather than adding raw `<`/`>` text.
- Preserve signs, decimal places, significant precision, ranges, scientific notation, percentages, numeric values, and original units without silent rounding or conversion. Keep each value attached to the same quantity, group, condition, and comparison. Preserve equation and panel identifiers, citation markers, and a consistent visible-reference convention such as `Figure 1A → 图1A`, `Table S2 → 表S2`, and `Eq. (2) → 式(2)`; never renumber them.
- Preserve negation scope, uncertainty verbs, causal/concessive direction, comparisons, and limitations. Do not turn “suggest” into a confirmed result, “not significant” into “no effect,” a correlation into causation, or a source-specific observation into a general law.
- Add `note` only for a consequential decision or ambiguity; do not attach boilerplate review prose to every sentence unless the actual item contract requires a rationale. When the item contract requests `rationale`, `translation_basis`, or `basis`, this genuine note is reused instead of an empty placeholder. If genuinely impossible, set `translation` to `null`, `status` to `untranslated`, and give a specific `reason`. Use `needs_review` with a reason when a translation exists but a named word, symbol, span, or relation still requires confirmation.

Apply each patch immediately:

```bash
python3 "$S/scripts/translation_workbench.py" apply \
  --work "$W" --output "$O" --patch "$W/patch_001.json"
```

Use a new patch filename for each batch. `apply` updates all actual outputs after every batch. Accepted sentences remain saved if another entry is rejected. On exit `2`, read `last_rejected.json`, repair only the listed IDs, and reapply; do not discard accepted work or repeatedly submit the same malformed patch.

Repeat `next` → patch → `apply` until no pending items remain. Under the 64-request/900-second budget, the first pass must cover the full requested translation; optional stylistic refinement comes afterward. Stable locators and coverage are already produced with each `apply`, so evidence work proceeds alongside the prose rather than as a separate exhaustive phase. A complete partial artifact after each batch is more valuable than a late, unaudited final response. Do not finish with only `audit.json`, `alignment.jsonl`, or a polished glossary while `bilingual.md` still contains untranslated source sentences.

### 4. Make one targeted verification and correction pass

After each apply, read only the concise new counts, rejected IDs, and newly introduced error-level findings in `audit.json`/`last_issues.json`; do not reopen unchanged warnings or retranslate accepted sentences without new evidence. Check:

- missing, unexpected, or duplicate paragraphs/sentences against the source-derived scope denominator (fresh XML reparsing, or the hash-checked prepared PDF inventory);
- protected-token rejection records;
- number, unit, and citation mismatches within the **same sentence**;
- missing or forbidden locked terminology;
- flagged negation, limitation, causal, concessive, or hedging cues;
- source extraction warnings and translator notes.

Inspect the shortest sufficient original sentence and, where needed, its paragraph or rendered source page. Submit a corrective patch for the affected sentence IDs. Warnings require a reasoned comparison, not automatic rewriting; a correct translation may use a different cue. Never suppress a check or claim that passing it proves semantic equivalence.

For PDF input, verify page images when reading order, equations, tables, or OCR affect the answer. OCR-derived or image-only unresolved text must remain marked for review. For XML, retain all requested inline markup and paths exactly through token restoration.

Only after every in-scope sentence has a defensible translation or an explicit unresolved status, read the saved `bilingual.md` once as the recipient, in paragraph order. Check actual target prose—not just issue counts—for omissions, unnatural clause order, broken paragraph flow, pronoun/antecedent mismatch, inconsistent terms or reference style, wrong numeric scope, and uncertain spans that were presented too confidently. Repair genuine defects with one ID-specific patch. This reader check is not a new deterministic gate and must not become repeated cosmetic review; if budget is tight, complete missing translation before polishing readable sentences.

### 5. Satisfy unusual contract fields and finalize

The workbench projects common output-contract fields automatically and validates declared types, including nullable arrays. It cannot infer an additional scientific question. If the actual case has unusual fields or asks questions beyond translation, write `/app/work/result_overrides.json` keyed by the exact contract names. Include minimal sufficient evidence locators and explicit uncertainty for every added answer. Missing required or answer/result/summary fields prevent `success`; they cannot be hidden by complete translation coverage. Overrides are only for task-specific fields: attempts to replace script-owned IDs, source/evidence arrays, translations, terminology, audit/coverage, changes, or computed status are rejected as errors, and the original deterministic values remain intact.

```bash
python3 "$S/scripts/translation_workbench.py" finalize \
  --work "$W" --output "$O" --overrides "$W/result_overrides.json"
```

`finalize` already runs the full audit and rewrites all outputs, so do not immediately repeat the same work with a second `audit` command. Run `audit` separately only when its nonzero shell status is specifically needed or when state was changed without finalization. Inspect `result.json` and `audit.json` rather than relying on the command's exit alone. Keep `status: partial` when required content is missing or errors remain, and identify exactly where a human can resume. Do not spend the final budget chasing low-value warnings while required sentences remain untranslated.

## Actual outputs

Every run writes under `/app/output`:

- `result.json`: all original contract fields and `case_id`, structured translation, honest status, sources, uncertainty, and change records;
- `bilingual.md`: the readable full translation, with sentence-level source/target alignment and XML paths or PDF pages—not a review ledger;
- `alignment.jsonl`: editable per-sentence records containing the same actual translations and stable IDs;
- `terminology.json`: terminology actually used and its notes/conflicts;
- `audit.json`: independent coverage denominator, missing IDs, check counts, and limitations.

No Office or slide preview is required for these text artifacts. Do not copy runtime outputs back into the Skill directory or include prepared answers in a submission.

## Dependencies and closest failure modes

Python 3.10+ suffices for XML. `pdftotext` is required for PDF text; `pdftoppm` and `tesseract` enable bounded, selected-page OCR fallback. Low-text selected pages that remain unresolved prevent `success`, as do graphic-only tables/formulae without text alternatives. Missing OCR tools, malformed XML, multiple unspecified sources, unreadable scans, and conflicting terminology produce explicit errors or review items rather than fabricated content. Full dependency, schema, timeout/page-cap, status, and recovery details are in [references/interface.md](references/interface.md).
