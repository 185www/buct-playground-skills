# Minimal synthetic invocation

**This is an entirely synthetic interface example, not an official test case, a real paper,
or a prepared formal answer.** DOIs beginning `10.0000`, supplier names, paragraphs, values,
and alignment decisions exist only to exercise the workflow.

## Input files

- `case.json`: `case_id` and a JSON-Schema-style `output_contract`;
- `corpus-manifest.json`: two distinct source IDs, independent metadata and licences;
- `primary-material.json`: three synthetic primary-paper paragraphs;
- `secondary-material.json`: three synthetic secondary-paper paragraphs;
- `draft.json`: source-bound entities, directed relations, alignment decisions and five query
  specifications for those synthetic paragraphs.

The example deliberately distinguishes a shared graphene oxide material concept and FTIR
method concept from two different physical samples, two temperatures (25 °C and 35 °C), and
two measurements (120 mg/g and 80 mg/g). These numbers are synthetic and have no scientific
interpretation.

## Invocation

For an installed Skill:

```bash
S=/skills/weekly-skill
python "$S/scripts/kg.py" init \
  --input "$S/examples/synthetic" --work /tmp/kg-demo-work --output /tmp/kg-demo-output
cp "$S/examples/synthetic/draft.json" /tmp/kg-demo-work/draft.json
python "$S/scripts/kg.py" candidates \
  --work /tmp/kg-demo-work --draft /tmp/kg-demo-work/draft.json
python "$S/scripts/kg.py" build \
  --work /tmp/kg-demo-work --output /tmp/kg-demo-output --draft /tmp/kg-demo-work/draft.json
```

For a source checkout, set `S` to that checkout's root instead. Python 3.10+ and Matplotlib
are required for the full preview workflow; no network access is used.

## Illustrative output (synthetic example only)

The supplied fixture produces this console summary:

```json
{
  "status": "success",
  "case_id": "synthetic-demo",
  "nodes": 10,
  "edges": 9,
  "queries": 5,
  "errors": []
}
```

The generated `/tmp/kg-demo-output/result.json` contains the complete projected structure;
`graph.graphml`, `graph.json`, `graph.jsonld`, `graph.md`, `graph.svg`, `graph.png`, and
`queries.json` contain the actual exports and executed query results. The fifth query is an
intentional no-result example: it records that no supported `outperforms` edge exists in the
constructed graph, not that such a relation is absent from science generally.
