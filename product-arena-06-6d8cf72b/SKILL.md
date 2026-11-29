---
name: evidence-led-literature-notes
description: Convert real scientific PDF, JATS XML, HTML, Markdown, text, or CSV materials into chapter-aligned, searchable literature notes and task answers with minimal verbatim evidence anchors. Use when asked to read papers, summarize by original sections, create structured paper cards, extract research questions/data/methods/findings/limitations, answer paper questions with citations, reconcile terminology, or preserve source conflicts and unreported items. Supports multiple papers without merging specimens or conditions.
---

# Evidence-led literature notes

Produce reusable notes whose structure follows the paper, not a generic abstract template. The canonical object is `/app/work/notes.json`; every scientific statement is written there once as a claim and reused by chapter notes, paper cards, and answers. The supplied script owns parsing, projection, deterministic metadata, validation, and final artifact writing.

## Runtime contract

At evaluation, this Skill is `/skills/weekly-skill`. Original inputs are `/input/case.json`, `/input/task.md` (or the task file identified by the case), and the actual source materials. Read the actual files; filenames and domain labels are not evidence. Work only under `/app/work` and write final artifacts under `/app/output`.

Required final artifacts:

- `/app/output/result.json`: actual `case_id`, every original `output_contract` field, the task answer, sources, honest status, uncertainty, and change records.
- `/app/output/notes.md`: editable, searchable, chapter-aligned notes generated from the canonical claims.
- `/app/output/validation.json`: actual machine checks and their scope; warnings are not concealed.

Do not use prepared answers. Do not invent paper metadata, values, software state, test results, or benchmark scores. Never silently discard a contradiction, negative result, limitation, or condition.

## Bounded workflow

Set `S=/skills/weekly-skill` (or the actual Skill root in local use). Keep individual tool returns bounded; never print the whole source index or a whole table by default.

### 1. Read the task and initialize once

Read `task.md` and `case.json`, especially the requested scope, questions, languages, and `output_contract`. Then run:

```bash
mkdir -p /app/work /app/output
python "$S/scripts/notes.py" init --input /input --work /app/work --output /app/output
python "$S/scripts/notes.py" outline --work /app/work
```

`init` writes a usable partial `result.json` immediately, plus a source-derived checklist containing every detected section. Do not rerun it with `--force` after editing notes. If a source fails, continue with readable sources and preserve the failure in status and uncertainty.

### 2. Read by original section, not by generic summary category

Use the section IDs from `outline` in their original order. Read the requested scope first, then the remaining research sections needed for a complete card.

```bash
python "$S/scripts/notes.py" read --work /app/work --source S001 --section S001-SEC003 --max-chars 12000
python "$S/scripts/notes.py" read --work /app/work --source S001 --section S001-SEC003 --after S001-B00020 --max-chars 12000
python "$S/scripts/notes.py" search --work /app/work --source S001 --query "exact term" --limit 6
```

Use `search` only for targeted questions or cross-checks. Read the full anchored block before copying a quote. If a read returns `continuation`, repeat with its `--block` and `--char-offset`; if it returns `next_block_id`, use `--after`. If an outline is truncated, use its `--source` and `--after-section` continuation. Neither interface requires bypassing the output bound. For multiple papers, keep `source_id`, specimens, batches, experimental conditions, and numerical values separate unless the source explicitly establishes identity. If the contract requests singular `paper_card`, set top-level `primary_source_id` from the task’s actual primary paper or use `$use:"paper_card:S001"`; use `paper_cards` for a multi-paper array. Never choose a primary paper merely from filename order.

### 3. Write canonical claims and update the chapter checklist

Edit `/app/work/notes.json`; do not edit `source_index.json`. Fill `section_notes` in place, retaining every `source_id`, `section_id`, and source-derived order. Each section must be `read`, `partially_read`, or `excluded` with a specific `exclusion_reason`. Give `transition_from_previous` only when a real logical handoff is visible; do not repeat a template sentence.

Each important question, datum, method condition, result, conclusion, prerequisite, and limitation becomes one atomic claim:

