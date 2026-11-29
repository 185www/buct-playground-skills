---
name: evidence-citation-sync
description: >-
  Evidence-bound reference and citation management for real manuscripts and libraries. Use for citation insertion or relocation, numeric renumbering, cross-reference and bibliography synchronization, BibTeX/RIS/EndNote/CNKI/CSL-JSON deduplication, GB/T 7714—2015 or APA 7 formatting, DOI metadata checks, and claim-to-source consistency review. Also trigger for 参考文献去重、引用插入、编号重排、正文与文末文献同步、来源核验. Reads actual inputs and preserves provenance rather than guessing from labels or titles.
---

# Evidence Citation Sync

Produce an editable revised manuscript, a synchronized bibliography, and an auditable `result.json`. Deterministic parsing, identity grouping, numbering, format projection, and structural audits belong to the scripts. Claim support and ambiguous version relations require source reading by the Agent.

## Non-negotiable rules

1. Read `/input/task.md`, `/input/case.json`, and the actual materials first. The case's requested scope, audience, style, output fields, and editing limits override every default here. Perform only requested text changes, but complete all requested citation actions across body text, captions, appendices, and the bibliography.
2. Never invent a reference, DOI, author, year, page range, source quotation, verification result, or scientific claim. A DOI with valid syntax is not thereby a real DOI. Metadata agreement alone does not establish claim support.
3. Preserve the original files. Do not silently delete an unmatched citation or bibliography entry. Different DOIs, missing identity evidence, and preprint/formal-version pairs remain separate unless the supplied evidence or task explicitly supports merging.
4. Put each citation at the sentence or clause it supports, not automatically at paragraph end. Record the smallest sufficient source quotation and locator for each inserted or semantically reviewed citation.
5. Save an honest partial result early. Do not hide errors or convert an unreviewed citation into a verified one to obtain a green check.

## 1. Inventory and initialize

```bash
S=/skills/weekly-skill
python3 "$S/scripts/refgate.py" inspect \
  --case /input/case.json --input-dir /input \
  --work /app/work --output /app/output
```

This writes an initial partial `/app/output/result.json` before parsing, then creates:

- `/app/work/inventory.json`: actual files, selected manuscript, reference-section boundaries, original citations and entries, warnings;
- `/app/work/records.md`: compact record list with stable `Rxxxx` IDs;
- `/app/work/records.json`: canonical fields plus original field mappings and source locations;
- `/app/work/dedup.json` and `review_queue.json`: automatic exact-identity groups, review-only candidates, and existing citation contexts;
- `/app/work/manuscript_source.txt`: searchable text extracted from the actual manuscript.

If selection is ambiguous, inspect `task.md` and rerun with `--manuscript RELATIVE_PATH`; use repeatable `--library RELATIVE_PATH` for explicit libraries. Do not choose by a misleading domain label. For damaged or unsupported files, retain the partial result and distinguish missing material, parse failure, and unsupported format.

Read the compact JSON/Markdown reports rather than repeatedly printing entire libraries. For source PDFs, use the available PDF text tool and save text under `/app/work/sources/`; retain PDF page numbers. Use rendered page inspection when the text layer is incomplete. Do not treat a generated text file as an independent source—it is only a view of the named PDF.

## 2. Decide identity and claim support

Read `/skills/weekly-skill/references/decisions.md` and write `/app/work/decisions.json`.

- Automatic merges are limited to a shared valid DOI, or exact normalized title plus identical first author and identical nonempty year. Review all conflicts. Use `merges` only with a reason; use `decision: "keep_separate"` to override an automatic group.
- Resolve old bibliography labels through DOI/key/corroborated metadata. Use `reference_map` when automatic mapping is wrong; never force a match to make the bibliography shorter.
- Use `insertions` with an exact unique `anchor`, supplied `records`, a `claim`, and `evidence` containing both `source` and `locator`, plus a contiguous `quote`. Their cited `records` automatically scope `evidence.record_ids`. The script rejects a quote absent from the readable declared source; for a multi-record library it checks only the selected records. `source_not_machine_readable` remains explicitly unverified, while `source_missing` is not substantive evidence.
- Use `citation_reviews` for existing claims. Verdicts should be `supports`, `partially_supports`, `contradicts`, `not_relevant`, or `uncertain`, with a rationale and evidence. Bind multi-work reviews with `evidence.record_ids` drawn only from that citation's source records; for a legacy work without records, use its cited `evidence.work_ids`. For a marker citing exactly one work, an omitted binding is inferred and persisted as `inferred_single_cited_work`, so a complete normal review is not rejected merely for omitting redundant IDs. A review anchor must identify exactly one final citation; otherwise use a stable `citation_id` from a prior apply audit or explicitly set `apply_to_all` when the same review truly covers every match. Partial, contradictory, irrelevant, and uncertain verdicts remain visible and force an uncertainty status.
- Use `text_edits` and `removals` only for requested, exact, reasoned changes. To convert an author-date or unsupported marker, replace that exact marker with `{{cite:R0001}}` in a reasoned text edit. Do not edit the rebuilt reference section directly.
- Select `numeric-bracket`, `numeric-superscript`, or `author-date` only as the task requires. Built-in bibliography projections are `gbt7714` and `apa7`; for another specified style, select `custom` and supply a reasoned `format_overrides` entry for every included work, using only supplied metadata.
- `bibliography.include` defaults to `cited`. Use `all` only when the task requires uncited entries. Emptying a formerly nonempty bibliography requires explicit `allow_empty: true` and task support.

