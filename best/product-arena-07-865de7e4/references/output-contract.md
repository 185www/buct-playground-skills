# Output contract, evidence, and reproducibility

## Single-writer rule

Treat `/app/output/result.json` as helper-owned. Add agent-authored content to `/app/work/result-details.json`, then run `finalize`. The helper owns `case_id`, artifact paths and hashes, file differences, build state, and compiler metadata. It merges custom fields required by the case's original `output_contract`.

The initial details file is an interface scaffold, not a result. Replace its empty arrays and false review flags with actual case-specific content.

## Agent-authored fields

```json
{
  "status": "partial",
  "main_result": {
    "summary": "Short factual description of the delivered work."
  },
  "evidence": [
    {
      "id": "E1",
      "claim": "The exact fact, value, notation, citation, or structural decision being mapped.",
      "source_file": "Original relative path, such as materials/paper.pdf or project/main.tex",
      "locator": "PDF page and object, or section/equation/table, or source file lines",
      "quote": "Shortest sufficient source excerpt when available; otherwise an empty string with a precise locator",
      "target": "manuscript/main.tex:42 or another precise delivered location"
    }
  ],
  "uncertainties": [
    {
      "item": "Missing, conflicting, unreadable, or human-confirmation content",
      "reason": "What the supplied material does and does not establish",
      "blocking": false
    }
  ],
  "limitations": ["Material or verification limits that remain despite completion."],
  "change_notes": [
    {
      "path": "main.tex",
      "lines": "42-45",
      "before": "Short original fragment or identifier",
      "after": "Short revised fragment or identifier",
      "reason": "Task requirement or compile/source defect addressed",
      "evidence_ids": ["E1"]
    }
  ],
  "review": {
    "task_requirements_checked": false,
    "source_fidelity_checked": false,
    "rendered_output_checked": false,
    "evidence_empty_reason": "",
    "notes": "Name the actual comparisons and render checks performed."
  }
}
```

`change_notes[].path` is relative to the working project; `manuscript/` prefixes are also accepted. The automatic `changes.json` supplies hashes, added/deleted status, and line counts. A change note supplies intent and provenance; neither replaces the other.

Evidence entries require nonempty `claim`, `source_file`, `locator`, and `target`. Use a source excerpt short enough to be auditable but sufficient to preserve conditions, negation, units, and statistical meaning. For an unchanged compile-only project, evidence can be empty only with a real `review.evidence_empty_reason`.

For an authored manuscript, make `target` identify the delivered section and, where applicable, the figure, table, equation, or citation. A citation needs both supporting source content and a real bibliography key: `source_file`/`locator` should identify the material supporting the claim, while the target can name the delivered citation and entry. A `.bib` record alone supports only the metadata it actually reports; it is not evidence for the scientific claim. Missing support or metadata belongs in `uncertainties`/`limitations`, not in an invented evidence entry or bibliography record.

Set the three review booleans to `true` only after performing those checks. `task_requirements_checked` includes every requested section and edit, required scholarly objects, and mandatory template fields. `source_fidelity_checked` includes changed scientific content, section/object correspondence, and citation/metadata correspondence. `rendered_output_checked` includes the actual current PDF, including the pages containing changed objects, not merely the existence of a PDF file. Use the existing outline and observed build/render evidence for this single review; no additional review field or artifact is required.

Add all other original `output_contract` fields at the top level of `result-details.json`. Do not use the details file to overwrite deterministic artifact paths or build records.

## Status and uncertainty

- `complete`: all required actions and fields are delivered; the current expected PDF and preview verify against the current main, engine, and source hashes; evidence structure and explicit reviews pass.
- `partial`: useful editable output exists, but a requirement, dependency, review, source mapping, or verification remains incomplete. Explain the exact limits.
- `failed`: no usable requested result can be produced. Still retain readable sources and actual diagnostics when available. `failure` is accepted as an input alias.

