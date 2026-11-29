---
name: semantic-guard-academic-polish
description: Meaning-preserving, minimal-edit academic language polishing with complete revised text, sentence-level provenance, terminology control, and deterministic semantic-risk audits. Use for requests to polish, proofread, edit, or bilingually revise scientific manuscripts, abstracts, LaTeX/Markdown sections, theses, proposals, or review responses while preserving claims, qualifiers, numbers, units, citations, and cross-references. Do not use for pure content questions, literature Q&A, or requests that do not ask for text editing.
---

# Semantic-guard academic polishing

## Scope and outcome

Solve one problem: improve academic language without changing the author's scientific meaning. Deliver the **complete requested revised text**, not advice, a sample paragraph, or a wholesale rewrite. Also deliver sentence-level changes, source locations, terminology decisions, uncertainties, and an honest run status.

Support plain text, Markdown, and LaTeX excerpts; Chinese, English, and task-requested bilingual editing. DOCX delivery is conditional on an actual editable-document tool and renderer being available; never rename a Markdown file to `.docx` or substitute a text extraction for the requested Office file. Follow the actual case when it requests only a subset of these actions. This Skill does not invent references, correct scientific facts from outside the supplied material, or replace domain review.

Read [references/method.md](references/method.md) before editing. A synthetic interface example is in [references/example.md](references/example.md); it is not an official case or a prepared answer.

## Non-negotiable invariants

1. **Scope:** process every requested section and only the requested sections. The denominator is the source-unit inventory generated from the actual input, not the sentences the agent happened to edit.
2. **Claim strength:** preserve hedges, certainty, negation scope, conditions, quantifiers, comparisons, causal versus correlational language, and unfavorable or null findings. Do not turn `may`, `suggest`, `associated with`, or `not significant` into stronger or weaker claims.
3. **Protected content:** retain numbers, units, chemical formulas, mathematical expressions, citation keys/numbers, labels, and figure/table/equation targets exactly unless the task explicitly requests a source-supported correction. Never silently normalize a scientific value as style. A requested correction requires the structured evidence justification described below.
4. **Terminology:** apply the user-supplied glossary and style guide before general preferences. Keep one preferred form per concept and context across title, abstract, body, captions, and conclusions; preserve required abbreviations and symbols. Do not collapse genuinely different concepts merely because their names are similar.
5. **Minimal edit:** fix grammar, syntax, spelling, collocation, punctuation, terminology, register, clarity, and concision with the smallest sufficient change. Do not replace a sound sentence merely to display another style. Retain Markdown/LaTeX structure, markup, paragraph order, and requested formatting.
6. **Traceability:** every changed unit must contain exact `original`, `revised`, specific `change_types`, a concrete `reason`, and `source_refs`. A reason names the actual problem and fix; “improve readability” alone is insufficient.
7. **Evidence boundary:** use the input files and actual paper as factual authority. Do not infer data from a possibly wrong discipline label. Mark missing material, source conflicts, illegible text, ambiguous instructions, and tool failures separately.

## Runtime workflow

Let `S=/skills/weekly-skill`, `W=/app/work`, and `O=/app/output`. Utility version 1.2.1 requires Python 3.9+ and only the standard library; no installation or network access is needed.

### 1. Read the case and save a partial result

Read `/input/task.md`, `/input/case.json`, the actual referenced material, and all `output_contract` fields. Then run once:

```bash
python "$S/scripts/polish.py" init \
  --case /input/case.json --task /input/task.md --work "$W" --output "$O"
```

This immediately writes an honest partial `$O/result.json`, plus `$W/brief.json`, the untouched contract, a contract-shaped template, and candidates for source text embedded in JSON. Read the small `brief.json` and template. Candidate labels do **not** decide scope; inspect their content and the task.

If the source is a PDF, extract the actual PDF text with the provided PDF tool and inspect rendered pages when symbols, columns, or encoding are doubtful. If it is an Office document, preserve the requested editable format and create the real preview required by the runtime contract. Do not pretend that a PDF text layer is an editable Office deliverable.

### 2. Establish the independent source inventory

Select each actual target text. For a JSON-embedded target, use the exact candidate file rather than retyping it. Then run:

```bash
python "$S/scripts/polish.py" segment --work "$W" --source main=/path/to/source.md
```

For multiple independent targets, repeat the option with meaningful IDs:

