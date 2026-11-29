---
name: evidence-literature-kg
description: >-
  Build a queryable knowledge graph from two independent scientific papers with exact
  source_id/JATS paragraph evidence, conservative cross-paper concept alignment,
  source-specific samples and conditions, stable incremental IDs, and directed queries.
  Use for literature entity/relation extraction, evidence binding, alias resolution,
  graph export, incremental updates, or questions that must link back to paper passages.
---

# Evidence-bound literature knowledge graph

**Version:** 1.2.0. **Runtime:** Python 3.10+; standard library for parsing, validation,
queries and GraphML/JSON-LD/SVG; preinstalled Matplotlib for the PNG preview. No network,
private files, manual copy of large arrays, or external database is required.

## Non-negotiable evidence policy

1. Read the actual `/input/case.json`, `/input/task.md`, manifest and paper materials. The
   root DOI/title/authors belong **only to the primary paper**. Obtain secondary metadata
   from its own material or manifest record.
2. Require two distinct `source_id` values. JSON and Markdown/XML representations of the
   same paper are not independent papers or independent evidence.
3. Every substantive entity and relation needs an exact `source_id`, organizer-supplied
   JATS `paragraph_id`, and shortest sufficient contiguous original `quote`. These IDs are
   **not PDF pages**. Publisher XML is a markup/formula cross-check, not a source of invented
   paragraph IDs. Never invent page 1, image pixels, supplement contents, missing data, or a
   result that is merely plausible.
4. A shared name supports a candidate review, not an identity conclusion. General material
   or method concepts may be merged with evidence. Physical specimens, synthesis batches,
   model instances, datasets, experimental conditions and numerical measurements remain
   source-specific unless the original evidence establishes identity. The compiler rejects
   cross-paper instance merges.
5. Do not turn co-occurrence, citation, review commentary, or speculation into a direct
   author result. Do not move conditions between figures, samples, papers, or relations.
   Different values under different conditions are contextual differences, not automatic
   contradictions. Preserve source-internal conflicts and `not_reported` explicitly.
6. The validator checks structure and evidence bindings, not semantic completeness or
   scientific truth. Read the passages and audit the relations yourself.

## Fast path (start immediately)

Set the installed Skill path and initialize the case. Initialization indexes both papers
and writes an honest partial `/app/output/result.json` immediately after material parsing,
before auxiliary work-file writes and semantic extraction.

```bash
S=/skills/weekly-skill
python "$S/scripts/kg.py" init --input /input --work /app/work --output /app/output
```

Then read, in this order:

1. `/input/task.md` and `/input/case.json`: exact task scope, questions and original
   `output_contract`.
2. `/app/work/contract.json`: fields that the final projection must contain.
3. `/app/work/index.json`: distinct paper metadata, source roles, input conflicts and counts.
4. `/app/work/paragraphs-*.txt`: actual paper text, grouped by a filesystem-safe source ID.
   Long IDs or sanitized-name collisions receive a deterministic short hash suffix, so one
   paper never overwrites another's text. For bounded retrieval use:

```bash
python "$S/scripts/kg.py" show --work /app/work --source SOURCE_ID --start 0 --limit 12
python "$S/scripts/kg.py" show --work /app/work --source SOURCE_ID --paragraph 'body/sec[2]/p[1]'
```

Create `/app/work/draft.json` from `draft-template.json`. Save after the primary batch and
again after the secondary batch; do not wait until the end to create the result. After the
primary batch, run `build` once with three valid primary-paper directed queries. This is a
**checkpoint**: the compiler retains the primary graph and query artifacts but deliberately
keeps `status=partial` until both source IDs contribute validated entities and directed
relations. Then extend the same draft with the secondary paper and rerun `build`; never
present the checkpoint as a complete two-paper result. The full field definitions are in
`references/schema.md`; directed predicates and query operators are in `references/relations.md`.

## 1. Establish an independent coverage checklist

Before extracting, derive a short checklist from `task.md`: requested entity types, relation
types, papers, questions, required output fields, and explicit exclusions. Scan each paper's
section/paragraph inventory, including captions represented as paragraphs. Use this external
checklist as the denominator; do not claim coverage merely because every drafted item passed
the validator.

Extract what is needed to answer the task and represent the requested graph. Cover relevant
researchers, materials, methods, tasks, metrics, findings, samples, models, datasets,
conditions and measurements when they actually occur and fall within scope. Do not pad the
graph with background knowledge or unsupported synonyms.

## 2. Draft source-scoped entities