If DOI metadata verification is requested and network access is available, run it **before apply**, preferably only for relevant records:

```bash
python3 "$S/scripts/refgate.py" verify --work /app/work \
  --record-id R0001 --record-id R0002 --deadline 45
```

This optional Crossref check has an overall time budget and saves after every record. It verifies resolution/metadata only, never semantic support. Network failure, an unresolved DOI, a missing title, and a title mismatch are distinct states. Read `verification.json`; do not claim verification when it was not run.

## 3. Apply and checkpoint the actual deliverables

```bash
python3 "$S/scripts/refgate.py" apply \
  --case /input/case.json --work /app/work --output /app/output \
  --decisions /app/work/decisions.json
```

The command writes:

- `manuscript.md`, `manuscript.txt`, or `manuscript.docx` (matching the input family; DOCX also receives a Markdown inspection copy);
- `references.md`, `references.json`, and `references.bib` (structured records are retained even when a legacy raw entry cannot be exported to BibTeX);
- `audit.json` and `evidence.md` with old→new numbers, per-occurrence source mapping, semantic status, metadata conflicts, warnings, and changes;
- a contract-aware `result.json` checkpoint. Blank required fields keep it `partial` until the Agent fills them.

An apply exit code of 2 means actual errors are recorded; inspect `audit.json`, repair the specific decision, and rerun. Never bypass an unresolved citation by deleting its text or dropping its reference. The final audit checks both directions: every cited work has a marker, every number has an entry, first-appearance numbering is ordered, and no temporary tokens remain.

For DOCX, the script re-reads the generated ZIP/XML and compares its text with the intended result. Numeric superscript becomes real Word run formatting. Existing namespace prefixes, including those named by `mc:Ignorable`, are retained. When LibreOffice and `pdftoppm` are available, a full PDF and first-page PNG preview are generated; if they are unavailable or fail, the output says so. Inspect the real preview, including a reference page in the PDF. Headers, footnotes, endnotes, comments, and text boxes require separate review if present.

## 4. Fill the original output contract and finalize

Inspect `case.output_contract` directly. Write `/app/work/result.draft.json` with **every declared field**, using the required data types and the actual generated content or artifact references requested by that schema. Do not assume that a path is acceptable when the contract asks for embedded text or structured objects. `case_id`, status, source records, uncertainties, change records, file hashes, and standard provenance fields are managed by the script, but case-specific fields must be substantive.

```bash
python3 "$S/scripts/refgate.py" finalize \
  --case /input/case.json --work /app/work --output /app/output \
  --draft /app/work/result.draft.json
```

Before finishing, independently compare the original task and inventory with the final artifacts:

1. Every requested section and citation point is covered; every original reference is mapped, merged with a reason, retained as cited/uncited, or explicitly excluded under the task.
2. Every number is continuous and synchronized; repeated works share one identity; no conflicting DOI was merged by title alone.
3. Each inserted or reviewed claim has an exact source locator and an honest verdict. Unsupported claims and metadata gaps remain visible.
4. The final manuscript is editable, all contract fields have the declared types, and all reported files exist. `complete_with_uncertainty` is valid only when the listed uncertainties are real and specific; fatal errors mean `partial`.

If time is short, preserve the applied manuscript and references first, then complete the contract draft and targeted reviews. Do not spend the remaining budget on large repeated dumps or ornamental reports.

## Minimal example and maintenance

See `references/example.md` for a clearly labelled synthetic input, decision file, invocation, and illustrative output. See `references/method.md` for algorithms, dependencies, supported boundaries, failure handling, and self-checks. The submission contains no official case, whiteboard, prepared answer, credentials, or benchmark score.
