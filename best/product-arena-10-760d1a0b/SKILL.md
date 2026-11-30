---
name: minimal-evidence-literature-kg
description: >-
  Build an evidence-bound knowledge graph from two independent scientific
  papers and execute directed queries. Use for literature entity/relation
  extraction, source and JATS paragraph evidence, conservative alias review,
  cross-paper comparison, or graph questions requiring exact source passages.
---

# Minimal two-paper evidence graph

This remains the conservative document-led workflow, with one small optional
standard-library helper for final graph/query validation and replay. It has no
third-party package, network access, database, renderer, or bundled scientific
answer. Use only the actual case inputs, ordinary file tools, and JSON processing
available in the runtime. Do not import or invoke another graph implementation.
The Agent, not the helper, performs all reading, extraction, alignment, contract
projection, and scientific auditing.

## Inputs and outputs

1. Read `/input/case.json` and `/input/task.md` first. Then read the actual
   `/input/material.json`, `/input/primary-material.json`, and
   `/input/secondary-material.json`; use `/input/corpus-manifest.json` and any
   publisher XML only as supporting metadata/markup checks when present. If an
   individual file is metadata-only or absent, recover its paragraphs from the
   aggregate material when available. Reconcile duplicate formats by paper
   identity; do not infer paper contents from filenames or count duplicate
   formats as new evidence. If material is unreadable, record that fact and
   continue only with evidence actually read.
2. Work under `/app/work`. Write final JSON artifacts under `/app/output`, most
   importantly `/app/output/result.json`. Keep notes and intermediate drafts in
   `/app/work`; do not search private directories or depend on author files.
   Avoid printing whole papers or large intermediate tables into the context.
3. Root `case.json` DOI/title/authors describe only the primary paper. Obtain
   secondary metadata from its own material or manifest. Do not copy root
   metadata onto the secondary paper. Require two distinct paper `source_id`
   values; JSON, Markdown, and XML versions of one paper are not independent
   papers. Prefer organizer IDs and DOI metadata; if an ID fallback is needed,
   make it stable and disclose it rather than inventing a DOI. Each `sources`
   item records its own `source_id`, `role`, supplied title/DOI/authors,
   material file(s), and manifest hash/license when available; mark absent
   metadata `not_reported` rather than borrowing it from the other paper.

## Write a contract-shaped result immediately

Before scientific extraction, create `/app/work` and `/app/output`, then write
an honest partial `/app/output/result.json`. Also keep the canonical graph
draft in `/app/work/graph-draft.json`. The first write establishes the complete
contract shape; later checkpoints contain actual extracted content rather than
merely changing a progress message.

- Copy `case_id` from the case. If only `caseId` or `id` exists, preserve that
  value as `case_id` and note the fallback. If no identifier is readable, use
  `unknown-case` with an uncertainty rather than inventing one.
- Inspect the case's **original `output_contract`**. For JSON-Schema form, take
  the union of its `properties` keys and `required` names; for a direct field
  mapping, take its field names. Put every declared field in the top-level
  result with its exact spelling. Preserve required nested properties,
  declared JSON type constraints (including type arrays and allowed `null`),
  array/object nesting, and `additionalProperties`. Do not promote nested
  children to the top level. Do not add undeclared convenience fields to a
  closed schema. If a schema feature is not understood, retain every declared
  field that can be initialized safely and record the unsupported feature as
  an uncertainty instead of silently dropping it.
- Initialize not-yet-completed fields with truthful empty values of the
  declared type (`[]`, `{}`, or an explanatory string); use `null` only where
  allowed. Do not treat an empty placeholder as a completed scientific answer.
  Always include `case_id`, even if the contract omitted it.
- The canonical working result keeps `sources`, `input_files`, `entities`, `relations`,
  `alignment_decisions`, `queries`, `uncertainties`, `conflicts`, and
  `change_records`. In `result.json`, populate these names when declared or
  when additional properties are allowed. If the contract uses equivalents
  such as `nodes`/`edges`, `knowledge_graph`, or `query_results`, populate those
  exact fields with the same finalized content. Resolve a `$use` projection
  only when the original contract/task defines it; do not invent projection
  syntax or leave a projection placeholder in final output.
- Initially set `status` to `partial`, `partial` to `true`, and record the
  current stage and unfinished work in `run_status` and `uncertainties` when
  those fields are available. Each later write must remain valid JSON and
  preserve all contract fields.

