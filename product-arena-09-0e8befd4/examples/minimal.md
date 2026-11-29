# Minimal synthetic example

**This is an illustrative interface example, not an official case or a real research result.** It demonstrates the complete input → evidence draft → build → output flow.

## Input

`/input/case.json`:

```json
{
  "case_id": "synthetic-demo-001",
  "output_contract": {
    "case_id": "string",
    "claims": "array",
    "task_response": "string",
    "status": "string",
    "sources": "array",
    "uncertainties": "array",
    "change_records": "array"
  }
}
```

`/input/task.md`:

```text
Extract the reported recovery effect.
```

`/input/source.txt`:

```text
Synthetic demonstration source; no real experiment was performed.
In the imaginary trial, compound X increased recovery by 20% compared with placebo.
```

Initialize:

```bash
python /skills/weekly-skill/scripts/nanopub.py init \
  --input /input --work /app/work --output /app/output
```

Suppose `search --query "recovery"` returns unit `d01:u00002` for the second line. The unit ID is illustrative and must come from actual output.

## Independent coverage

`/app/work/coverage.json`:

```json
{
  "items": [
    {
      "required_id": "R1",
      "task_quote": "Extract the reported recovery effect.",
      "status": "covered",
      "claim_ids": ["C001"]
    }
  ]
}
```

## Claim and evidence draft

`/app/work/claims.json`:

```json
{
  "claims": [
    {
      "id": "C001",
      "statement": "In the imaginary trial, compound X increased recovery by 20% relative to placebo.",
      "subject": "compound X",
      "predicate": "increases",
      "object": "recovery by 20% relative to placebo",
      "support_status": "supported",
      "qualifiers": {"study": "imaginary trial"},
      "evidence": [
        {
          "evidence_id": "E1",
          "source_id": "d01",
          "unit_ids": ["d01:u00002"],
          "quote": "In the imaginary trial, compound X increased recovery by 20% compared with placebo.",
          "role": "direct"
        }
      ],
      "numeric_bindings": [{"value": "20%", "evidence_id": "E1"}],
      "confidence": {
        "level": "high",
        "basis": "The complete scoped synthetic statement is directly present in one source unit."
      },
      "semantic_review": {
        "atomic": true,
        "scope_preserved": true,
        "direction_checked": true,
        "negation_checked": true,
        "evidence_supports": true,
        "numeric_context_checked": true,
        "notes": "Synthetic example only; the result is relative to placebo."
      }
    }
  ]
}
```

Complete the initialized `/app/work/sources.json` with the verified synthetic title and source-unit metadata evidence. A real case must use actual bibliographic metadata rather than this demonstration text.

## Contract projection

`/app/work/result-draft.json`:

```json
{
  "case_id": "synthetic-demo-001",
  "claims": {"$use": "claims"},
  "task_response": {"$use": "C001", "field": "statement"},
  "status": {"$use": "status"},
  "sources": {"$use": "sources"},
  "uncertainties": {"$use": "uncertainties"},
  "change_records": {"$use": "change_records"}
}
```

Build:

```bash
python /skills/weekly-skill/scripts/nanopub.py build \
  --work /app/work --output /app/output
```

## Illustrative output excerpt

```json
{
  "case_id": "synthetic-demo-001",
  "claims": [
    {
      "id": "C001",
      "statement": "In the imaginary trial, compound X increased recovery by 20% relative to placebo.",
      "predicate": "increases",
      "evidence": [
        {
          "evidence_id": "E1",
          "source_id": "d01",
          "pdf_page": null,
          "bbox": null,
          "locations": [
            {
              "unit_id": "d01:u00002",
              "pdf_page": null,
              "bbox": null,
              "locator": "line=2"
            }
          ]
        }
      ]
    }
  ],
  "task_response": "In the imaginary trial, compound X increased recovery by 20% relative to placebo.",
  "status": "success",
  "uncertainties": []
}
```

The actual builder also retains subject, object, qualifiers, numeric bindings, confidence, semantic review, source/quote hashes, sources, validation and change records. It writes `run-status.json`, `nanopublications.json`, `nanopublications.trig` and `validation.json`. The shown excerpt is shortened for readability and must not be treated as the full schema.