Each entity has a stable unique `entity_id` (recommended prefixes `P-` and `S-`), exact
surface `label`, `source_id`, `entity_type`, `scope`, and `evidence`.

- `scope=concept`: a reusable material, method, task or metric concept.
- `scope=instance`: a particular sample, batch, model instance, dataset, condition or
  measurement. Add an evidence-based `instance_identity`; a name alone is insufficient.
- Use `measurement` nodes for source-specific values. Keep `value`, `unit` and other
  attributes on that instance; merged concept nodes deliberately do not pool attributes.
- The label must occur in its evidence quote. Aliases must also be supported by the source.
- Use `author_direct`, `author_methods`, `author_interpretation`, `cited_prior_work`,
  `inferred`, or `unresolved` as `evidence_type`. Do not self-assign an unexplained “high”
  confidence.

If an inline formula, superscript or subscript is ambiguous in linearized JSON, inspect the
provided publisher XML for that same passage. Record residual ambiguity instead of guessing.
No PDF page location is available in the revised JSON/JATS input.

## 3. Draft atomic directed relations

Each relation has `relation_id`, `source_id`, `subject_id`, `predicate`, `object_id`,
`claim_origin`, `polarity`, `conditions`, and evidence. One entry must express one
independently testable directed assertion.

- Read every predicate as `subject —predicate→ object`; verify direction against the quote.
- `compares` does not imply `outperforms`; association does not imply causation; a failed
  significance test does not establish equality.
- For comparison, performance, causal, change and value relations, set `condition_status` to
  `reported`, `not_reported`, or `not_applicable`. Listed conditions must occur in that
  relation's own evidence. Link substantial conditions with explicit `has_condition` edges.
- `claim_origin=current_authors` cannot use a cited prior-work passage. Use
  `cited_prior_work` for other researchers' findings as recounted by this paper.
- Avoid cross-paper semantic synthesis unless the task explicitly requests it. If essential,
  set `cross_paper_synthesis=true`, `claim_origin=synthesis`, use `inferred` evidence from
  both papers, and never combine their conditions or values into one conclusion.

## 4. Review every cross-paper alignment candidate

After drafting entities, run:

```bash
python "$S/scripts/kg.py" candidates --work /app/work --draft /app/work/draft.json
```

Copy each returned `candidate_id` into exactly one decision with that candidate's two entity
IDs. Rerun this command if entity IDs change. The generator reviews same-type samples, models,
datasets, conditions and measurements across papers even when their labels differ. Add manual
`keep_separate` or `unresolved` decisions for any other distinct objects relevant to the task.

Actions:

- `merge_concept`: evidence supports the same reusable concept across papers. Retain a
  primary-paper `canonical_id`; this preserves existing node numbering during secondary
  insertion.
- `merge_alias`: source-supported aliases within one paper. Instances additionally require
  the same evidence-based `instance_identity`.
- `keep_separate`: distinct types, scopes, specimens, batches, models, datasets, conditions,
  values, or unresolved homonyms. Explain the actual difference.
- `unresolved`: evidence is insufficient. Do not force a merge.

Decision evidence defaults to the member entities' verified evidence; add further evidence
only when needed. Write a specific rationale of at least 20 characters. “Same name” and
“different papers” are not sufficient rationales. Keep the graph's shared concepts while
retaining both papers' source-specific instances and edges.

## 5. Ask and execute at least three real directed queries

Draft at least three queries tied to the task or meaningful graph use. Use actual entity IDs
and explicit `direction` (`out`, `in`, or `both`) with `neighbors`, `path`, or `relations`.
Cover both papers when relevant. An `evidence` lookup may be an additional query but does
not count toward the three directed queries.

Useful patterns:

```json
{"op":"neighbors","entity_id":"P-SAMPLE","direction":"out","predicates":["uses","characterized_by"],"max_depth":1}
{"op":"path","source_entity_id":"P-SAMPLE","target_entity_id":"P-METRIC","direction":"out","max_depth":4}
{"op":"relations","entity_id":"S-SAMPLE","direction":"out","predicates":["has_value"],"source_id":"SECONDARY_SOURCE_ID"}
```

The compiler executes these against the final aligned graph and returns result subgraphs,
paths, supporting evidence and no-result uncertainty. A no-result query is honest and may be
useful; it is not evidence of absence in the full papers.

## 6. Project every original output-contract field

