# Minimal synthetic example

**This is a synthetic interface example, not an official case, scientific result, or prepared answer.**

Suppose `/input` contains `case.json`, `task.md`, and a small `config.yaml` containing `seed: 17`. The task asks for a short experimental-settings paragraph and a source map.

## Calls

```bash
S=/skills/weekly-skill
python "$S/scripts/methods_workbench.py" init --input /input --work /app/work --output /app/output
python "$S/scripts/methods_workbench.py" search --work /app/work --query seed --context 1
```

The search response identifies a source such as `S001`, path `config.yaml`, and locator `L3`; use the actual returned values rather than assuming these labels.

One possible `/app/work/facts.jsonl` row after reading the source is:

```json
{"fact_id":"F001","category":"setting","name":"random seed","statement":"The configured random seed is 17 for the synthetic example run.","value":17,"unit":null,"scope":{"run":"synthetic-example"},"source_id":"S001","locator":"L3","quote":"seed: 17","target":"The configured random seed is 17","status":"reported"}
```

A minimal `/app/work/chapter.md` could contain:

```text
The configured random seed is 17 for the synthetic example run. The supplied materials do not report the software dependency versions.
```

The corresponding `/app/work/gaps.jsonl` row is:

```json
{"gap_id":"G001","category":"reproducibility","kind":"missing","description":"Software dependency versions are not reported in the supplied synthetic materials.","affected_claims":[],"competing_sources":[],"reproduction_impact":"The exact software environment cannot be reconstructed.","needed_from_author":"Which dependency versions and lock file were used?","severity":"material","status":"open"}
```

Because this example requests only a short settings paragraph, `/app/work/coverage.json` records the other baseline categories as out of scope with task-specific reasons. **Do not reuse these exclusions for a full Methods/Experiments request; that normal path requires connected chapter prose covering all applicable elements in `references/method.md`, section 4, not this deliberately narrow miniature.**

```json
{
  "steps": {"status":"not_applicable","reason":"Only an experimental-settings paragraph was requested."},
  "parameters": {"status":"not_applicable","reason":"The synthetic request includes the seed as a setting, not a parameter table."},
  "datasets_splits": {"status":"not_applicable","reason":"No dataset description was requested or supplied."},
  "controls_comparisons": {"status":"not_applicable","reason":"No comparison was requested."}
}
```

The setting fact and reproducibility gap cover the other two baseline groups. Finalize the editable chapter and structured result:

```bash
python "$S/scripts/methods_workbench.py" finalize --work /app/work --output /app/output --status complete
```

The abbreviated illustrative result shape is:

```json
{
  "case_id": "synthetic-example",
  "status": "complete",
  "main_result": "The configured random seed is 17 ...",
  "fact_source_map": [{"fact_id":"F001","source_id":"S001","locator":"L3"}],
  "uncertainties": [{"gap_id":"G001","kind":"missing"}],
  "changes": []
}
```

Actual `result.json` also contains every field in the case's original `output_contract`; the exact field names and types come from that contract, not from this example.
