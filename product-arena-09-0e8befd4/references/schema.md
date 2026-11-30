# Field dictionary and serialization contract

All files are UTF-8 JSON. The internal representation below is an evidence workbench, not a substitute for the case's original `output_contract`. `result-draft.json` performs the final case-specific projection.

## `claims.json`

Top level: `{"claims": [CLAIM, ...]}`. Claim IDs are unique, stable strings such as `C001`; once cited by an answer or coverage item, do not silently renumber them.

| Field | Type | Meaning |
|---|---|---|
| `id` | string | Stable claim identifier. |
| `statement` | string | One independently testable scientific assertion, including essential qualifiers and numerical results. |
| `subject` | string/object/list | Exact experimental or conceptual subject; do not merge specimens, groups, or conditions merely because names match. |
| `predicate` | string | A controlled relation code from the vocabulary below. |
| `predicate_verbatim` | string | Source-faithful relation wording; required when `predicate` is `other`. |
| `object` | string/object/list/null | Object, comparator, measured value, or outcome. Keep direction intact. |
| `support_status` | string | `supported`, `inferred`, `contradicted`, or `not_reported`. |
| `qualifiers` | object | Population, sample/specimen/batch, exposure/intervention, comparator, outcome, time, location, conditions, method, statistical scope, modality and limitations as applicable. Explicit `{}` is recommended when none apply; omission remains accepted for a simple unqualified claim. |
| `evidence` | array | Minimal evidence items defined below. Empty only for a properly documented `not_reported` item. |
| `numeric_bindings` | array | One entry per distinct number occurring in `statement`, `subject`, `object`, or `qualifiers`; empty for nonnumeric claims. Explicit `[]` is recommended, while omission remains accepted for a nonnumeric claim. |
| `confidence` | object | `level`: `high`, `moderate`, or `low`; `basis`: concrete evidentiary reason, not an unsupported self-score. |
| `semantic_review` | object | Mandatory scientific review fields defined below. |
| `absence_scope` | string | Required for `not_reported`: exactly which supplied material and requested concept were searched. |
| `search_trail` | array | Required for `not_reported`: actual queries/locations checked; negative search results do not prove physical absence. |
| `uncertainty` | string | Optional claim-specific unresolved issue. |

### Controlled predicate vocabulary

`has_value`, `compared_with`, `no_significant_difference`, `increases`, `decreases`, `associated_with`, `correlated_with`, `causes`, `predicts`, `uses_method`, `has_sample_size`, `has_p_value`, `has_interval`, `includes`, `part_of`, `located_in`, `interacts_with`, `binds_to`, `inhibits`, `activates`, `expresses`, `precedes`, `follows`, `treats`, `diagnoses`, `not_reported`, `other`.

Use `causes` only when the source supports a causal relation under the stated design and conditions. Use `no_significant_difference` for the statistical result, not for equality or proven absence of an effect. `other` is preferable to a semantically false mapping.

### Evidence item

| Field | Type | Meaning |
|---|---|---|
| `evidence_id` | string | Claim-local ID such as `E1`; numeric bindings reference it. Explicit IDs are recommended; a missing ID receives deterministic positional ID `E1`, `E2`, … for simple backward-compatible drafts. |
| `source_id` | string | Existing index ID, for example `d01`. |
| `unit_ids` | array[string] | Unique, consecutive source units in source order. Use the smallest sufficient contiguous sequence; noncontiguous support requires separate evidence items. |
| `quote` | string | Exact case-sensitive source substring. NFC canonical equivalence and whitespace normalization are allowed; compatibility folding is not. Thus `x²`/`x2` and `20%`/`２０％` are not interchangeable. Preserve meaningful symbols. |
| `role` | string | `direct`, `context`, `conflicting`, `row_label`, or `column_label`. Explicit roles are recommended; an omitted role defaults to `direct` only for backward-compatible simple prose. Table labels and conflicts must use their actual roles. |
| `visually_verified` | boolean | Required as `true` for OCR evidence only after inspecting the rendered source page. |

The builder adds `text_sha256`, source SHA-256, PDF page(s), bounding box where coordinates exist, and per-unit locations. The bounding box is the union of selected line boxes on one page, not a falsely precise character-level box; it is `null` for markup, plain text, OCR without coordinates, or cross-page evidence. `locations` remains available in those cases.

A `supported` claim requires at least one `direct` item. A `contradicted` claim requires a `conflicting` item. A scoped `not_reported` record uses `absence_scope` and `search_trail`; do not relabel a direct statement such as “adverse events were not assessed” as absence from search. Optional contextual evidence remains separately role-labelled and does not replace the scoped-search activity in TriG.

