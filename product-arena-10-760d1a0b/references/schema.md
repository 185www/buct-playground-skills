# Draft and result schema

All draft content is case-specific semantic input to `scripts/kg.py`. IDs are stable strings
matching `[A-Za-z0-9_.:-]+`. Use actual source IDs from `index.json`; do not assume that the
literal IDs `primary` and `secondary` will occur.

## Top-level draft

```json
{
  "entities": [],
  "relations": [],
  "alignment_decisions": [],
  "queries": [],
  "uncertainties": [],
  "conflicts": [],
  "result_fields": {}
}
```

All six arrays are required for a complete result. Each of the two source IDs must contribute
at least one validated entity and one validated directed relation. A primary-only checkpoint
still writes its usable graph and queries, but remains `status=partial` with a
`source_coverage_incomplete` uncertainty until the secondary paper is added. Empty
`uncertainties` is appropriate only when no limitations or unreported items remain; the
no-PDF-page limitation should be retained when relevant to the supplied task.
`result_fields` projects original contract fields that are not already supplied by the compiler.

## Evidence object

```json
{
  "source_id": "paper-A",
  "paragraph_id": "body/sec[3]/p[2]",
  "quote": "A shortest sufficient contiguous excerpt from that exact paragraph.",
  "evidence_type": "author_direct"
}
```

`source_id + paragraph_id` must exist together in the indexed paper. The quote must be a raw,
exact, contiguous substring of that paragraph, including its original whitespace. Maximum
quote length is 600 characters. Use the shortest excerpt that contains the entity/relationship, direction,
polarity and conditions being asserted. Multiple evidence objects are allowed when one claim
genuinely requires multiple passages, but each must independently identify its own source.

Allowed evidence types and derived strength labels:

| `evidence_type` | Meaning | Derived `evidence_strength` |
|---|---|---|
| `author_direct` | Current paper's directly reported result | `direct_result` |
| `author_methods` | Current paper's directly reported method/condition | `direct_methods` |
| `author_interpretation` | Authors' interpretation, not a raw observation | `author_interpretation` |
| `cited_prior_work` | Other work recounted by this paper | `secondary_report` |
| `inferred` | Explicitly labelled reader synthesis | `inference` |
| `unresolved` | Insufficient or conflicting evidence | `unresolved` |

The output adds indexed section/locator metadata. PDF `page`, `pdf_page` and `pdfPage` fields
are rejected because revised inputs provide JATS paragraph locations, not original PDF pages.

## Entity

```json
{
  "entity_id": "P-SAMPLE-001",
  "source_id": "paper-A",
  "label": "exact surface mention",
  "aliases": ["source-supported alias"],
  "normalized_label": "optional normalized display label",
  "entity_type": "sample",
  "scope": "instance",
  "instance_identity": "Evidence-based identity distinguishing this specimen/batch/instance.",
  "attributes": {"value": 1.0, "unit": "unit from the same source"},
  "evidence": {"source_id": "paper-A", "paragraph_id": "body/sec[2]/p[1]", "quote": "Exact excerpt containing the label.", "evidence_type": "author_direct"}
}
```

Required: `entity_id`, `source_id`, `label`, `entity_type`, `scope`, `evidence`.
`evidence` may be one object or a list. Every entity's evidence source must equal its own
`source_id`, and its label must occur in at least one evidence quote.

Recommended types: `researcher`, `paper`, `material`, `method`, `task`, `metric`, `finding`,
`sample`, `model`, `dataset`, `condition`, `measurement`, `process`, `software`, `organism`,
`device`, `other`. A custom type generates a warning and must be defined in a custom contract
field if used. Use `concept` for reusable notions and `instance` for particular realizations.
`instance_identity` is mandatory for every instance.

For measurements, keep value/unit/statistics and sample/condition scope on separate
source-specific measurement instances. Do not place pooled attributes on a merged concept.
Two same-named instances in one paper remain separate unless an explicit valid `merge_alias`
decision establishes identity.

## Directed relation

```json
{
  "relation_id": "P-R-001",
  "source_id": "paper-A",
  "subject_id": "P-SAMPLE-001",
  "predicate": "has_value",
  "object_id": "P-MEASUREMENT-001",
  "claim_origin": "current_authors",
  "polarity": "asserted",
  "conditions": ["25 °C"],
  "condition_status": "reported",
  "condition_entity_ids": ["P-CONDITION-001"],
  "evidence": {"source_id": "paper-A", "paragraph_id": "body/sec[3]/p[1]", "quote": "At 25 °C, the exact relation and value are stated here.", "evidence_type": "author_direct"}
}
```

Required: `relation_id`, `source_id`, `subject_id`, `predicate`, `object_id`, `claim_origin`,
`polarity`, `conditions`, `evidence`. Endpoints must reference declared entities. Predicates
and object-type constraints are listed in `relations.md`.

`claim_origin` is `current_authors`, `cited_prior_work`, or `synthesis`. `polarity` is
`asserted`, `negated`, or `uncertain`; a negated relation retains the asserted direction but
records the source's negation rather than silently deleting the claim.

For `compares`, `outperforms`, `causes`, `increases`, `decreases`, and `has_value`, also
provide `condition_status`: `reported`, `not_reported`, or `not_applicable`. Every listed
condition string must occur in this relation's own evidence. `condition_entity_ids` reference
entities typed `condition` and, for ordinary source-scoped relations, must belong to the same
paper. Add explicit `has_condition` edges when the condition is itself a substantial graph
object.

Cross-paper endpoints are rejected by default. An explicitly requested synthesis requires
`cross_paper_synthesis: true`, `claim_origin: synthesis`, `inferred` evidence, and evidence
from both endpoint papers. This label does not license pooling conditions or values.