```bash
python "$S/scripts/polish.py" segment --work "$W" \
  --source abstract=/path/to/abstract.txt --source methods=/path/to/methods.tex
```

Read `$W/units.jsonl` in manageable batches. Each stable unit ID binds the exact original sentence or protected block to a source, block, character range, and hash. The segmenter verifies exact reconstruction of every **selected** source, including separators. Tables, headings, lists, code, and display environments remain block units to prevent formatting damage. If segmentation makes a linguistic edit impossible, edit at the protected-block level and explain the block-level change; do not drop the unit.

Open `$W/scope.json` and resolve every `pending` entry against the actual task. Set `disposition: "included"` with its segmented `source_id`, or `disposition: "excluded"` with a concrete reason such as “glossary only; not a requested target.” The manifest covers discovered JSON text candidates and all supplied input files; selected targets are already included. Never exclude a requested but difficult target merely to obtain a clean audit. If a target was omitted, repeat `segment` with the complete source list and update the scope manifest. Decisions are carried forward only for the same case and task hash, at the same path with unchanged content hash; changed content returns to `pending`. A task edit also makes an existing manifest stale until `segment` is rerun. `coverage_complete` is true only when selected units are reviewed and no scope errors remain.

### 3. Establish terminology and style before rewriting

Extract the audience, genre, target language, journal/style rules, required glossary, abbreviations, and formatting constraints from the actual task. Apply them in this order:

1. explicit case instructions and supplied glossary/style rules;
2. terminology and symbol conventions used consistently in the source;
3. target-genre conventions and established disciplinary usage, without adding factual claims.

Record a glossary conflict or an unclear target genre as an uncertainty. When a safe local edit is still possible, continue with the source's existing usage and flag the decision instead of stalling.

### 4. Edit and review every unit

Create `$W/review.json` using the structure below. Save it after every reviewed batch and run `assemble` to update the partial polished text; do not wait until the final minute to write actual deliverables. Missing reviews or unresolved scope entries correctly produce `partial`, while completed work remains on disk.

```json
{
  "case_id": "copy from brief.json",
  "language": "target language or unchanged",
  "genre": "actual target genre",
  "reviewed_units": ["every unit_id from units.jsonl, including unchanged units"],
  "changes": [
    {
      "unit_id": "main:P0001.S01",
      "original": "exact source unit",
      "revised": "complete revised source unit",
      "change_types": ["grammar", "word_choice"],
      "reason": "Specific error and why this correction preserves the claim.",
      "source_refs": ["main:P0001.S01"],
      "semantic_note": "For a non-negation cue change, explain the proposition-level equivalence. Negation changes remain rejected."
    }
  ],
  "terminology": [
    {
      "source_term": "source or variant form",
      "preferred": "authorized target form",
      "context": "sense or section where this choice applies",
      "source_ref": "glossary entry, file, or unit_id",
      "status": "resolved"
    }
  ],
  "uncertainties": [],
  "semantic_audit": {
    "hedging": "preserved",
    "negation": "preserved",
    "causality": "preserved; no correlation-to-causation shift",
    "scope": "conditions and quantifiers preserved",
    "citations": "citation and cross-reference targets preserved",
    "numbers_units": "numbers, units, and mathematics preserved"
  },
  "allow_protected_changes": false,
  "field_values": {},
  "additional_artifacts": []
}
```

Omit unchanged units from `changes`, but include them in `reviewed_units`. Do not list an unchanged sentence as a change. The input `original` may be omitted to save tokens; the script binds the canonical source text by `unit_id`, and every output change record still contains the exact original. If supplied, `original` must match exactly. For a genuine requested deletion, use `deletion_justified: true`, explain it, and add an uncertainty if human confirmation is needed.

Use only these change-type labels: `grammar`, `syntax`, `spelling`, `punctuation`, `word_choice`, `collocation`, `terminology`, `academic_tone`, `clarity`, `concision`, `cohesion`, `formatting`, `translation`, `other`. Use multiple labels when appropriate. `source_refs` must be a nonempty list of nonempty strings identifying units or supplied materials. For translation or bilingual editing, preserve the requested source/target alignment and do not silently drop inline tags.

