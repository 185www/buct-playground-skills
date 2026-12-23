# Minimal synthetic example — not a public case or formal answer

This example only demonstrates invocation and the process-file layout. It does not include a generated image, a public case, a platform result, or evidence of a generation test.

Assume a synthetic case `SYNTH-TWO-NODES` has one existing 1200 × 675 figure with exactly two nodes: `Feed A` followed by `Reactor R-1`, flowing left-to-right. The case assigns `feed-a-v1` and `reactor-r1-v1`, requires editable SVG/PNG, and defines its own closed `output_contract`. The arrow label is exactly `2.0 mL min⁻¹`. These are invented fixture values, not experimental data.

```bash
S=/skills/weekly-skill
python3 "$S/scripts/serieskit.py" scan --input-dir /input --work /app/work
# Inspect the actual figures; write science-inventory.json, asset-map.json,
# style.json, and figure-specs/F01.json from the case, not from this example.
# Save the exact prompt, call the real image generate/edit tool for F01,
# then record the observed output:
python3 "$S/scripts/serieskit.py" record \
  --record /app/work/generation-records/gen-f01-r1.json \
  --log /app/work/generation-log.jsonl
# Copy final assets to /app/output/assets and the two configurations to output.
python3 "$S/scripts/serieskit.py" render \
  --spec /app/work/figure-specs/F01.json \
  --assets /app/work/asset-map.json --style /app/work/style.json \
  --output-svg /app/output/figures/F01.svg \
  --output-png /app/output/figures/F01.png \
  --render-record /app/work/render-records/F01.json
python3 "$S/scripts/serieskit.py" check \
  --inventory /app/work/science-inventory.json \
  --assets /app/work/asset-map.json --style /app/work/style.json \
  --spec-dir /app/work/figure-specs --output-dir /app/output \
  --generation-log /app/work/generation-log.jsonl --require-generation \
  --render-record-dir /app/work/render-records \
  --report /app/work/validation-report.json
python3 "$S/scripts/serieskit.py" validate-result \
  --case /input/case.json --result /app/output/result.json \
  --schema /app/work/result-contract.json \
  --report /app/work/result-validation.json
python3 "$S/scripts/serieskit.py" contact-sheet \
  --inventory /app/work/science-inventory.json --output-dir /app/output \
  --output /app/work/series-contact-sheet.png
```

Use `--schema` only when the case contract is not directly supported JSON Schema. Use `--render-record-dir` when per-figure render records exist; a spec/SVG/PNG hash mismatch means the delivered file is stale and must be rerendered. If the current case supplies different paths or fields, those replace this example. A successful render is not evidence that a model generated anything; the separately verified real tool record and visual review are required.
