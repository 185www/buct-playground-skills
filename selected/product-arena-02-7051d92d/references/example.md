# Synthetic minimal invocation example

**This is an explicitly synthetic interface example, not an official case, prepared answer, benchmark result, or claim about platform performance.**

## Input

Suppose `case.json` has `case_id: "SYNTHETIC-001"`, an `output_contract` requesting `polished_text`, `change_log`, `source_map`, `uncertainties`, and `status`, and the following exact source text:

```text
The results suggests that treatment X may increases Y by 2.5% relative to the control [1]. This effect was not observed in the control group.
```

The task is to polish the complete text for a journal article without changing terminology or meaning.

## Invocation

```bash
python /skills/weekly-skill/scripts/polish.py init \
  --case /input/case.json --task /input/task.md --work /app/work --output /app/output
python /skills/weekly-skill/scripts/polish.py segment \
  --work /app/work --source main=/app/work/candidates/C001.txt
```

The segmenter returns stable IDs. Suppose the first is `main:P0001.S01` and the second is `main:P0001.S02`; actual IDs must always be read from `units.jsonl`.

An illustrative `review.json` is:

```json
{
  "case_id": "SYNTHETIC-001",
  "language": "en-US",
  "genre": "journal article",
  "reviewed_units": ["main:P0001.S01", "main:P0001.S02"],
  "changes": [
    {
      "unit_id": "main:P0001.S01",
      "original": "The results suggests that treatment X may increases Y by 2.5% relative to the control [1].",
      "revised": "The results suggest that treatment X may increase Y by 2.5% relative to the control [1].",
      "change_types": ["grammar"],
      "reason": "Correct subject–verb agreement and use the bare infinitive after 'may'; the hedge, value, unit, comparator, and citation are unchanged.",
      "source_refs": ["main:P0001.S01"]
    }
  ],
  "terminology": [],
  "uncertainties": [],
  "semantic_audit": {
    "hedging": "preserved: may remains may",
    "negation": "preserved: the second sentence remains unchanged",
    "causality": "preserved; no causal wording added",
    "scope": "relative to the control remains unchanged",
    "citations": "[1] remains unchanged",
    "numbers_units": "2.5% remains unchanged"
  },
  "field_values": {}
}
```

Assemble and verify:

```bash
python /skills/weekly-skill/scripts/polish.py assemble --work /app/work --output /app/output
python /skills/weekly-skill/scripts/polish.py verify --work /app/work --output /app/output
```

## Illustrative output

The generated `polished.md` contains the complete text:

```text
The results suggest that treatment X may increase Y by 2.5% relative to the control [1]. This effect was not observed in the control group.
```

The generated `change_log.json` contains one changed-unit record with original, revised, `grammar`, the concrete reason, source location, and source reference. `source_map.json` contains both source units, including the unchanged second sentence. `result.json` carries `case_id: "SYNTHETIC-001"`, the complete polished text and change/source records, `uncertainties: []`, and `status: "complete"` only if the audits and required-field checks pass.
