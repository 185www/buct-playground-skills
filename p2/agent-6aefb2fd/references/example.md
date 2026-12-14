# Minimal synthetic example

This is a deliberately small **synthetic development example**, not an organizer case, whiteboard, or prepared official answer. The input files are in `examples/minimal-synthetic/`: two CSV tables, `case.json`, `task.md`, and a plan. One exact duplicate and one missing response are intentional.

From the installed Skill root, choose disposable work/output directories and run:

```bash
python3 scripts/workflow.py run \
  --input examples/minimal-synthetic \
  --work /tmp/lineage-example-work \
  --output /tmp/lineage-example-output \
  --plan examples/minimal-synthetic/plan.json \
  --deadline-seconds 120

python3 scripts/workflow.py audit \
  --input examples/minimal-synthetic \
  --work /tmp/lineage-example-work \
  --output /tmp/lineage-example-output \
  --plan examples/minimal-synthetic/plan.json
```

Expected invariants for independent checking (all refer only to the labelled synthetic data):

- 9 joined input rows, 1 exact duplicate excluded, 8 retained rows, and 1 retained missing response;
- explicit g→mg conversion with factor 1000; no imputation;
- group A: response values 10000, 12000, 11000 mg, $n=3$, mean 11000 mg, sample SD 1000 mg;
- group B: 14000, 16000, 15000, 18000 mg, $n=4$, mean 15750 mg;
- Welch contrast is A−B = −4750 mg with 7 complete observations;
- the boxplot's plotting-data CSV contains exactly those 7 numeric observations and record IDs, not 8 or 9 rows;
- the report, analysis CSV/JSON, figure caption, and closed `result.json` use these same counts and values;
- `run-manifest.json` shows all five stages complete and `audit.json` is valid.

The second resume should reuse every valid stage without increasing attempt counts or duplicate counts. Deleting or altering a declared cached analysis artifact and resuming must rebuild analysis, visualization, and report while reusing valid import/clean stages.

No generated output from this example is shipped in the candidate; the commands produce real artifacts at invocation time.
