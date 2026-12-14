# Interface, dependencies, and degradation

## Actual CLI

The installed Skill root is `/skills/weekly-skill`; all script paths below are relative to that root. Every command accepts the shown options; there is no hidden submission or network command.

```text
workflow.py discover [--input /input] [--work /app/work] [--output /app/output]
workflow.py run      [--input /input] [--work /app/work] [--output /app/output]
                     --plan PLAN [--invalidate {import,clean,analyze,visualize,report}]
                     [--deadline-seconds 780]
workflow.py resume   [--input /input] [--work /app/work] [--output /app/output]
                     --plan PLAN [--invalidate {import,clean,analyze,visualize,report}]
                     [--deadline-seconds 780]
workflow.py audit    [--input /input] [--work /app/work] [--output /app/output] --plan PLAN
```

`run` and `resume` use the same only-if-valid engine. The separate name makes operator intent explicit. `audit` is read-only with respect to canonical results; it writes the actual audit report to `/app/output/audit.json`. Use `python3 scripts/workflow.py COMMAND --help` for the authoritative argument list.

## Runtime resources

| Resource | Required for | Tested development version | If unavailable |
|---|---|---|---|
| Python 3 | all stages | 3.12.4 | fail clearly; no alternative runtime is emulated |
| NumPy 2.3.2 / pandas 2.3.1 | import, cleaning, statistics | actual local test | stage failure; preserve prior valid artifacts |
| SciPy 1.16.1 | inferential p-values and t intervals | actual local test | requested inference becomes unsupported/fails honestly; descriptions remain when possible |
| Matplotlib 3.10.9 | PNG/SVG and plotting data | actual local test | local figure failure/partial; statistics remain |
| openpyxl 3.1.5 | XLSX | actual local test | spreadsheet import failure |
| xlrd 2.0.1 | legacy XLS | installed for the real UCI XLS test | legacy spreadsheet import failure |
| LibreOffice 24.2.7.2 | optional editable DOCX/PPTX and PDF rendering | actual local detection | requested Office export is partial; Markdown/statistics remain |
| Poppler `pdftoppm` 24.02.0 | optional first-page Office PNG preview | actual local detection | preview failure is reported; no placeholder image |

The platform topic declares scientific-python and SQLite resources, so the normal path requires no network. Do not attempt package installation during a limited official case unless the environment explicitly permits it and a required package is absent. For a controlled development environment, the exact additional legacy-Excel dependency can be installed with `python -m pip install xlrd==2.0.1`. XLSX/XLS support relies on pandas' documented engines.

## Files and outputs

Inputs are never modified. `/app/work` contains discovery, plan, canonical result, manifest, raw/joined records, cleaning ledger, analysis results, and stage errors. `/app/output` contains:

- `result.json`: exact closed contract projection with `case_id`, status, sources, uncertainty, and change records;
- `cleaned.csv`, `cleaning-ledger.csv`: retained and excluded rows plus row-level decisions;
- `analysis-results.json`, `analysis-results.csv`: canonical analyses and a flat review table;
- `figures/*.png`, `*.svg`, `*.plot-data.csv`: actual rendered/editable figures and their exact data;
- `report.md`, optional `report.html`: preliminary after each stage and final after audit;
- `provenance.json`, `run-manifest.json`, `audit.json`: source/stage hashes and final checks;
- only when requested and successful: `report.docx`/`report.pptx`, `report.pdf`, `report-preview.png`.

Runtime outputs may be large and binary; none belongs in the Skill's UTF-8 text submission resources.

## Degradation policy

Unreadable input, missing required fields, conflicting units, unapproved join fan-out, and contract conflicts fail closed. Invalid numeric text fails unless explicitly downgraded to missing. Empty required queries fail; intentional empty sources need `allow_empty` and a schema-compatible task. Unsupported statistics produce descriptive/partial output rather than forced inference. Optional HTML/Office or individual figure failures retain analysis results and identify the missing artifact.

Atomic writes reduce partial-file risk. A permissions failure is categorized separately from an analysis problem. A 780-second default deadline reserves final inspection time; deterministic errors are not blindly retried. One focused `resume` after correction is preferable to repeated full runs. A no-change resume reuses valid stages; corrupting any declared cache artifact rebuilds that stage and every downstream stage.
