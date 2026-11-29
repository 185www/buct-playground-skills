# Draft schema 1.2

The initializer creates `/app/work/draft.json`. Keep one JSON object with the following fields. The builder normalizes and validates list fields; malformed types make the result partial rather than authorizing an unverified manuscript.

## Top-level fields

| Field | Type | Meaning |
| --- | --- | --- |
| `schema_version` | string | Use `"1.2"`; the 1.0/1.1 record layouts remain readable. |
| `mode` | string | `generate`, `revise`, `rewrite`, or another accurate operation label. Revision-like modes require before/after changes. |
| `language` | string | Primary language/locale, such as `en-US` or `zh-CN`. |
| `citation_style` | string | `numeric`, `author-year`, `pandoc`, or `none`. |
| `target_source_ids` | string array | Actual target/source paper IDs from the independent source inventory. |
| `manuscript` | document object | Primary editable manuscript with internal evidence markers. |
| `variants` | object | Optional parallel documents keyed by labels such as `en`, `zh`; labels must be unique after filename sanitization and cannot be `manuscript`. |
| `claims` | object array | Typed atomic propositions and their evidence. |
| `references` | object array | Verified bibliographic metadata and source identity. |
| `related_work_groups` | object array | Route/problem-based organization and shared comparison dimensions. |
| `gaps` | object array | Scoped limitation-derived gaps. |
| `contributions` | object array | Contributions aligned to target evidence. |
| `source_decisions` | object array | Cite/target/exclude/instruction/unreadable decision for every inventoried source. |
| `changes` | object array | Actual generation or revision records. |
| `uncertainties` | object array | Material gaps, conflicts, extraction issues, and human-confirmation items. |
| `additional_sources` | object array | Optional actually retrieved sources; IDs must not collide with inventory IDs. |
| `result_overrides` | object | Truthful values only for case-specific output_contract fields without a canonical projection. |

## Manuscript documents

A document has `title` (string, possibly empty) and `sections` (array). Each section has a unique `id`, `heading`, and `paragraphs`. Each paragraph has:

- `id`: unique identifier matching `[A-Za-z][A-Za-z0-9_-]{0,63}`;
- `role`: `background`, `related_work`, `gap`, or `contributions` for required components;
- `text`: paper-ready prose with internal markers;
- `group_id`: required for a grouped related-work paragraph.

Markers are `[[claim:C001]]`, `[[gap:G001]]`, and `[[contribution:K001]]`. The corresponding record's `statement` must be an exact clause in the marked primary-manuscript paragraph. Unknown or orphan markers are errors; they are not silently removed from an allegedly complete result. The builder preserves every section and paragraph in both clean `manuscript.md` and structured `manuscript.json`; paragraph IDs, roles, and group IDs remain editable in the JSON artifact.

Example:

```json
{
  "id": "P001",
  "role": "background",
  "text": "The evaluated method assumes sentence-level retrieval. [[claim:C001]]"
}
```

## Claims and evidence

Each claim requires `id`, `type`, `statement`, `reference_keys`, `evidence`, and `basis_claim_ids` where applicable. IDs use the same identifier grammar as paragraph IDs.

| Type | Use | Required support |
| --- | --- | --- |
| `external_fact` | Paraphrase of another work | Adjacent reference and direct actual-source evidence |
| `external_limitation` | Explicit limitation or carefully scoped coverage limitation | Adjacent reference and direct evidence; inference fields if inferred |
| `target_method` | What the target paper actually does | Direct evidence from a declared target source |
| `target_result` | Actual target-paper empirical/theoretical result | Direct target-source evidence; no abstract-only precise result |
| `synthesis` | Cross-work comparison or integration | At least two distinct `basis_claim_ids`; references are inherited from basis claims |
| `author_proposal` | Proposed present work without a claimed completed result | No fabricated evidence; contributions claiming completion still need target claims |

Set `support` to `inference` only when the proposition is an inference, and then provide non-empty `scope` and `qualifier`. Direct claims may set `support` to `direct` or omit it.

An evidence object supports these fields:

```json
{
  "source_id": "S003",
  "quote": "Shortest sufficient verbatim source passage.",
  "page": 4,
  "section": "3.2 Evaluation",
  "lines": "18-24",
  "table": "Table 2",
  "row": "Exact row label",
  "column": "Exact column label"
}
```

