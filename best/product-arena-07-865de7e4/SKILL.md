---
name: latex-evidence-build
description: >-
  Write, complete, compile, diagnose, minimally repair, and deliver LaTeX
  manuscripts with file/line diagnostics, source-to-output evidence, change
  records, rendered previews, and a reproducible build record. Use for
  source-grounded document authoring, existing or template-based .tex projects,
  manuscript migration, formula/table/citation repairs, unresolved references,
  missing packages or fonts, and repeatable builds.
---

# Evidence-preserving LaTeX writing, build, and repair

## Scope and non-negotiables

Use this Skill when the task requires an editable LaTeX deliverable that must compile under a supplied template or TeX engine. The focused problem is **source-grounded writing plus auditable compile–diagnose–repair–delivery**; the helper does not replace scientific judgment.

1. Read `/input/case.json`, `/input/task.md`, the actual manuscript, template, bibliography, and cited source material. Never infer scientific content from filenames or the challenge's domain label.
2. Preserve the requested engine, template, document class, bibliography style, notation, numeric values, and output contract. Do not replace the template with a generic article merely to obtain a PDF.
3. Edit only `/app/work/project`; keep `/input` unchanged. Make the smallest justified changes. Do not invent citations, bibliography metadata, references, fonts, scientific results, build states, or reviews.
4. Save useful partial deliverables early. When a full manuscript is requested, prioritize a complete compilable draft over polishing isolated fragments. A failed or incomplete task must retain editable sources and an honest `result.json` with limitations and uncertainties.
5. The helper automates deterministic operations only. The agent must check factual meaning, equation/table semantics, template compliance, and the rendered output.

## Resources and dependencies

- Helper: `/skills/weekly-skill/scripts/latex_workbench.py` version 1.1.0 (Python 3.10+, standard library only).
- Repair procedures: `/skills/weekly-skill/references/repair-guide.md`.
- Output fields and example: `/skills/weekly-skill/references/output-contract.md`.
- Required tools: `latexmk`, the requested TeX engine (`pdflatex`, `xelatex`, or `lualatex`), and project-required bibliography tools. `kpsewhich`, `pdfinfo`, `pdftoppm`, and `pdftotext` support dependency and render checks; `fc-scan` is optional.
- Do not assume network access or install packages silently. If a required class, package, font, executable, or permission is unavailable, record the exact blocker and deliver a partial result.

## Budget-aware workflow

The case budget is 900 seconds and 64 model requests. Initialize immediately; the helper's default deadline is 800 seconds after initialization, leaving time for inspection and final delivery. Avoid repeated full-document extraction, unnecessary reviews, and long console dumps. Read JSON summaries and targeted source/log ranges instead.

### 1. Initialize and preserve a partial result

```bash
S=/skills/weekly-skill
python "$S/scripts/latex_workbench.py" init \
  --input /input --work /app/work --output /app/output
```

This copies the actual inputs, identifies main-file candidates and engine constraints, inventories reachable dependencies, writes `/app/output/result.json`, and creates editable `manuscript/` output. It also creates `/app/work/result-details.json` for agent-authored evidence and review fields.

Read the compact console summary, `/app/output/inspection.json`, the full task, and `case.json`. If source inspection shows a different main file or the task explicitly requires another engine, configure it before building:

```bash
python "$S/scripts/latex_workbench.py" configure \
  --work /app/work --output /app/output --main path/to/main.tex --engine xelatex
```

Paths are relative to `/app/work/project`. Use `configure` after creating a new main file as well. Initialization honors explicit main-file fields and compile instructions in `case.json`/`task.md` before filename scoring; conflicting or unresolved hints require an explicit choice. Engine magic comments are read only from the selected root, and package heuristics only from its reachable sources. CTEX alone does not imply XeLaTeX. Treat `engine_detection` as evidence, not a substitute for the task: multiple conflicting engine mentions or an ambiguous Unicode-engine fallback require an explicit, task-justified choice.

### 2. Establish requirements and evidence before editing

Create a short internal checklist from the task: requested actions, template mandatory fields, notation/numbering rules, tables/figures, citations, required files, and every `output_contract` field. Identify the minimum source evidence for each requested factual or numerical change.

For a writing or migration task, turn that checklist into a compact internal outline mapping each requested section to its evidence and intended figures, tables, equations, and citation keys. Reuse this outline while drafting and during the existing review in step 6; it is not a new output field or a separate review phase.