Write a **complete current result** after the primary-paper pass, after the
secondary-paper pass, and after queries. The primary and secondary checkpoints
must already contain actual extracted entities and relations with evidence when
the passages support them, not only source metadata; otherwise record the
inspected paragraphs and reason for a supported-empty result. Update
`graph.json`, `queries.json`, and the ledger
before their corresponding result checkpoint; write `result.json` last. Use a
temporary file plus replacement where supported. On a later failure, preserve
the last valid files and never replace the last usable checkpoint with an
empty shell.

## Establish an independent coverage ledger

Before extraction, build `/app/work/source-ledger.json` directly from the
organizer material, not from the graph. Use one compact row per in-scope
paragraph with `source_id`, organizer `paragraph_id`, supplied section/figure
context, and initial state `pending`. The requested task and original material
determine the denominator: if the full papers are in scope, inventory all their
paragraphs; if a section range is requested, inventory that range and record
the boundary. Do not duplicate paragraph text in this ledger or print the whole ledger into
the model context. Use JSON tooling for enumeration and status tallies; inspect
only relevant rows and exceptions rather than manually transcribing the index.

While reading, mark each row `extracted`, `no_task_relevant_assertion`,
`excluded_with_reason`, or `unreadable`, and add compact candidate/assertion
notes where useful. Separately list the entity types and relation/evidence
fields requested by the task. These are coverage targets, not numerical quotas:
do not manufacture entities to satisfy a quota, and do not call coverage 100%
merely because every already-extracted item validates. Save the final ledger as
`/app/output/source-ledger.json` so omissions can be reviewed independently.

## Extract a task-scoped, source-scoped graph

Read the relevant paragraphs in both papers. Extract the supported entities
and atomic relations needed by the task; do not pad the graph or add background
knowledge. Process the primary paper first and checkpoint it, then add the
secondary paper without discarding primary IDs or evidence.

Each substantive entity needs a stable unique `entity_id`, exact surface
`label`, `entity_type`, `scope` (`concept` or `instance`), `source_ids`,
`aliases`, and `evidence`. For an instance, also record a source-specific
`instance_identity` that distinguishes its sample/batch/model/dataset/
condition/measurement role. Do not turn a physical instance into a shared
concept merely to reduce node count.

Each directed relation needs `relation_id`, `subject_id`, `predicate`,
`object_id`, `source_id`, `conditions`, `condition_entity_ids` when conditions
are nodes, `polarity`, `claim_origin`, and `evidence`. Read every relation as
`subject --predicate--> object` and verify that direction in its own passage.
Keep each relation source-scoped: when two papers support the same conceptual
predicate, retain separate source-specific relation records and IDs rather
than combining their samples, conditions, or numerical results.

Every entity/relation evidence item must contain:

- the exact paper `source_id`;
- the organizer-supplied JATS `paragraph_id` (not a PDF page number);
- the shortest sufficient contiguous original `quote`;
- an `evidence_type` such as `author_direct`, `author_methods`,
  `author_interpretation`, `cited_prior_work`, `inferred`, or `unresolved`.

A quote must be an exact contiguous substring of the cited paragraph as stored
in the material. Do not use ellipses or join separated passages. Use multiple
evidence items when separated passages are genuinely needed. An entity quote
must contain its surface form; a relation quote must support its endpoints,
predicate, direction, polarity, and claimed result, not just keyword
co-occurrence. If a condition comes from another paragraph in the same paper,
include its own evidence item and state why it applies; otherwise preserve
`not_reported`. Never borrow a condition or value from the other paper.

Keep section/figure context when supplied. Check ambiguous linearized formulas
against the corresponding publisher XML, but never invent paragraph IDs, PDF
pages, pixels, supplements, measurements, or missing values. Do not convert
co-occurrence, citation, speculation, or review commentary into a direct author
result. Preserve source-internal conflicts and residual ambiguity in
`uncertainties` or `conflicts`. Both papers should contribute their supported
entities and relations; if either has none in scope, record the inspected
paragraphs and reason rather than fabricating content.

## Review cross-paper identity conservatively

Generate a bounded candidate set from normalized labels/aliases with compatible
`entity_type` and `scope`; do not compare every unrelated pair. Record each
relevant candidate in `alignment_decisions` with both draft entity IDs, an
action (`merge_concept`, `merge_alias`, `keep_separate`, or `unresolved`), the
canonical ID when merged, a specific rationale, and supporting evidence from
both papers.

A shared name alone is not identity. Merge reusable material/method/task/metric
concepts only when the passages support it; retain all aliases and both papers'
evidence. Keep physical samples, batches, model instances, datasets,
conditions, and numerical measurements source-specific unless identity is
explicit. Similar abbreviations with different meanings remain separate or
unresolved. Never pool instance values or conditions into one conclusion.