The compiler supplies standard fields: `case_id`, `status`, `run_status`, `sources`,
`input_files`, `entities`, `relations`, `graph`, `alignment_decisions`, `queries`, `uncertainties`,
`conflicts`, `change_records`, `artifacts`, and `validation`.

For any additional or differently named original `output_contract` field, populate
`draft.result_fields`. Use `$use` instead of manually duplicating large structures:

```json
{
  "result_fields": {
    "knowledge_graph": {"$use": "graph"},
    "query_results": {"$use": "queries"},
    "task_answer": {
      "text": "Task-specific, evidence-calibrated answer.",
      "evidence": [{"source_id": "ACTUAL_SOURCE", "paragraph_id": "ACTUAL_JATS_ID", "quote": "Exact original excerpt.", "evidence_type": "author_direct"}]
    }
  }
}
```

Narrative answers must retain the source's qualifiers, conditions and uncertainties. The
compiler enforces presence and JSON types declared by the contract; it cannot validate the
semantics of arbitrary custom fields.

## 7. Build, inspect and repair

```bash
python "$S/scripts/kg.py" build \
  --work /app/work --output /app/output --draft /app/work/draft.json
```

The command validates, aligns, executes queries, renders previews and writes:

- `result.json`: complete projected result with `case_id`, status, uncertainties and changes;
- `graph.json`, `graph.graphml`, `graph.jsonld`, `graph.md`: editable/queryable exports;
- `queries.json`: actual query results and evidence;
- `graph.svg` and a real rendered `graph.png`: generated previews, not source-paper figures.

If validation fails, the partial result and available artifacts remain on disk. Both source
IDs must contribute at least one validated entity and directed relation before success is
possible. Exports are isolated: a failed GraphML/SVG/PNG export is named in `validation` /
`uncertainties`, its stale file is removed, and other current artifacts are still retained.
`queries.json` is written before the final `result.json` checkpoint; if this convenience
export fails, the graph and all executed queries remain embedded in a partial `result.json`.
Unexpected projection/schema errors likewise retain that compiled graph instead of replacing
it with an empty shell. Fix only the named draft fields and rerun `build`; never hand-edit
compiler-derived arrays in `result.json`. Inspect `graph.md`, the query results and `graph.png`,
then recheck the independent coverage checklist. Do not claim a benchmark score or official-case
result.

## Failure handling and limits

- **Missing/unreadable case or material:** `init` leaves a partial `result.json` with the
  failing stage, error and a manual-handoff instruction. Do not substitute domain knowledge.
- **Corrupt work index/contract or unreadable draft:** `build` replaces any stale success JSON
  with a partial failure result and `artifacts=[]`. Rerun `init` to rebuild corrupt work files,
  then restore the case-specific draft and compile again.
- **Only one source ID or duplicate formats:** stop graph merging and report that two
  independent papers were not established.
- **Unresolved entity identity:** use `unresolved` or `keep_separate`; never merge to improve
  connectivity.
- **Source conflict or unreported value:** preserve separate claims and add `conflicts` or
  `uncertainties`; do not average, reconcile or infer values.
- **No query match:** return the executed empty result and its uncertainty; do not fabricate
  an edge to make the query succeed.
- **PNG renderer unavailable:** SVG/GraphML remain available and status is partial with an
  explicit preview limitation. Use the pinned scientific-Python environment with Matplotlib.
- **Blocked `result.json` or output path:** during `init`, `early_partial_write_failed` is
  distinguished from bad materials and successfully parsed source metadata is retained. The
  writer does not delete an unknown blocking file/directory. It tries
  `output/recovery-result.json`, then `work/recovery-result.json`;
  the recovery JSON is explicitly partial and `run_status.recovery_result` names its location.
  Restore a writable formal `/app/output/result.json` before treating a later run as complete.
- **Unexpected non-`KGError` at any command entry:** the main entry emits structured JSON
  rather than a Python traceback and makes the same best-effort partial/recovery write. If
  every filesystem target is unavailable, the stderr report honestly contains `recovery_error`.
- **Large graph:** exports contain the full graph, but the automatic circular preview is only
  a visual inspection aid. Queries and evidence files are authoritative. Cross-paper protected
  instance candidates require pairwise review and can grow quadratically; keep extraction
  scoped to the task instead of padding the draft and exhausting the 900-second/model budget.

## Minimal synthetic example

`examples/synthetic/` contains two entirely synthetic paper texts, a manifest, a case
contract and a draft. It is an interface example, not an official case or scientific data.
See `examples/synthetic/README.md` for the exact invocation and illustrative output.