On the normal polishing path, actually correct each identified grammar, agreement, article, preposition, collocation, punctuation, or word-number error; do not retain a known error merely to keep an audit quiet. If the smallest sufficient correction leaves recognized cues and protected tokens unchanged, it needs no `semantic_note`. Conversely, leave an already sound sentence unchanged rather than manufacturing stylistic churn. The deterministic audit is a risk tripwire, not a substitute for making linguistically necessary edits.

Keep `allow_protected_changes` false for ordinary polishing. Set it true only when the actual task explicitly requests protected-content correction, and add to each affected change a `protected_change_justification` object with nonempty `task_requirement`, `evidence_ref`, and `reason`. The task requirement should quote or locate the instruction; the evidence reference must identify supplied material supporting the new value or target. Authorized changes remain visible as warnings and are not described as preserved. A semantic note never authorizes a negation reversal or a same-language cue-order change involving negation. Same-language cue replacements are checked even when counts stay equal (`some` → `all`, `may` → `might`); ordinary inflections such as `suggests` → `suggest` are normalized. Changes labeled `translation` use cross-language cue-count checks instead of literal cue identity and still require read-back.

Citation protection covers bracketed and bare Pandoc `@key` forms, prefixed BibLaTeX commands such as `\parencite` and `\textcite`, and starred cross-references such as `\cref*{sec:a}`. A citation command with up to two optional notes remains attached to the preceding sentence during segmentation; a cross-reference command can instead begin the next sentence and must not be absorbed into the previous unit. Terminal prose punctuation is not part of a bare citation key. These lexical checks remain conservative: inspect unusual `@` mentions and nested markup in context rather than treating a clean audit as proof.

For `terminology`, one record per concept or context is sufficient; do not enumerate every occurrence. Every record needs a concrete `source_ref`. Use `status: "unresolved"` and an empty `preferred` only when the conflict is genuine and recorded under `uncertainties`. The occurrence audit reports remaining variants or missing preferred forms as review warnings; these case-sensitive counts are heuristic and must not trigger blind global replacement.

Each uncertainty should have `kind`, `issue`, `source_ref` or `unit_id`, `action`, `needs_human`, and `blocking`. Suitable kinds are `missing_material`, `source_conflict`, `illegible`, `ambiguous_instruction`, `tool_failure`, `semantic_review`, and `other`. Set `blocking: true` only when it prevents honest completion.

### 5. Assemble the real deliverables

Run:

```bash
python "$S/scripts/polish.py" assemble --work "$W" --output "$O"
```

The script—not the model—joins all revised and unchanged units, generates the complete editable text, builds the change/source maps, audits every changed unit, and fills recognizable root contract fields. A revision with rejected protected content, rejected negation, or an unresolved semantic-cue review is **withheld**: the main text retains the original unit, while the candidate revision remains in the change/audit record with `application_status: "withheld_original_retained"`. For one source it writes `polished.md`, `polished.txt`, or `polished.tex` to match the source extension; multiple sources are written under `polished/SOURCE_ID`. It also writes `changes.md`, `change_log.json`, `source_map.json`, `audit.json`, and `result.json`. Each change includes an edit-similarity metric; very dissimilar non-translation rewrites raise `large_nontranslation_rewrite` for review rather than being silently accepted as minimal edits. Similarity is evidence for inspection, not a correctness score.

Fill unusual or nested case-specific contract fields through `field_values`; do not paste generated full text into `result.json` manually. When the contract sets `additionalProperties: false`, use only declared fields: the validator rejects extra fields, wrong types, missing required fields, and unsupported schema constructs rather than labeling them complete. A reference is resolved from the canonical assembled values:

```json
{
  "abstract_text": {"$use": "polished_texts.abstract"},
  "methods_text": {"$use": "polished_texts.methods"},
  "custom_scope_note": "Literal case-specific value grounded in task.md"
}
```

For a single target, use `{"$use":"polished_text"}`. Other supported roots are `case_id`, `status`, `original_text`, `original_texts`, `change_log`, `source_map`, `terminology`, `uncertainties`, `artifacts`, `audit`, and `reviewed_units`. Literal `field_values` may supply only fields the script cannot derive, such as a requested audience statement; they must not override generated root canonical fields or `case_id`. Automatic name aliases apply only at the root. For nested fields, use explicit `$use` references or literals; an unrelated nested `status` or `language` is never overwritten from the global run values. Nested required members are included in the global non-empty precheck only when every ancestor is required; when an optional object is supplied, ordinary schema validation still enforces its own `required` members. Numeric zero and boolean false are real values, not missing content.

