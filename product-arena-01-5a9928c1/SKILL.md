---
name: evidence-aligned-translation
description: Translate scientific XML/JATS or PDF literature into evidence-aligned bilingual output when a task requires a full document or explicit scope, stable paragraph/sentence correspondence, locked terminology, preserved inline formulas/references, and source paths or pages. Use for literature translation driven by case.json/task.md or equivalent files. Do not use for summary-only reading, unaligned general copyediting, or figure reproduction without translation.
---

# Evidence-aligned scientific translation

Produce a complete, literal bilingual translation for the **actual requested scope**, with stable evidence locators and explicit uncertainty. The workbench owns deterministic identifiers, source text, markup restoration, coverage accounting, and artifact assembly; the Agent supplies accurate translations and genuine ambiguity notes.

Read [references/interface.md](references/interface.md) before the first run. A clearly synthetic end-to-end invocation is in [references/example.md](references/example.md); never present it as an official case result.

## Non-negotiable rules

1. Read `/input/case.json`, `/input/task.md`, and the actual source files. The requested scope and original `output_contract` override defaults. Never infer scientific content from a filename, label, prior example, or domain expectation.
2. Translate rather than summarize. Preserve every requested paragraph, title, label, caption, table header/cell, formula/number, in-text citation, panel marker, condition, negation, qualification, causal/concessive relation, numeric value, and unit.
3. Lock one target per supplied term sense across titles, body, captions, tables, and conclusions. Do not silently resolve conflicting glossary targets.
4. Never alter deterministic source fields, IDs, coverage, evidence arrays, or computed status. Preserve every `[[Tnnn]]` token exactly once in its translated sentence (four or more digits are also valid when needed). Do not fabricate a value, reference, formula, page, XML path, translation, software state, or benchmark result.
5. Save value early and often. Do not postpone all translation until a final review. Do not build large repetitive review tables or reread the full paper after every batch.
6. Unreadable, absent, conflicting, and out-of-scope content are different states. Record the exact affected ID/location and reason. Never convert an untranslated or uncertain sentence into a confident factual result.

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

Review the supplied entries in `terminology.json`, then start translating promptly. Merge newly justified domain terms as they are encountered instead of pre-scanning the whole paper to build a perfect glossary. Do not delete supplied entries. Use `locked: true` only for a settled target; use `locked: false` and a note for a proposal requiring review. Later audits apply new terms retroactively, so repair earlier translations with patches instead of rerunning `prepare` (which resets state).

### 3. Translate the next pending batch

```bash
python3 "$S/scripts/translation_workbench.py" next --work "$W" --max-chars 10000
```

Read the emitted batch and save a JSON patch containing one entry per item. The batch supplies only relevant source sentences, paths, section context, locked `expected_terms`, unlocked `suggested_terms`, and protected-token previews. Long previews are truncated only for display; restoration uses the original map in `paragraphs.json`. Use `--max-chars 4000` for dense markup or difficult prose. Exit `3` means no pending items remain and is normal completion, including when explicitly `untranslated` items remain as located errors; it never by itself means `success`.

For each sentence:

- Translate the complete proposition in its section/paragraph context; consult `paragraphs.json` only when anaphora or cross-sentence structure requires it.
- Use every `expected_terms` target whose source occurs. Keep one translation per sense unless the source itself changes meaning; document any justified sense distinction.
- Keep every protected token unchanged and exactly once. Translate visible cross-reference text but not its protected tag attributes or reference number. Never manually reconstruct subscript, superscript, formula, or MathML content already hidden in a token. The apply validator also enforces legal nesting and source cross-sentence tag context; use `&lt;`/`&gt;` rather than adding raw `<`/`>` text.
- Preserve numeric precision and units, equation/panel numbers, citation markers, negation scope, uncertainty verbs, and logical relations. Do not turn “suggest” into a confirmed result or “not significant” into “no effect.”
- Add `note` only for a consequential decision or ambiguity; when the item contract requests `rationale`, `translation_basis`, or `basis`, this genuine note is reused instead of an empty placeholder. If genuinely impossible, set `translation` to `null`, `status` to `untranslated`, and give a specific `reason`. Use `needs_review` with a reason when a translation exists but requires confirmation.