## Alignment decision

```json
{
  "decision_id": "A-001",
  "candidate_id": "C-GENERATED-ID",
  "action": "merge_concept",
  "entity_ids": ["P-METHOD-001", "S-METHOD-001"],
  "canonical_id": "P-METHOD-001",
  "canonical_label": "Shared method concept",
  "rationale": "Specific source evidence establishing terminological equivalence and scope.",
  "evidence": []
}
```

Actions: `merge_concept`, `merge_alias`, `keep_separate`, `unresolved`.

- Every generated candidate must be covered exactly once with its generated `candidate_id`
  and the same two entity IDs. Candidate IDs are derived from member IDs; regenerate after
  changing IDs.
- `merge_concept` is cross-paper, requires compatible concept scopes and identical entity
  types, and retains a primary-paper `canonical_id`.
- `merge_alias` is within one paper. Instance aliases additionally require identical
  `instance_identity` strings; ambiguous same-named instances should remain separate.
- `keep_separate` and `unresolved` may be manual and need no generated candidate ID.
- If `evidence` is omitted or empty, member evidence is copied into the decision. Cross-paper
  decisions must ultimately cover every involved source.
- Contradictory merge/keep/unresolved decisions for the same pair are errors.

## Query

```json
{
  "query_id": "Q1",
  "question": "Which methods does the primary study use on this specific sample?",
  "spec": {"op": "neighbors", "entity_id": "P-SAMPLE-001", "direction": "out", "predicates": ["uses", "characterized_by"], "max_depth": 1}
}
```

At least three queries must use `neighbors`, `path`, or `relations` with explicit direction.
The builder actually executes them after canonical alignment. See `relations.md` for all
query fields. No-match results receive an uncertainty automatically.

## Uncertainty and conflict records

```json
{"code":"not_reported","description":"The requested uncertainty interval is not reported in the supplied paragraphs.","related_ids":["P-R-001"]}
```

Optional `evidence` uses the same validated evidence object form. Useful codes include
`not_reported`, `missing_material`, `unreadable_material`, `source_conflict`, `unresolved_identity`,
`query_no_result`, `no_pdf_pages`, `no_image_pixels`, and `no_supplementary_data`.

```json
{
  "conflict_id": "D-001",
  "kind": "source_internal",
  "description": "Identify the exact conflicting statements and their scopes.",
  "entity_ids": ["P-MEASUREMENT-001"],
  "relation_ids": [],
  "resolution": "preserved_unresolved",
  "evidence": []
}
```

Conflict evidence is required for each drafted conflict. Use `cross_paper_difference` for
non-equivalent conditions or values that must remain separate; do not mislabel every such
difference as a logical contradiction. Input parser conflicts are preserved automatically.

## Original output-contract projection

Standard context paths available through `$use`:

- `graph`, `entities`, `relations`;
- `alignment_decisions`, `queries`, `query_results`;
- `sources`, `input_files`, `uncertainties`, `conflicts`, `change_records`;
- `artifacts`, `validation`, `status`, `run_status`, `case_id`.

Nested paths such as `graph.nodes` are supported. Any custom projected object containing a
`quote` is also checked for valid `source_id`, `paragraph_id`, exact source span and
`evidence_type`. Example:

```json
{"result_fields":{"knowledge_graph":{"$use":"graph"},"node_list":{"$use":"graph.nodes"},"query_results":{"$use":"queries"}}}
```

The builder also recognizes common aliases such as `nodes`, `edges`, `knowledge_graph`,
`alignment`, `entity_alignment`, `source_documents`, `changes`, and `limitations`. Explicitly
populate every other original field. Missing fields and declared JSON-type mismatches make
status `partial`, never silent success. Unexpected projection or per-field schema-validation
exceptions are also partial errors, but the standard graph, relations and executed queries
are retained. A corrupt non-object work `contract.specs` disables custom schema checks with
an explicit error rather than discarding the compiled graph.

## Standard result and artifacts

`result.json` includes canonical `entities`/`relations`, the same data under `graph.nodes` /
`graph.edges`, source-specific `member_entity_ids`, all evidence, alignment audit and generated
candidate coverage, executed query subgraphs, uncertainties/conflicts, incremental changes,
artifact hashes, and validation findings.

`change_records[0]` records preserved primary node/relation IDs, newly added secondary IDs,
secondary-to-primary concept merges, keep-separate/unresolved decisions and the merge policy.
The preview and exports are generated from the actual current compiled graph (including an
explicitly partial checkpoint); they are not comparisons to, or reproductions of, source-paper
figures. Each export is written through a temporary file
and replaced independently. If one export fails, the result is partial, the failed/stale file
is removed, successfully generated sibling artifacts remain listed with hashes, and the error
is recorded under both `validation.errors` and an `artifact_export_failed` uncertainty.

`queries.json` is an auxiliary copy of the executed queries and is written before the final
`result.json` checkpoint. A `queries_write_failed` error leaves the graph and executed queries
inside the partial `result.json`. If the primary result target cannot be replaced, the writer
adds `result_write_failed` and tries `recovery-result.json` under output and then work without
deleting an unknown blocking directory. During `init`, `early_partial_write_failed` distinguishes
this output failure from unreadable materials and retains successfully parsed source metadata.
A recovery file is never a success substitute for the
required formal output. The main entry also contains unexpected non-`KGError` exceptions in a
structured stderr report and writes an `unexpected_main_exception` partial where the filesystem
permits; an unwritable set of targets is reported as `recovery_error` without a traceback.