### Numeric binding

Basic form:

```json
{"value": "0.33", "kind": "prose", "evidence_id": "E1"}
```

`kind` is `prose` (default), `table_cell`, `figure`, or `derived`. The canonicalized value must occur in the cited evidence item. Every number in scientific claim content must be bound; this includes numbers embedded in qualifiers. IDs, source metadata and evidence text themselves are not part of this claim-content denominator. ASCII `-` and mathematical `−` are recognized as signs and canonicalized only for numeric comparison; a sign-less mutation does not match negative evidence.

For an exact English integer written as words, add `source_text`:

```json
{"value": 24, "kind": "prose", "evidence_id": "E1", "source_text": "Twenty four"}
```

The source phrase must occur exactly in the evidence and its parsed integer must equal `value`. Decimal number words and ambiguous approximations are not automatically converted.

For a table cell, use:

```json
{
  "value": "8740000",
  "kind": "table_cell",
  "evidence_id": "EV",
  "context_quote": "Total Earth 8740000",
  "row": "Total",
  "row_evidence_id": "ER",
  "column": "Earth",
  "column_evidence_id": "EC"
}
```

`kind: table_cell` requires at least one applicable row or column binding and value evidence with `role=direct`. `context_quote` must be contained in the value evidence, contain the bound value and at least one supplied row/column label, and contain no other numeric value. This deliberately rejects whole-row context that would allow substitution by another column's value. Separate label evidence must contain the stated label and have exactly the corresponding `row_label` or `column_label` role; a direct fragment or the opposite label role cannot be substituted. Do not include table numbers or figure numbers in `qualifiers` unless they are semantically part of the claim; use an evidence locator instead.

A computed value uses `kind: derived`, `operation`, and `inputs`; its claim must have `support_status: inferred` and moderate/low confidence. Supported operations are `ratio`, `difference`, `percentage_point_difference`, `sum`, `mean`, and `product`. The script recomputes the result and requires every input number to occur in the claim's evidence. Example: `{"value":3,"kind":"derived","evidence_id":"EF","operation":"ratio","inputs":[30,10]}`.

### Semantic review

```json
{
  "atomic": true,
  "scope_preserved": true,
  "direction_checked": true,
  "negation_checked": true,
  "evidence_supports": true,
  "numeric_context_checked": true,
  "notes": "Non-significance is not equality."
}
```

`atomic`, `scope_preserved`, `direction_checked` and `negation_checked` must be `true`. `evidence_supports` must be `true` for supported/inferred claims and `false` for contradicted/not_reported records; the separate support state and evidence roles prevent a conflict from being presented as direct support. `numeric_context_checked` must be `true` for a numeric claim and may be `null` for a nonnumeric claim. These are attestations to make only after the actual check; the script enforces their state consistency but cannot prove their scientific truth.

## `sources.json`

Top level: `{"sources": [SOURCE, ...]}`.

| Field | Type | Meaning |
|---|---|---|
| `source_id` | string | Matches the index and all evidence references. |
| `file_path` | string | Actual supplied source path. |
| `sha256` | string | SHA-256 of the actual source file, initialized by the script. |
| `title` | string/null | Verified source title; null if genuinely unavailable. |
| `authors` | array[string] | Authors in source order; exclude editors and other roles. |
| `year` | integer/string/null | Publication or material year as represented in the source; do not infer from file timestamps. |
| `version` | string/null | Verbatim preprint/published/version identifier supported by the cited metadata evidence; null if unreported. |
| `identifiers` | object | Verified `doi`, `pmid`, `arxiv` or other identifiers; unknown values remain null. |
| `metadata_evidence_unit_ids` | array[string] | Source units supporting title/authors/year/identifier metadata. |
| `extraction_status` | string | Actual parser/OCR status maintained by the workbench. |
| `uncertainty` | string/null | Metadata or access limitations. |

`doi_candidates_unverified` in the initial draft is only a search aid. Confirm a DOI in the actual citation/metadata before copying it into `identifiers.doi`. At build, every initialized source must remain represented exactly once; the script checks source path, current file hash, extraction status and metadata unit IDs. Non-null title, author, year, version and identifier values must occur in the cited metadata evidence. Unknown fields remain null/empty with an explicit uncertainty.

## `coverage.json`

Create this checklist from the original task before extraction:

```json
{
  "items": [
    {
      "required_id": "R1",
      "task_quote": "Exact fragment copied from the original task.",
      "status": "covered",
      "claim_ids": ["C001", "C002"]
    },
    {
      "required_id": "R2",
      "task_quote": "Another exact requested item.",
      "status": "gap",
      "reason": "No supporting statement was found in the supplied PDF after the recorded search."
    }
  ]
}
```

`task_quote` is checked against the original task text. A covered item must reference existing claims. A gap requires a concrete reason and produces an honest partial run. Add requested items independently; do not derive this list from `claims.json`.

## `result-draft.json` and placeholders

The draft must resolve to an object with the actual case's contract fields. The following exact objects are replaced recursively:

| Placeholder | Resolved value |
|---|---|
| `{"$use":"claims"}` | Fully resolved claim list. |
| `{"$use":"sources"}` | Verified source metadata list. |
| `{"$use":"uncertainties"}` | Claim uncertainties plus coverage gaps. |
| `{"$use":"change_records"}` | Actual build history with content hashes. |
| `{"$use":"validation"}` | Current validation summary. |
| `{"$use":"status"}` | `success`, or a schema-compatible `partial`/`failed` value, derived from actual build findings. |
| `{"$use":"case_id"}` | Actual case ID. |
| `{"$use":"C001","field":"statement"}` | One field from claim `C001`; other field names are supported. |

Placeholders must be the entire object, not embedded inside a string. Any object containing `$use` must have exactly one of the two shapes above; an additional key makes it malformed and fails the build instead of allowing the object to pass merely because the contract expects an object. Do not use `$use` to bypass case-specific scientific answers. For example, a causal-assessment question needs an explicit assessment of design and evidence, not merely a claim list. A root local `$ref` is dereferenced for the early partial seed so required target fields are present from initialization; final validation still runs against the original schema.

## Outputs and status

- `result.json`: projected case result. JSON Schema `required` means field presence; null/empty acceptance is determined by each field's own schema. Plain field mappings do not impose collection non-emptiness from field names: empty `conflicts`, `gaps`, `limitations`, `uncertainties`, `answers` or other arrays/objects can be valid, while independent coverage still checks requested content. Null is accepted when the plain field specification explicitly permits `null`; an untyped null or empty required answer string remains incomplete. JSON parsing/writing is strict and rejects `NaN`, infinities and floating-point overflow to infinity (for example `1e9999`); integral floats such as `1.0` satisfy JSON Schema `integer`.
- `run-status.json`: status, sources, uncertainties and change records, including for closed schemas that do not permit these extra fields in `result.json`.
- `nanopublications.json`: resolved claims and sources, written only when no validation errors remain.
- `nanopublications.trig`: TriG with four linked named graphs per claim: `Head`, assertion, provenance and publication-info. Head contains the `np:Nanopublication` type and all three graph links; no Head link is left in the default graph. Assertion contains a real RDF subject–predicate–object relation and an `rdf:Statement`; the controlled predicate is an IRI, while original/structured subject, object, qualifiers, numeric bindings and semantic review remain JSON literals with explicit semantic types. Provenance links the assertion graph to evidence, exact quotes, source/unit IDs, page(s), bbox and hashes. Publication-info retains support/confidence plus verified title, authors, year, version, identifiers and source hash; `authorsJson` preserves author order because RDF graph order itself is not semantic. Control characters are RDF-escaped and identifier components percent-encoded without underscore-collision loss. Every scoped absence record uses a `ScopedAbsenceSearch` provenance activity, including when separately role-labelled contextual evidence is also present. These are deterministic unsigned local URNs, not Trusty URIs, signatures or claims of server publication.
- `validation.json`: actual errors, warnings, counts and timestamp. `valid=true` means the implemented checks passed, not that all scientific judgments are guaranteed correct.
- Optional `claim-evidence.tsv`: a review-only projection produced by running `queries/claim-evidence.txt` as shown in `SKILL.md`; it is not written by `build` and does not alter the result contract or TriG. Columns retain claim/evidence IDs, statement, support, numeric bindings, exact quote and role, quote/source hashes, unit/page/bbox locators, available bibliographic metadata and scoped-absence search fields. Unselected optional cells are empty; one claim may have multiple evidence rows.

`success` requires claims, no validation errors, no coverage gaps, no degraded source extraction and no non-supported claim states. Otherwise `run-status.json` uses logical `partial`; `result.json` uses its schema-compatible `partial` or `failed` value. A hard input/parse failure should identify the failed stage and affected output fields rather than being relabelled as scientific uncertainty. Validation errors remove stale current JSON/TriG exports. The most recent error-free result and exports are retained as `/app/work/last-good-*` for recovery, while the current output remains explicitly partial.