Apply each patch immediately:

```bash
python3 "$S/scripts/translation_workbench.py" apply \
  --work "$W" --output "$O" --patch "$W/patch_001.json"
```

Use a new patch filename for each batch. `apply` updates all actual outputs after every batch. Accepted sentences remain saved if another entry is rejected. On exit `2`, read `last_rejected.json`, repair only the listed IDs, and reapply; do not discard accepted work or repeatedly submit the same malformed patch.

Repeat `next` → patch → `apply` until no pending items remain. Under the 64-request/900-second budget, prioritize complete source translation over optional embellishment. A complete partial artifact after each batch is more valuable than a late, unaudited final response.

### 4. Repair audit findings without expanding scope

After each apply, use the concise counts to repair rejected IDs and new error-level findings. Do not reread unchanged warnings or repeat a full manual review after every batch; reserve a single targeted warning review for finalization. Use `audit.json`/`last_issues.json` to locate relevant problems. Check:

- missing, unexpected, or duplicate paragraphs/sentences against the source-derived scope denominator (fresh XML reparsing, or the hash-checked prepared PDF inventory);
- protected-token rejection records;
- number, unit, and citation mismatches within the **same sentence**;
- missing or forbidden locked terminology;
- flagged negation, limitation, causal, concessive, or hedging cues;
- source extraction warnings and translator notes.

Inspect the shortest sufficient original sentence and, where needed, its paragraph or rendered source page. Submit a corrective patch for the affected sentence IDs. Warnings require a reasoned comparison, not automatic rewriting; a correct translation may use a different cue. Never suppress a check or claim that passing it proves semantic equivalence.

For PDF input, verify page images when reading order, equations, tables, or OCR affect the answer. OCR-derived or image-only unresolved text must remain marked for review. For XML, retain all requested inline markup and paths exactly through token restoration.

### 5. Satisfy unusual contract fields and finalize

The workbench projects common output-contract fields automatically and validates declared types, including nullable arrays. It cannot infer an additional scientific question. If the actual case has unusual fields or asks questions beyond translation, write `/app/work/result_overrides.json` keyed by the exact contract names. Include minimal sufficient evidence locators and explicit uncertainty for every added answer. Missing required or answer/result/summary fields prevent `success`; they cannot be hidden by complete translation coverage. Overrides are only for task-specific fields: attempts to replace script-owned IDs, source/evidence arrays, translations, terminology, audit/coverage, changes, or computed status are rejected as errors, and the original deterministic values remain intact.

```bash
python3 "$S/scripts/translation_workbench.py" finalize \
  --work "$W" --output "$O" --overrides "$W/result_overrides.json"
```

`finalize` already performs the complete audit and writes every artifact; do not run a redundant second full-document `audit` in the normal path. Inspect its returned counts, `audit.json`, and `result.json`. Use the standalone `audit` command only when a nonzero shell status is specifically needed or after changing state without finalizing. Keep `status: partial` when required content is missing or errors remain, and identify exactly where a human can resume. Do not spend the final budget chasing low-value warnings while required sentences remain untranslated.

## Actual outputs

Every run writes under `/app/output`:

- `result.json`: all original contract fields and `case_id`, structured translation, honest status, sources, uncertainty, and change records;
- `bilingual.md`: readable sentence-level source/target alignment with XML paths or PDF pages;
- `alignment.jsonl`: editable per-sentence records;
- `terminology.json`: terminology actually used and its notes/conflicts;
- `audit.json`: independent coverage denominator, missing IDs, check counts, and limitations.

No Office or slide preview is required for these text artifacts. Do not copy runtime outputs back into the Skill directory or include prepared answers in a submission.

## Dependencies and closest failure modes

Python 3.10+ suffices for XML. `pdftotext` is required for PDF text; `pdftoppm` and `tesseract` enable bounded, selected-page OCR fallback. Low-text selected pages that remain unresolved prevent `success`, as do graphic-only tables/formulae without text alternatives. Missing OCR tools, malformed XML, multiple unspecified sources, unreadable scans, and conflicting terminology produce explicit errors or review items rather than fabricated content. Full dependency, schema, timeout/page-cap, status, and recovery details are in [references/interface.md](references/interface.md).
