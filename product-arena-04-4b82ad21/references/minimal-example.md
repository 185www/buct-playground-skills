# Minimal synthetic invocation example

**This example is entirely synthetic and illustrates only the interface. It is not an official case, a prepared answer, or a measured benchmark result.**

## Input

Directory layout:

```text
/input/
├── case.json
├── task.md
└── materials/
    ├── target.md
    └── prior.md
```

`case.json`:

```json
{
  "case_id": "synthetic-demo-001",
  "output_contract": {
    "type": "object",
    "properties": {
      "case_id": {"type": "string"},
      "status": {"type": "string", "enum": ["complete", "partial", "failed"]},
      "manuscript": {"type": "string"},
      "sources": {"type": "array", "items": {"type": "object"}},
      "evidence_map": {"type": "array", "items": {"type": "object"}},
      "uncertainties": {"type": "array", "items": {"type": "object"}},
      "change_records": {"type": "array", "items": {"type": "object"}}
    },
    "required": ["case_id", "status", "manuscript", "sources", "evidence_map", "uncertainties", "change_records"]
  }
}
```

`task.md`:

```text
Write a concise evidence-linked Introduction and Related Work in English.
Use numeric citations and do not add facts beyond the supplied materials.
```

`materials/prior.md`:

```text
Prior A evaluates a retrieval-assisted drafting baseline on abstracts.
The evaluation does not assess claim alignment against full-paper evidence.
```

`materials/target.md`:

```text
Methods. The present synthetic method attaches each drafted claim to a source-index entry.
```

The actual source IDs are assigned by `init`; do not assume them from filenames.

## Invocation

```bash
S=/skills/weekly-skill
python3 "$S/scripts/evidence_workbench.py" init \
  --input /input --work /app/work --output /app/output

# Read task.md, run.json, source_index.json, and the extracted actual sources.
python3 "$S/scripts/evidence_workbench.py" show \
  --work /app/work --source <assigned-prior-source-id> --max-lines 80
```

The initializer creates the full `/app/work/draft.json` skeleton and an honest partial `/app/output/result.json`. Complete the source decisions, claims, reference metadata, group, gap, contribution, and all four manuscript roles using the assigned IDs.

## Bound draft excerpt

The following is an illustrative **excerpt**, not a complete draft. `S002` is used only as a hypothetical ID returned by the inventory.

```json
{
  "id": "C001",
  "type": "external_limitation",
  "statement": "Prior A does not assess claim alignment against full-paper evidence.",
  "reference_keys": ["priorA2025"],
  "basis_claim_ids": [],
  "evidence": [
    {
      "source_id": "S002",
      "quote": "The evaluation does not assess claim alignment against full-paper evidence.",
      "lines": "2"
    }
  ]
}
```

Its marked manuscript clause is:

```text
Prior A does not assess claim alignment against full-paper evidence. [[claim:C001]]
```

The corresponding reference record must copy the actual title, authors, year, and venue from supplied metadata. If those fields are absent, the metadata gap remains explicit; values are not invented.

After filling the generated skeleton:

```bash
python3 "$S/scripts/evidence_workbench.py" build --work /app/work --output /app/output
```

## Illustrative output

For a complete, validated synthetic draft, `result.json` has this shape (values abbreviated here only for presentation):

```json
{
  "case_id": "synthetic-demo-001",
  "status": "partial",
  "manuscript": "See the actual generated /app/output/manuscript.md",
  "sources": [{"source_id": "S002", "path": "materials/prior.md"}],
  "evidence_map": [{"id": "C001", "type": "external_limitation"}],
  "uncertainties": [{"kind": "material_gap", "message": "Illustrative missing reference metadata remains unresolved."}],
  "change_records": [{"type": "generated", "reason": "Initial composition from synthetic materials."}]
}
```

The displayed status is intentionally `partial` because this documentation supplies only an excerpt and deliberately unresolved metadata. A real run obtains `complete` only when the full graph, manuscript, metadata, contract, and audits satisfy the requirements. Actual output files include the clean Markdown manuscript, a complete structured `manuscript.json` (with stable section/paragraph IDs and variants), structured and human-readable evidence maps, bibliography, source coverage, changes, uncertainties, and audit.

## Reusable synthetic regression controls

When maintaining the Skill, test both acceptance and rejection; never tune rules only to make negative fixtures fail. The following controls use only invented materials and are not official results:

| Control | Expected behavior |
| --- | --- |
| Complete four-role manuscript with reciprocal gap/contribution links | `complete`; clean full-text Markdown and JSON artifacts |
| `20.0` in a faithful paraphrase with `20` in the excerpt | No numeric warning solely for equivalent notation |
| `30` in the paraphrase with `20` in the excerpt | `numeric_evidence_review` warning; inspect and correct the actual semantic error |
| Two-source claim with a supporting excerpt from each source | No citation-scope warning |
| Multi-source claim lacking a separate excerpt for one source | `citation_evidence_scope_review` warning, not an automatic formatting-based rejection |
| Two basis claims from only one paper in a multi-work group | `group_synthesis_scope`; result remains partial |
| One-way or absent gap/contribution response link | Reciprocity/`unaddressed_gap` error; result remains partial |
| String-valued evidence/group/source/gap/contribution contract fields | Readable text, not a JSON-encoded array wrapper |
| Object-valued manuscript or language-variant field | Complete structured title/section/paragraph document |

Passing these controls does not prove source semantics, official-case performance, or improvement over a base Agent. Keep a focused human/Agent semantic review after every substantive change.