Other status strings, including `success`, are invalid and force `partial`. A nonblocking source limitation can accompany `complete`; a `"blocking": true` uncertainty prevents it. Do not mark known missing material as complete merely because the TeX engine exits zero. A compilable fragment or section skeleton does not satisfy a request for a complete manuscript.

## Contract interpretation

The helper supports the case's field-list form and common JSON Schema object constraints:

- `required`, including required names absent from `properties`;
- nested `properties` and `required`;
- `type`, `enum`, `items`, `minItems`, `minLength`, `pattern`, `minimum`, and `maximum`;
- `additionalProperties`, including `false` and schema-valued additional properties.

With an explicit JSON Schema `required` list, unlisted properties are optional and are not synthesized. With a plain field list or field mapping, every listed field is required. Required fields initialized to `null` must be populated; `null` and empty strings block completion. Empty arrays or objects remain possible valid values unless the task or schema (for example `minItems`) requires content. Evidence emptiness additionally requires the explicit review justification described above.

`$ref`, `oneOf`, `anyOf`, `allOf`, and `not` are reported as unsupported rather than silently treated as validated. Do not alter the case contract to remove a constraint. If such a construct occurs, deliver the best actual result and retain the explicit audit limitation.

The Harbor runtime always requires `case_id`. It is therefore allowed and validated even when a strict JSON Schema omits it from `properties` while setting `additionalProperties=false`; all other undeclared fields remain forbidden.

## Build evidence and independent checking

`build_report.json` binds the report to the main file, engine, full command, source-tree fingerprint, expected PDF SHA-256, and actual render checks. `rule_runs` preserves each observed latexmk rule in order; `passes_by_rule` is a normalized maximum-run summary, including qualified rule names such as `bibtex /path/main`. Delivered `.engine.log`, `.fls`, and optional `.blg` files under `build-history/` allow independent log review.

`environment.json` records available TeX/bibliography versions, the environment actually passed to the build, and dependency declarations/paths. Recorder `INPUT` entries are resolved relative to that file's `PWD`; `dependencies.project_inputs` contains those resolved project inputs, while `project_files` hashes every final project file so bibliography databases and other assets not listed by the engine recorder remain covered. These are measurements of the current run, not claims about another machine.

`rebuild.sh` starts from `manuscript/` and writes to `rebuild/` under the output directory. To test delivery completeness, run it after `finalize` and compare the resulting main PDF's page count and extracted text with the delivered PDF. Unless `SOURCE_DATE_EPOCH` and all dependencies are controlled, do not claim byte-for-byte identity. After this optional comparison, the generated `rebuild/` scratch may be removed; retain `manuscript/`, the current PDF, `build-history/`, and the recorded result.

Normal helper builds already use an external fresh directory. Keep any scratch created by separate diagnostic commands out of `manuscript/`, but do not discard supplied source inputs based only on extensions such as `.bbl`, `.ind`, `.gls`, or `.toc`. Clean auxiliary-file handling is a delivery hygiene practice, not an additional validation gate.

`audit.json` states its own scope. Passing structural checks does not prove that a formula, numerical value, citation, or scientific claim is correct; those judgments must remain grounded in the agent's recorded source review.

## Minimal illustrative result

**Synthetic interface example only; not an official case result or score.** For `case_id="demo-latex-001"`, a compile-only task with no factual edits could have this abbreviated result after a real successful run:

```json
{
  "case_id": "demo-latex-001",
  "status": "complete",
  "main_result": {
    "main_tex": "manuscript/main.tex",
    "pdf": "manuscript/main.pdf",
    "editable": true,
    "pdf_current": true
  },
  "sources": [],
  "uncertainties": [],
  "review": {
    "task_requirements_checked": true,
    "source_fidelity_checked": true,
    "rendered_output_checked": true,
    "evidence_empty_reason": "Compile-only synthetic example; no factual or numerical content was changed or requested.",
    "notes": "Checked the task, unchanged source diff, final log, and current preview."
  }
}
```

The actual case may require additional fields and must never reuse this illustrative text as a substitute for its own review.
