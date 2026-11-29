# Directed relation and query reference

## Predicate semantics

Read each row as **subject —predicate→ object**. Keep the source's direction and qualifiers;
do not reverse a passive sentence mechanically. `other` is an escape hatch only when the
custom meaning is explicitly defined in the result and supported by evidence.

| Predicate | Intended meaning and guardrail |
|---|---|
| `uses` | Subject study/sample/method uses the object method, material, software or resource. Mere mention is insufficient. |
| `compares` | Subject is compared with object. Does not establish which is better or whether a difference is significant. |
| `outperforms` | Subject is reported to outperform object under the recorded conditions. Requires direct comparative evidence; never infer from unrelated values across papers. |
| `supports` | Subject evidence/finding supports the object claim. Direction is supporter → supported claim. |
| `contradicts` | Subject claim/evidence conflicts with object claim. Preserve both source scopes. |
| `measures` | Subject measurement/method measures the object metric, material or phenomenon. |
| `evaluates` | Subject method/model/study evaluates the object task, metric or system. |
| `reports` | Subject paper/finding reports the object measurement/finding. Do not use to hide an unsupported causal edge. |
| `has_condition` | Subject experiment/sample/relation has the object condition. Object must be typed `condition`. Prefer the closest defensible subject scope. |
| `has_value` | Subject sample/metric/result has the object measurement or metric. Object must be `measurement` or `metric`; conditions remain bound to the same source. |
| `part_of` | Subject component belongs to object whole. Do not use for loose topical relatedness. |
| `causes` | Subject causes object only when the paper's design and statement support causal language; association alone is insufficient. |
| `increases` | Subject intervention/variable increases object metric/outcome under recorded conditions. |
| `decreases` | Subject intervention/variable decreases object metric/outcome under recorded conditions. |
| `associated_with` | Subject is associated with object without causal direction. Preserve polarity and uncertainty. |
| `synthesized_by` | Subject sample/material is synthesized by object method/process. Object must be `method` or `process`. |
| `characterized_by` | Subject sample/material is characterized by object method. Object must be `method`. |
| `trained_on` | Subject model is trained on object dataset. Object must be `dataset`. |
| `tested_on` | Subject model/method is tested on object dataset/sample/task. Object must have one of those types. |
| `instance_of` | Subject source-specific instance is an instance of object reusable concept. Does not merge two instances. |

For `compares`, `outperforms`, `causes`, `increases`, `decreases`, and `has_value`, record
`condition_status`. A condition attached to a figure-caption specimen cannot automatically be
attached to a result from a different figure or method. If the source does not establish that
the same specimen/batch was used, retain separate sample nodes and record the gap.

## Evidence and claim origin

- Current authors' experimental/method statements use `current_authors` with
  `author_direct`, `author_methods`, or `author_interpretation` as appropriate.
- A statement about another study uses `cited_prior_work` with `cited_prior_work` evidence,
  even when the citing authors endorse it. It is not equivalent to the current paper's own
  experiment.
- Reader-generated cross-paper synthesis uses `synthesis` plus `inferred`; it must never be
  presented as a direct result reported by either paper.
- `polarity=negated` records a supported negative statement. `polarity=uncertain` records
  hedged or unresolved language. Do not convert either to an unqualified assertion.
- Statistical significance, comparator identity, uncertainty intervals and units must be
  present in the evidence to appear in a relation or measurement. Absence of significance is
  not evidence of equality.

## Query operators

All query results are computed after entity alignment, so either a source member ID or its
retained canonical ID can be used as input. Results contain canonical node/edge IDs, result
subgraphs, supporting evidence and a no-result uncertainty where applicable.

### `neighbors`

Traverse a directed neighborhood up to depth 3.

```json
{
  "op": "neighbors",
  "entity_id": "P-SAMPLE-001",
  "direction": "out",
  "predicates": ["uses", "has_condition"],
  "max_depth": 1
}
```

- `entity_id`: required declared entity/member ID.
- `direction`: `out`, `in`, or `both`; required.
- `predicates`: optional list; omit to allow all predicates.
- `max_depth`: integer 1–3, default 1.

### `path`

Find up to 10 directed paths, respecting a maximum depth of 5.

```json
{
  "op": "path",
  "source_entity_id": "P-SAMPLE-001",
  "target_entity_id": "P-METRIC-001",
  "direction": "out",
  "max_depth": 4
}
```

Both endpoints and direction are required. No path means no matching path in the constructed
graph, not proof that the papers contain no relevant statement.

### `relations`

Filter directed edges by entity, predicate and source.

```json
{
  "op": "relations",
  "entity_id": "S-SAMPLE-001",
  "direction": "out",
  "predicates": ["has_value"],
  "source_id": "paper-B"
}
```

`direction` is required. `entity_id`, `predicates`, and `source_id` are optional filters.
With `out`, the entity must be the subject; with `in`, it must be the object; `both` permits
either. This is useful for comparing source-specific values without combining them.

### `evidence` (additional audit query)

```json
{"op":"evidence","source_id":"paper-A","paragraph_id":"body/sec[3]/p[2]"}
```

Return nodes and edges bound to a particular paragraph. This operator supports provenance
auditing but does not count as one of the three required directed queries.

## Recommended minimum query set

Unless `task.md` specifies other questions, use three non-duplicative queries that exercise:

1. a primary-paper outgoing method/sample/result neighborhood;
2. a secondary-paper outgoing result or condition neighborhood;
3. a directed path or cross-source concept inspection that demonstrates alignment without
   merging instances.

Add a no-result query for a requested but unsupported relation when that clarifies the
boundary. Inspect each returned edge's original quote before accepting the answer.
