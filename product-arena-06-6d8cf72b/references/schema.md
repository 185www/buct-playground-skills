# Canonical schema and locator dictionary

## Files

- `source_index.json`: parser-owned inventory. Do not edit. It stores the actual case, source hashes, extracted metadata, original section order, blocks, and extraction issues.
- `notes.json`: Agent-edited canonical interpretation. Claims are the single source of scientific statements.
- `answer_patch.json`: task-specific projection into the original `output_contract`; `$use` references prevent repeated transcription.
- `result.json`: builder-owned final result. `notes.md` and `validation.json` are generated alongside it.

## `notes.json`

| Field | Type | Meaning |
|---|---|---|
| `case_id` | string/null | Builder synchronizes the actual case identifier. |
| `status` | string | Requested `success`, `partial`, `failed`, or `unable_to_determine`; builder downgrades success when errors remain. |
| `primary_source_id` | string/null | Required to select singular `paper_card` for multiple papers; otherwise use `paper_cards` or an explicit `$use:"paper_card:S001"`. |
| `paper_cards` | array | One `{source_id, scope, bibliography_overrides, bibliography_evidence}` per paper. Field content is derived from claims; overrides are evidence-anchored. |
| `section_notes` | array | One source-derived entry per section; never regenerate the denominator from claims. |
| `claims` | array | Atomic scientific statements with roles and evidence. |
| `concepts` | array | Searchable canonical terms, aliases, definitions, and related claims. |
| `question_answers` | array | Original questions, direct answers, claim references, answer status, and uncertainty; case-derived question IDs are a required denominator. |
| `conflicts` | array | Links to at least two conflicting claims; unresolved unless the source explains the difference. |
| `unreported` | array | Missing items with reason and actual searched blocks. |
| `uncertainty` | array | Additional task-level uncertainty, distinct from extraction and validation findings. |
| `change_records` | array | Real actions and timestamps; do not invent review events. |

## Bibliographic correction

Parser metadata is the default. For PDF front matter or a known extraction error, `bibliography_overrides` may contain only `title`, `authors`, `doi`, `journal`, and `year`. Any nonempty override requires `bibliography_evidence`, using the same anchor schema below. The projected card merges these reviewed values over parser defaults; `result.sources` retains the raw parser metadata for audit.

## Claim

Required: `claim_id`, `source_id`, `section_id`, `roles`, `text`, `basis`, and `evidence` for source-reported claims. Optional: `conditions`, `parameters`, and `search_terms`.

- `claim_id`: unique stable ID such as `C001`; other views reference this ID.
- `roles`: any of `research_question`, `objective`, `data`, `method`, `condition`, `result`, `conclusion`, `limitation`, `prerequisite`, `conflict`, `other`.
- `text`: one independently testable statement, including its subject, comparison/direction, and scope. Avoid merging two relations.
- `conditions`: only conditions attached by the evidence; do not import conditions from another specimen, panel, or paper.
- `basis`: `source_reported` or `agent_inferred`. Inferences remain explicitly inferential in `text`.
- `parameters`: optional array of `{name, value, unit}`; preserve signs, decimal places, uncertainty, and statistics.
- `evidence`: array of minimal sufficient anchors defined below.

## Evidence anchor

```json
{
  "source_id": "S001",
  "block_id": "S001-B00042",
  "quote": "Contiguous original text at this block",
  "pdf_page": 5,
  "xml_path": "article[1]/body[1]/sec[3]/p[2]",
  "row_index": 3,
  "column_index": 2
}
```

`block_id` and `quote` are mandatory. `source_id`, `section_id`, `pdf_page`, `xml_path`, `row_index`, and `column_index` are checked against the anchored block when supplied. A claim and its evidence must belong to the same source. Normally a claim also has an anchor in its own section, but cross-section tables, definitions, and supporting statements are allowed when they support the whole claim; having only cross-section anchors produces a review warning rather than an error. Parser-known page, section, path, row, and figure/table labels are automatically added to final evidence views when omitted. Quotes remain in the original language. Whitespace and Unicode compatibility normalization are used only for matching; the saved quote is unchanged. Use the shortest contiguous span that supports the claim, normally a clause or sentence rather than an entire section. Multiple claims may share a block with different exact quotes.

For XML tables, a `table_row` block contains `row_index`, `cells`, and `column_headers`. A column-specific quote must match that cell. Rowspan/colspan layout is not geometrically reconstructed; inspect the rendered original when a grid is ambiguous.

## Section note

```json
{
  "source_id": "S001",
  "section_id": "S001-SEC004",
  "claim_ids": ["C007", "C008"],
  "summary": "Optional concise synthesis subordinate to the original section",
  "transition_from_previous": "Specific logical handoff, or null",
  "status": "read",
  "exclusion_reason": null
}
```

Allowed statuses are `read`, `partially_read`, `not_read`, and `excluded`. References and administrative sections are initially excluded with a reason. Task-scoped exclusions must identify the actual task boundary. An empty section note is not evidence that a section is unimportant.

## Question answer

```json
{
  "question_id": "Q001",
  "question": "Original question",
  "answer": "Direct response with conditions",
  "claim_ids": ["C007"],
  "evidence": [],
  "status": "answered",
  "uncertainty": null
}
```

Use direct evidence only for an answer not represented by a claim; otherwise use claim IDs. Preserve every case-derived `question_id` without deletion, renumbering, or duplication; additional task-file subquestions receive new stable IDs. Identity is checked by ID, so clarified display wording is allowed when meaning is unchanged. Allowed statuses are `answered`, `partially_answered`, `unable_to_determine`, and `not_answered` (`unanswered` and `success` remain accepted legacy inputs). `unable_to_determine` and `not_answered` require a reason. An absent value belongs in `unreported`, not in a fabricated zero or null-valued scientific assertion.

## Concept

`{concept_id, canonical_name, aliases, definition_claim_id, related_claim_ids, search_terms}`. Aliases support retrieval, not automatic specimen merging. Similar names with unresolved identity stay separate.

## Projection

Common result fields are filled automatically only when empty. `$use` can reference a canonical view (`paper_card`, `paper_cards`, `paper_card:S001`, `section_notes`, `claims`, `concepts`, `task_response`, etc.) or a specific stable ID. `{ "$use":"C001", "field":"text" }` selects one field. The final result preserves every original contract field and normally adds runtime provenance required by the task. If the root schema has `properties` and `additionalProperties: false`, undeclared runtime fields are omitted from both initial and final `result.json`; `validation.json` retains status and findings. Declared primitive/container types and required empty fields are validated; runtime list metadata is wrapped as `{ "items": [...] }` only when the contract explicitly declares an object.