Use stable existing IDs when adding the secondary paper. A merged concept
keeps one canonical node, both `source_ids`, both evidence sets, and all
surface aliases; its source-specific relations are not collapsed. Record real
additions, merges, rejected merges, preserved IDs, and conflicts in
`change_records`. Describe this run only, not a fictitious earlier run.

## Execute at least three directed graph queries

First save the **complete current graph draft** as `/app/output/graph.json` with
its entities, relations, sources, and alignment decisions. Save all existing
query specifications as an array in `/app/output/queries.json`, and save the
complete current `/app/output/result.json` with honest `partial` status **before**
calling the helper. A query draft needs `query_id`, `op`, complete `parameters`,
and `direction`; it may also contain claimed results for the helper to check.
Then reload `/app/output/graph.json` from disk and execute at least three actual
queries against those serialized arrays, using the small helper below or ordinary
JSON/file tooling and an explicit traversal. Templates, planned questions, and
model recollection do not count as execution.

Use IDs and predicates actually present in the graph:

1. `neighbors`: outgoing relations for a relevant primary-paper entity;
2. `neighbors`: incoming relations for a relevant secondary-paper entity (use
   outgoing only if no incoming relation exists, and disclose that choice);
3. `relations`: a merged concept with explicit direction and `source_id` for a
   source-grounded comparison; when useful, add the paired query for the other
   source. If no merge is supported, use a directed `path` instead and explain
   why a cross-paper comparison is unavailable.

For `neighbors`/`relations`, outgoing matches only `subject_id`, incoming only
`object_id`, and `both` checks both endpoints; apply every declared predicate
and source filter. For `path`, use bounded breadth-first traversal with an
explicit `max_depth` no greater than 4, visit each entity once per search, and
retain the actual edge chain. Never reverse an edge unless the recorded query
direction permits it.

For every query record `query_id`, `op`, complete `parameters`, `direction`,
`graph_file`, `status: executed`, `matched_entity_ids`,
`matched_relation_ids`, `result_counts`, and a result subgraph containing the
actual entity/relation objects and evidence for every returned entity and
relation. Save the same executed records as an array in
`/app/output/queries.json` and in `result.json` (or the contract's query
field). Cover both source IDs across the query set. An executed empty result
is valid: retain it and add an uncertainty that no graph match is not proof of
absence in the full papers. Never invent an edge to make a query non-empty.

### Optional bounded validation/replay helper

After (never before) the three complete draft files above are safely saved, run:

```bash
python /skills/weekly-skill/scripts/query_helper.py \
  --graph /app/output/graph.json \
  --queries /app/output/queries.json \
  --work /app/work/query-helper
```

The helper uses only the Python standard library and paths passed to it; it does
not depend on cwd, HOME, network, or installation. It treats `graph.json`,
`queries.json`, and `result.json` as read-only. It checks basic graph/query
structure, distinct sources and source/evidence bindings, then **reloads the
serialized graph from disk and executes every valid existing query**. It also
recomputes and compares any claimed result IDs, counts, result subgraph, and
embedded evidence rather than trusting `status: executed`. Its only writes are:

- `/app/work/query-helper/query-helper-results.json`: canonical executed records,
  checkpointed after each valid query and retained even when a later query fails;
- `/app/work/query-helper/query-helper-report.json`: pass/fail status, input
  hashes, executed IDs, structured errors, and explicit scope limits.

For `neighbors`/`relations`, parameters are `entity_id` plus optional `predicate`
(string or string array) and `source_id`. For `path`, use `start_entity_id`,
`end_entity_id`, integer `max_depth` (0–4), and the same optional filters. Unknown
parameters fail rather than being silently ignored. Empty relation matches are
valid: the anchor and its evidence remain in a `neighbors`/`relations` subgraph,
while `matched_relation_ids` is empty; a missing path has empty matched arrays.
Zero matches alone never cause failure. Query source coverage can come from an
explicit source filter even when its result is empty.

Only after exit **0**, atomically copy the helper results to
`/app/output/queries.json` (temporary sibling file plus replacement), then project
the same records into the contract's actual query field and write `result.json`
last. The helper deliberately does not read or modify `result.json` or interpret
`output_contract`; preserve nested/closed schemas yourself. On **any nonzero
exit**, do not promote helper results: preserve the original graph, existing
queries, and last usable result checkpoint, keep the run honestly `partial`, and
record the helper errors/report path. Completed helper-side records are diagnostic
partial results, not permission to claim success. Fix the draft and rerun, or stop
with usable partial files. If the helper itself is unavailable, do not install a
replacement; the pre-existing ordinary JSON/explicit-traversal route remains the
fallback, with `helper_not_run` disclosed.