Register real additional deliverables with `additional_artifacts`, for example `{"path":"revised.docx","role":"editable_office"}`, `{"path":"revised.pdf","role":"rendered_preview"}`, and `{"path":"preview-page-1.png","role":"rendered_preview"}`. Paths must be relative to `$O`, must already exist, and are hashed into `result.json`; missing files, duplicates, absolute paths, and `..` escapes are errors. This registry does not create or validate the semantic content of an Office/PDF/PNG file.

### 5a. DOCX and other editable Office requests

Do not pass binary DOCX directly to `segment`. Use the provided document tool or an available Office library to make a UTF-8 review extraction with explicit paragraph IDs and a durable paragraph-to-unit mapping. Segment that extraction, then apply only approved revisions to a **copy** of the original DOCX while preserving styles, notes, fields, equations, tables, and embedded objects. A general format converter is not assumed lossless. Reopen the saved DOCX and compare its complete extracted text and paragraph inventory with the approved assembled text; inspect complex objects separately.

Use the runtime's actual Office renderer to create a real PDF and page-image previews, inspect them, and register the DOCX/PDF/PNG through `additional_artifacts` and any case-specific path fields. Record the actual tool/version in the run records. If reliable DOCX writing or rendering is unavailable, keep the complete approved text and source/change maps, set `partial` with a `tool_failure` uncertainty describing the missing editable file or preview, and do not claim Office delivery.

### 6. Read back, repair, and verify

Read the command summary. If it reports errors, inspect only the relevant entries in `$O/audit.json`, correct `review.json`, and rerun `assemble`. In particular:

- restore changed numbers, units, mathematics, citations, labels, or cross-references;
- supply `semantic_note` for a deliberate non-negation cue-equivalent wording change, or restore the original cue if the meaning shifted; restore rejected negation changes because notes cannot authorize them;
- add every missing unit to `reviewed_units` after actually reviewing it;
- resolve duplicate or context-free terminology choices and inspect every `terminology_occurrence_review` warning in context;
- justify or simplify any `large_nontranslation_rewrite`; restore the original when the broad rewrite is unnecessary;
- populate every required contract field using the actual case.

Then perform one global read-back of original versus polished text for meaning, terminology, first-use abbreviation forms, section coverage, tone, and requested bilingual alignment. A token match alone is not a semantic proof. Record the conclusions in `semantic_audit`; do not claim checks that were not performed.

Finish with:

```bash
python "$S/scripts/polish.py" verify --work "$W" --output "$O"
```

Stop when the requested complete text and all required fields are saved and the applicable checks pass. `verify.ok` is true only for a structurally valid, content-audit-clean `complete` result; a well-formed partial result can have `structurally_valid: true` while `ok: false`. Verification independently rechecks required non-empty values in the saved `result.json`, rather than trusting only the earlier assembly audit. Do not enter a low-value repair loop. If a source gap or tool failure prevents completion, retain the partial files, set honest uncertainties and `blocking` where appropriate, and report exactly what remains undone.

## Reliability and limits

- **Long input:** process `units.jsonl` in batches, maintain one review file, and run `assemble` after each batch to preserve partial polished text. Avoid repeated full-document dumps and unnecessary intermediate reviews.
- **Mixed language:** preserve intended language-specific spans; do not translate Japanese, Chinese, or English merely because another target language dominates.
- **Encoding:** the script rejects invalid UTF-8 and U+FFFD replacement characters. Convert a copy with a known encoding or flag illegibility; never silently guess characters.
- **Repeated runs:** always segment the same original input, not the previous polished output. Prefer no change over stylistic churn once the text is correct.
- **Audit boundary:** ordered recognized-token checks, normalized same-language cue sequences, cross-category cue order, translation-mode cue counts, and terminology occurrence heuristics catch specific drift patterns. They do not cover every synonym, formula encoding, unit convention, or language, and do not prove fluency, domain correctness, or complete semantic equivalence; the agent's read-back remains necessary. Contract validation supports common JSON Schema types, properties, required fields, items, additional properties, and ordinary value constraints; unsupported constructs are flagged rather than silently accepted.
- **Scientific boundary:** grammar improvement does not justify adding citations, changing a conclusion, resolving contradictory data, or supplying missing experimental details.

See the method reference for the editing order and semantic decision rules. The included example is synthetic and demonstrates only the interface.