Use physical PDF `page` whenever page files exist. For plain text, use `section` and/or one-based `lines`. The excerpt is matched after Unicode NFKC and whitespace normalization at the declared locator. Empty/unreadable text fails closed. A supplied section/table/row/column label must occur at that locator. Numeric table claims require row and column labels. Direct numeric mismatches and multi-source citation scope additionally produce non-blocking review warnings; equivalent ordinary numeric notation is normalized, and neither warning alone changes a valid draft to partial. These checks establish text identity, location, and review priorities, not semantic entailment.

## References

Each reference requires:

- `key`: stable citation key matching `[A-Za-z0-9_.:-]{1,96}`;
- `source_id`: actual inventory/additional-source identity;
- `title`: exact supplied title;
- `authors`: array of exact author strings;
- `year`: supplied year string;
- `venue`: supplied journal, conference, repository, or other source;
- `entry_type`: actual BibTeX type when known, otherwise `misc`;
- optional `doi`, `url`, `metadata_source_ids`, and `metadata_note`.

Do not complete missing metadata from memory. A source marked `exclude`, `instruction`, or `unreadable` cannot simultaneously be cited as evidence.

## Related-work groups

Each group has:

- `id`, `label`, and `rationale`;
- `organizing_dimension`, such as `problem_setting`, `method_route`, or `technical_assumption`;
- `reference_keys` and `claim_ids`;
- `comparison_dimensions`: at least two shared dimensions, normally selected from task assumptions, method route, data, evaluation, and limitations.

A group containing multiple references needs a `synthesis` claim based on at least two claims in that same group, and their citations must cover at least two references in the group. Two claims about one work do not pass as cross-work comparison. A one-work group remains possible but must not be described as a consensus.

## Gaps

Each gap has `id`, `statement`, `basis_claim_ids`, `scope`, `importance`, and `addressed_by_contribution_ids`. At least one basis claim must be or recursively depend on `external_limitation`. At least one existing contribution must address the gap, and gap/contribution links must be reciprocal. Scope should name the reviewed/supplied evidence set or the precise task conditions. Do not infer field-wide absence from a finite corpus.

## Contributions

Each contribution has:

- `id`, `kind` (`method`, `empirical`, `theoretical`, `dataset`, `resource`, or `analysis`), `statement`, and `scope`;
- `evidence_claim_ids`: actual target claims;
- `gap_ids`: addressed gap IDs;
- `section_refs`: actual target-paper sections;
- `artifact_refs`: actual figures/tables when applicable.

An empirical contribution requires `target_result`. Numeric or comparative wording cannot be supported only by `target_method` or `author_proposal`. Keep the measured task, data, comparator, metric, units, and scope in the statement.

## Source decisions and coverage

Each decision has `source_id`, `decision`, `reason`, and optional `access_scope` (`full_text`, `abstract_only`, `metadata_only`, `ocr`, `unreadable`, `missing`, or `needs_ocr`). Every independently inventoried source needs a decision. `access_scope` can narrow actual access but cannot upgrade an unreadable/metadata-only source; only `register-text` can register a real new extraction.

## Changes, uncertainties, and additional sources

A change record normally contains `type`, `before`, `after`, `reason`, and optional `claim_ids`. Do not invent an edit history. An uncertainty normally contains `kind`, `message`, optional `source_ids`, and `location`; distinguish `material_gap`, `conflict`, `human_confirmation`, `extraction`, `contract`, and `validation` where useful.

An additional source must have a new `id`, actual `url` or path, extraction status, and a `text_path` inside `/app/work` when used for exact evidence. Save the retrieved original text before citing detailed findings. Additional sources cannot replace inventoried identities.

## Output projection

The builder recognizes canonical manuscript, introduction, related work, evidence, sources, references, groups, gaps, contributions, uncertainties, changes, artifacts, audit, coverage, language, style, counts, and status fields, including nested JSON-schema properties. String-valued gap/contribution fields receive clean manuscript prose; other canonical string projections use readable evidence/group/source/reference/coverage/audit text rather than a JSON wrapper. Array projections retain structured records or declared string items. An object-valued manuscript receives the complete `title`/`sections` document tree. Language-specific manuscript fields route to a matching text or structured variant. Unknown required fields need truthful `result_overrides` values. Under `additionalProperties: false`, undeclared override keys are removed and reported; only the runtime-required top-level `case_id` is retained as an exception.

A complete result requires all four non-empty manuscript roles, target source identity, non-empty claims/references/groups/gaps/contributions, valid evidence links and metadata, complete source decisions, and no errors. Warnings and documented uncertainties remain visible. Mechanical validation never sets `semantic_correctness_proven` to true.