The helper cannot establish that a quote occurs in the original paper or that a
relation is scientifically correct: it does not parse PDF/XML/material files,
extract or align entities, render, or validate dynamic result contracts. Those
checks remain mandatory in the document-led workflow.

### Explain each executed result without expanding its claim

After the final successful helper promotion above (or after ordinary fallback
traversal), write `/app/output/query-explanations.json` as an array with one
entry per executed query: `query_id`, `answer`, `basis_relation_ids`, and
`limitation`. This is a compact interpretation layer, not another query
execution.

- Answer the actual question in one or two sentences. Use only entities and
  relations in that query's result subgraph; `basis_relation_ids` lists the
  matched relation IDs supporting each relational claim and must be a subset of
  `matched_relation_ids`. Preserve each relation's direction, source,
  conditions, polarity, and claim origin. Entity co-occurrence or an
  entity-only anchor is not support for a relation.
- For paired cross-paper queries, state each paper's result separately with its
  own relation IDs before any comparison. Never pool samples, conditions, or
  numerical results, and do not infer statistical significance, superiority,
  or causality merely from different values. State conflicting source claims
  rather than silently choosing one.
- If no relation/path matches, make `answer` say that the **bounded graph query
  returned no match**, name the relevant direction/source/predicate filters,
  and use an empty `basis_relation_ids`. In `limitation`, state that graph
  absence is not evidence of scientific absence. Do not label it
  `not_reported`: that label requires independent inspection of the
  source/ledger, with inspected paragraph IDs; a no-match result alone also is
  not a conflict.
- Otherwise use `limitation` for unresolved identity, source conflict,
  incomplete coverage, or `none_identified` only when the final source audit
  found none.

Keep `queries.json` and its helper-verified result records unchanged. Add the
same array to `result.json` only under a declared `query_explanations` field or
when additional properties are allowed; never add a convenience field to a
closed schema. In that closed case, retain the JSON artifact, put any concise
synthesis in an already declared answer field, and list the artifact in
`artifacts` when available. Write `result.json` last. The helper does not
validate these explanations, so audit every answer against its basis relations
and original evidence.

## Final audit and failure handling

Write `/app/output/result.json` again after checking:

- every original `output_contract` field and `case_id` is present, has the
  declared type, and retains required nested properties;
- two distinct source IDs and both papers' evidence are retained, every
  substantive entity/relation has an exact source/JATS/quote binding, and
  every quote occurs verbatim in the cited source paragraph;
- relation endpoints exist, directions/conditions/claim origins match the
  cited passages, merged concepts retain both evidence sets, and instances
  or numerical results were not merged across papers;
- Every in-scope ledger row must end in a terminal state, and omissions or
  excluded rows have concrete reasons;
- at least three directed queries were actually executed against the reloaded
  graph, cover both sources, and include result subgraphs and evidence;
- `query-explanations.json` has exactly one entry per executed query, every
  relational claim is supported by its listed basis relations, and an empty
  match is not mislabeled `not_reported`;
- `graph.json`, `queries.json`, `source-ledger.json`,
  `query-explanations.json`, and `result.json` agree, and `artifacts` lists
  their actual `/app/output` paths when that field is available.

Recheck all comparative, negated, and numerical relations against their own
passages, plus at least one ordinary relation from each paper. If the contract
has a `validation` object, record the checks and counts there; checks that
were not run must be listed as not run. Passing structural checks is not proof
of scientific completeness or correctness.

Set `status` to `success` and `partial` to `false` only when the requested
scope is complete. Otherwise keep `partial`, name missing/unreadable
materials, unresolved identity, incomplete extraction, or failed queries in
`run_status` and `uncertainties`, and leave usable partial graph/query files
in place. A one-source or malformed-input run must not be reported as a
completed two-paper result. Do not claim scores, official-case outcomes, or
unavailable verification.

## Minimal invocation example (interface only)

Input: the official two-paper files under `/input`; none are bundled here.

Invocation: “Use this Skill to read the actual case and both papers, build the
evidence graph, execute at least three directed queries, and save the requested
outputs under `/app/output`.”

Illustrative output files: `result.json`, `graph.json`, `queries.json`,
`query-explanations.json`, and `source-ledger.json`. Their scientific contents
and status must come from the current run; this example is not a prepared case
answer or an official result.