```json
{
  "claim_id": "C001",
  "source_id": "S001",
  "section_id": "S001-SEC004",
  "roles": ["result"],
  "text": "One independently checkable statement with its population/scope and direction.",
  "conditions": ["Only conditions attached to this result by the source"],
  "basis": "source_reported",
  "parameters": [{"name": "metric or parameter", "value": "verbatim value", "unit": "verbatim unit"}],
  "evidence": [{
    "source_id": "S001",
    "block_id": "S001-B00042",
    "quote": "Shortest sufficient contiguous original text, copied verbatim",
    "pdf_page": 5,
    "row_index": 3,
    "column_index": 2
  }],
  "search_terms": ["original term", "abbreviation"]
}
```

Use `basis="source_reported"` for source statements and `basis="agent_inferred"` for a clearly labelled inference. An inference must not be phrased as an author finding. A source-reported claim needs evidence. Preserve qualifiers, comparison target, sign, unit, uncertainty/statistics, and sample or model scope. Use two claims rather than joining two independent relations with “and”.

For a numeric table cell, bind the exact `table_row` block and, when available, `row_index` and `column_index`. The quote must lie in that cell, not merely somewhere in the table. For a PDF table, render and inspect the page; do not assume a value’s row or column from text order. Normally anchor a claim in its own source section, but a result may legitimately depend on a table or definition indexed in another section. Such cross-section evidence remains valid when the quotes support the whole claim; a location-only mismatch is a review warning, not an automatic downgrade. Evidence from a different `source_id` than the claim is still an error.

Add each claim ID to its source-aligned `section_notes[].claim_ids`. Assign roles from `research_question`, `objective`, `data`, `method`, `condition`, `result`, `conclusion`, `limitation`, `prerequisite`, `conflict`, or `other`. Record author-stated limitations as source-reported claims; label any reviewer-inferred limitation as an inference.

Create searchable `concepts` with stable `concept_id`, canonical name, aliases/abbreviations, a definition claim, related claim IDs, and search terms. Merge only genuine concept synonyms; do not merge same-named specimens, batches, or test conditions.

### 4. Save a substantive version early, then improve in small batches

After the core research sections, main findings, limitations, and current answers are present, run:

```bash
python "$S/scripts/notes.py" build --work /app/work --output /app/output
```

Then improve 3–5 claims or one question group at a time, updating `notes.json` and rebuilding after each batch. Do not leave all answer writing until the final step. Avoid repeated full-document reviews and large audit tables; they consume the fixed request/time budget without adding evidence.

### 5. Answer through claim references

Update `question_answers` in `notes.json`: preserve every case-derived `question_id` and its source question, give a direct answer, set `claim_ids`, and use `status="answered"`, `"partially_answered"`, or `"unable_to_determine"`. Do not delete, duplicate, or renumber case questions. Additional subquestions found in `task.md` may be appended with new stable IDs; no case questions means an empty denominator, not an invitation to invent questions. Display wording may be clarified without changing the original meaning, while identity is checked by `question_id`. If unanswered, give the searched locations and reason in `uncertainty`; “not reported”, “no statistically significant effect”, and “no effect” are not interchangeable. `not_answered` and `partially_answered` prevent final success. A fully searched, reasoned `unable_to_determine` is a valid outcome; top-level `notes.status="unable_to_determine"` is preserved when no errors remain. Empty `conflicts` and `unreported` arrays are valid and must not be filled artificially.

For a genuine inconsistency, create separate claims for each source statement and a `conflicts` entry linking at least two claim IDs. Use `status="unresolved"` unless the source itself explains the discrepancy; never choose the convenient value. Put genuinely absent items in `unreported` with `item`, `reason`, and `searched_blocks`.

### 6. Project into the actual output contract

Inspect every field in `case.json.output_contract`. Put task-specific content into `/app/work/answer_patch.json`; unknown fields must not be guessed. Common empty contract fields (`paper_card`, `section_notes`, `knowledge_points`, `question_answers`, `conflicts`, `sources`, and their documented aliases) are projected automatically. Other fields should be supplied explicitly or with a `$use` reference:

```json
{
  "paper_card": {"$use": "paper_card"},
  "section_notes": {"$use": "section_notes"},
  "question_answers": {"$use": "task_response"},
  "main_result": {"$use": "C001", "field": "text"}
}
```

`$use` also accepts `paper_cards`, `paper_card:S001`, `sections`, `claims`, `concepts`, `answers`, `conflicts`, `unreported`, a `claim_id`, `concept_id`, `question_id`, or `conflict_id`; `field` is optional. Direct task-specific fields remain allowed. The builder owns `case_id`, status, sources, uncertainty, artifacts, and change records and adapts them to declared contract types. When the root JSON Schema sets `additionalProperties: false`, both initial and final `result.json` omit every undeclared runtime field, including on failure; status and diagnostics remain available in `validation.json`. Parser-extracted bibliography is the default single source. For a PDF or extraction error, correct only `title`, `authors`, `doi`, `journal`, or `year` through the paper card’s `bibliography_overrides` with `bibliography_evidence`; do not replace metadata through an unanchored ad hoc query.

The builder checks final contract types and required empty fields as well as evidence anchors. Numeric tokens in result/data claims, chapter summaries, and answers must occur in their bound evidence; an unsupported answer number is an error, not a stylistic warning.

### 7. Verify figures and difficult extraction only when needed

For figure-only values, superscripts, equations, scanned pages, suspicious reading order, or table row/column uncertainty:

```bash
python "$S/scripts/notes.py" render --work /app/work --source S001 --page 5
python "$S/scripts/notes.py" ocr --work /app/work --source S001 --page 5 --language eng
```

Inspect the rendered image with the available image/OCR tool. OCR is optional and page-specific; if unavailable or uncertain, retain a partial result and identify the page. When a page touches multiple sections, `ocr` requires `--section S001-SECxxx`; use only the verified relevant passages rather than attributing the whole page indiscriminately. Do not bypass encryption or permissions. Compare extracted symbols and numbers with the page image before making a strong claim. No figure reproduction is required unless the actual task requests it.

### 8. Finalize without a repair loop

Run `build` and inspect `validation.json`. Correct each actionable anchor/type/coverage error once, then rebuild. Unread/partially read sections and unattempted/partially answered questions are errors and prevent success. Warnings require scientific judgment, not automatic text manipulation. A numeric warning means the value is absent from its **bound** evidence; checking whether it appears elsewhere in the paper is not a fix. Direct answer-patch numbers are checked against canonical or direct answer evidence too. If time or evidence is insufficient, set `notes.json.status="partial"` and preserve exact remaining limits. Use `"success"` only when the requested scope is covered and no validation errors remain.

Finish with a short response identifying the case, status, `result.json`, `notes.md`, and unresolved issues. Do not claim a local check predicts a platform score.

## Failure handling

- **Missing materials:** preserve `case_id`, set `failed` or `partial`, identify the missing input and the manual handoff point.
- **Encrypted/permission-limited file:** do not circumvent access controls; report the source and continue with authorized materials.
- **Scanned or low-text pages:** render only relevant pages; OCR when available, visually verify symbols, and retain OCR uncertainty.
- **Two-column disorder:** compare the rendered page; prefer publisher XML when supplied. Do not join unrelated columns into a claim.
- **Overlong paper:** process source-derived sections in bounded batches and rebuild after each completed batch; never silently truncate the requested scope.
- **Missing figure/formula/table text:** report the locator and inspect the rendered page; do not infer values from nearby text.
- **Non-Chinese source:** follow the requested output language while keeping evidence quotes in the original language.
- **Invalid notes or unresolved `$use`:** the builder still saves partial artifacts and records errors; fix the canonical file rather than editing generated output.

## Dependencies and scope

Python 3.10+ standard library handles XML/text indexing, construction, Markdown generation, and validation. `pdftotext`/`pdfinfo` and `pdftoppm` (Poppler) are used when present; `pypdf` is an optional PDF extraction fallback, and `tesseract` is an optional OCR engine. No network, personal files, or manual installation step is required for XML/text use. PDF coordinates and visual semantics require human/Agent inspection; machine validation does not prove semantic completeness. See `references/schema.md`, `references/method.md`, and `examples/minimal.md`.
