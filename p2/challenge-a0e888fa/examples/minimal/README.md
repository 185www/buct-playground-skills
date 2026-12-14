# Minimal invocation and illustrative output shape

This is a **synthetic interface example, not an official case or expected official answer**.

```bash
S=/skills/weekly-skill
PYTHONDONTWRITEBYTECODE=1 python3 "$S/scripts/cleaning.py" run --input /input --work /app/work --output /app/output
PYTHONDONTWRITEBYTECODE=1 python3 "$S/scripts/verify_outputs.py" --input /input --output /app/output --report /app/output/independent_verification.json
```

To exercise this bundled example outside the evaluator, replace `/input` with this example's `input/` path and choose writable work/output directories.

The run writes `cleaned.csv`, `raw_records.jsonl`, `audit_records.jsonl`, `change_records.jsonl`, `missingness.csv`, `duplicate_review.json`, `quality_report.json`, `quality_report.md`, `resolved_rules.json`, `provenance.json`, `independent_verification.json`, and `result.json`. In this example, the source has 11 records; the reproducible workorder keeps the first of two identical `S1/B1` records and keeps `S1/B2` separate. `ND`, `-999`, blank, and `NA` become the configured missing representation `NA` with four different audit categories; source `0` remains numeric zero. The value `250 mg/L` is retained with a soft-QC flag. These statements describe only the bundled synthetic input.

An illustrative closed result shape (values intentionally elided, so this is not a runnable expected-output file):

```json
{
  "case_id": "SYNTHETIC-MINIMAL-001",
  "status": "success or partial according to actual verification",
  "cleaned_records": ["<records projected from cleaned.csv>"],
  "quality_report": {"input_rows": "<recomputed>", "final_rows": "<recomputed>"},
  "sources": ["<actual input hashes>"],
  "uncertainty": ["<actual unresolved items, if any>"],
  "change_records": ["<actual per-field audit records>"]
}
```