For PDFs, inspect the actual PDF text and rendered regions when needed; a filename or abstract alone is not evidence for table cells, equations, or figure details. Record unresolved omissions or contradictions rather than filling them by inference.

### 3. Complete the manuscript, then run a real build

For an existing compile/repair project, run the baseline build now. For document generation, substantial rewriting, or template migration, first write a complete compilable draft in `/app/work/project`: the selected root has its preamble and `document` environment, every requested section contains substantive content, and requested figures, tables, equations, and bibliography are incorporated rather than left as disconnected snippets. Preserve the supplied template and do not add conventional sections the task did not request. If a new main file is needed, create it and use `configure` before building.

Prioritize this first full draft over stylistic polishing. If the supplied material cannot support a required part, leave the gap explicit in the delivery record instead of filling it with plausible prose or references. Build as soon as the coherent draft exists; do not defer all compilation until the end.

```bash
python "$S/scripts/latex_workbench.py" build \
  --work /app/work --output /app/output --timeout 150
```

The command uses `latexmk` with `nonstopmode`, `file-line-error`, `-cd`, and a fresh isolated build directory for every attempt. Latexmk—not a hard-coded pass count—decides the required TeX/BibTeX/Biber/custom rules. `passes_by_rule` summarizes actual runs and `rule_runs` preserves their exact order. The helper parses independent errors and cascades, records actual versions, environment and dependencies, and publishes current source files even on failure. The final engine log is authoritative for remaining warnings; the console history retains earlier passes. A plausible source fragment or a claimed compilation is not a substitute for this real run and its current PDF.

Read `/app/output/build_report.json` and targeted lines in `/app/output/build.log`. Repair root candidates before cascading fatal messages. Use `references/repair-guide.md`; do not repeatedly apply the same failed repair.

### 4. Write and repair with evidence

Edit the working project using the supplied sources and template as authority. Preserve original source files in `work/original-project`; the helper computes before/after hashes and line counts automatically.

Keep the outline and scholarly objects coherent while writing or repairing:

- Put each requested discussion in its intended section. A requested figure or table includes its actual asset or cells and an appropriate caption; an equation preserves its intended notation. When the prose refers to one, use its matching `\ref`, `\eqref`, or template command rather than a copied number.
- Bind table values to the correct row/column and equation symbols to the surrounding prose. Do not add unrelated objects merely to make the document look complete.
- Cite only material that supports the exact statement, using a real supplied bibliography key. Add or edit a bibliography entry only when the supplied source reports its metadata. A `.bib` record alone is not evidence for the scientific claim.
- If support or bibliographic metadata is missing or ambiguous, do not invent a plausible citation, DOI, URL, author list, year, or pages. Record the gap in `uncertainties`/`limitations`; keep the result partial when this leaves a required claim or citation unresolved.
- Include the template-appropriate bibliography command and let the actual TeX/BibTeX/Biber run resolve citations and references. Do not hard-code citation or reference-list numbers.

Maintain `/app/work/result-details.json` incrementally. Add evidence records for changed or newly written facts, numbers, terminology, equations, tables, figures, and citations. Add `change_notes` with reasons and evidence IDs. The exact structure is in `references/output-contract.md`.

Do not use dummy macros, fake bibliography entries, indiscriminate scaling, or suppression of warnings as repairs. Do not change scientific claims merely to match a compiler diagnostic.

### 5. Rebuild and inspect the actual output

After each coherent patch, rerun `build`. Always rebuild after any project edit. Then:

- inspect remaining errors, unresolved references/citations, rerun requests, and substantive overfull boxes;
- compare required sections, changed formulas, table cells, captions, figure/table/equation references, citations, bibliography entries, and template fields with the internal outline and original evidence;
- inspect `/app/work/rendered.txt` and `/app/output/preview.png`; render additional PDF pages with `pdftoppm` when the changes are outside page 1;
- run `/app/output/rebuild.sh` when time permits to verify that the published files rebuild independently.

A source change, main-file change, engine change, missing PDF, or PDF hash mismatch invalidates completion. The helper removes an invalidated main PDF and preview rather than presenting them as current; rebuild before finalizing. Warnings are not proof of incorrectness, and a clean log is not proof of scientific fidelity.

### 6. Complete review and the original output contract

Fill every required custom field from `case.json` in `result-details.json`; the helper preserves those fields and owns deterministic paths, hashes, build state, and artifact inventories. Use the step 2 outline and step 5 observations for one consolidated review; do not add a separate citation audit or repeated review artifact. Complete the `review` object only after performing the checks:

```json
{
  "review": {
    "task_requirements_checked": true,
    "source_fidelity_checked": true,
    "rendered_output_checked": true,
    "evidence_empty_reason": "",
    "notes": "Briefly name the actual checks performed."
  }
}
```

Evidence may be empty only when `evidence_empty_reason` explains why, for example a compile-only task with no factual edits and no requested source mapping. Use `status: "partial"` in the details when a material requirement remains unmet despite a successful build. List nonblocking source limitations separately; mark an uncertainty `"blocking": true` only when it prevents the requested completion.

### 7. Audit and finalize

```bash
python "$S/scripts/latex_workbench.py" audit \
  --work /app/work --output /app/output
python "$S/scripts/latex_workbench.py" finalize \
  --work /app/work --output /app/output
```

`audit` returns nonzero when blockers remain; this is a diagnosis, not a tool crash. Fix the listed independent blockers. After any source fix, rebuild and repeat only the relevant source/render review. Run `finalize` even for an honest partial delivery so that the remaining limits are recorded.

## Auxiliary-file hygiene and failure fallback

Use the helper's external build directory as the normal compilation path. Do not run a raw TeX engine in the source root merely for convenience or copy disposable `.aux`, `.log`, `.out`, `.toc`, `.fls`, `.fdb_latexmk`, and similar scratch into `manuscript/`. If a diagnostic command creates such files in `/app/work/project`, remove only files known to be newly generated before the next publication. Do not delete supplied `.bbl`, `.ind`, `.gls`, `.toc`, or other assets merely because they look auxiliary: they may be required source inputs. Keep intentional build evidence in `build-history/`. The optional independent rebuild writes scratch to `/app/output/rebuild/`; after comparing it, that generated directory may be removed without touching the current PDF or evidence.

If a coherent patch breaks the build, undo only that failed edit and rebuild from the resulting source. Never recover an old PDF or preview as a substitute for compiling current source; the helper deliberately invalidates stale outputs. If the defect or environment blocker cannot be resolved within budget, stop polishing and finalize the best complete editable draft as `partial` (or `failed` only when no usable requested result exists), with the actual diagnostics, unresolved sections/citations, and uncertainty recorded.

## Delivery layout

The final `/app/output` contains:

- `result.json`: original `case_id`, all required contract fields, honest status, main result, evidence/source mappings, uncertainties, changes, build summary, and artifact hashes;
- `manuscript/`: editable project, including all supplied source assets, and the current main PDF after a successful build;
- `preview.png`: real first-page rendering of the current PDF;
- `build.log`, `build_report.json`, `build-history/`: actual commands, ordered rule runs, final engine log (`.engine.log`), recorder (`.fls`), bibliography log (`.blg` when present), and diagnostics;
- `environment.json`: TeX/bibliography versions, the actual build locale/timezone, recorded package/class/font paths, recorder-resolved project inputs, and hashes of every final project file;
- `inspection.json`, `audit.json`, `changes.json`, `evidence.json`, `artifact_manifest.json`: review indexes; the artifact manifest covers the editable manuscript, while `result.json` also indexes build evidence and previews;
- `rebuild.sh`: portable rebuild command using the delivered manuscript.

`status="complete"` requires a current verified build, PDF/preview, contract validation, complete evidence structure, and all three explicit review checks. Otherwise deliver `partial` or `failed` with exact reasons; arbitrary status aliases such as `success` are rejected. The helper's checks do not establish scientific correctness by themselves.

## Minimal invocation example

**Illustrative synthetic example only; not an official case, measured result, or prepared answer.** Given `/input/project/main.tex`, `/input/project/refs.bib`, and a `case.json` with `case_id="demo-latex-001"`:

```bash
python /skills/weekly-skill/scripts/latex_workbench.py init \
  --input /input --work /app/work --output /app/output \
  --main project/main.tex --engine pdflatex
# Read task and sources; in /app/work/project, write every requested section
# and object (or make the justified repairs) before this real build.
python /skills/weekly-skill/scripts/latex_workbench.py build \
  --work /app/work --output /app/output
# Complete evidence/custom fields and perform all review checks.
python /skills/weekly-skill/scripts/latex_workbench.py finalize \
  --work /app/work --output /app/output
```

An illustrative successful `main_result` is `{"main_tex":"manuscript/project/main.tex","pdf":"manuscript/project/main.pdf","editable":true}`. Actual status and paths must come from the real run.
