---
name: atomic-nanopub-evidence
description: Convert scientific papers or supplied research materials into atomic, independently testable claims with verbatim minimal evidence, PDF/XML/text locations, source metadata, calibrated confidence, contract-valid JSON and TriG. Use for Nanopublication, claim decomposition, evidence binding, scientific question answering with provenance, claim verification, or structured research-knowledge export.
---

# Atomic Nanopublication Evidence Workbench

Use the **actual** `/input/case.json`, original `task.md`, and supplied source files as the sole factual basis. Read the original `output_contract` before drafting. Never infer a paper's content from a filename, domain label, or these instructions. Do not use the synthetic examples as answers to a real case.

The workbench separates responsibilities: the Agent performs scientific interpretation; `scripts/nanopub.py` deterministically indexes sources, verifies quotes and locations, audits required semantic/numeric checks, projects results into the case contract, and exports JSON/TriG. It uses Python's standard library; Poppler (`pdftotext`, `pdftoppm`) is preferred, PyMuPDF is a PDF fallback, and Tesseract is optional for OCR.

## Deliverables and budget

Work under `/app/work`; write final artifacts under `/app/output`:

- `result.json`: the actual case answer, with `case_id` and **every original `output_contract` field**, plus honest status, sources, uncertainty and change records where the contract permits them.
- `run-status.json`: actual status, sources, uncertainties and change records, even when a closed result schema forbids additional fields.
- `nanopublications.json` and `nanopublications.trig`: generated after a validation-error-free build. Each exported claim has four linked named graphs (`Head`, assertion, provenance, publication-info), an IRI predicate, and JSON-preserving subject/object/qualifier fields. These are unsigned local URN-based nanopublications, not published or Trusty-URI-signed records.
- `validation.json`: errors, warnings, counts and run status. A valid structure is not proof of scientific correctness; manually inspect the claim/evidence pairs as well.

The runtime limit is 64 model requests and 900 seconds. Produce a complete small result before expanding it. Build after each batch of about 5–8 claims rather than leaving export until the end. Keep individual search returns small; do not expand entire tables or repeatedly reread the full paper. `runtime.json` enforces a cumulative 840-second workbench deadline, reserving 60 seconds for the final build. Rendering/OCR accepts at most 21 total pages per call; split only when scientifically necessary and within the remaining deadline.

## 1. Initialize and preserve the case contract

```bash
python /skills/weekly-skill/scripts/nanopub.py init \
  --input /input --work /app/work --output /app/output
```

If `task.md` is not under `/input`, pass its actual path with `--task /path/to/task.md`. Immediately inspect:

1. `/input/case.json` and the original `task.md`, including requested scope, questions, identifiers and `output_contract`.
2. `/app/work/source-manifest.json` for real source paths, extraction status and warnings.
3. `/app/work/result-seed.json`, which preserves the contract's top-level shape.
4. `/app/work/sources.json`; replace bibliographic placeholders only with metadata verified in the supplied source. Record `metadata_evidence_unit_ids`. DOI candidates are leads, not confirmed metadata.

`init` writes an honest partial `/app/output/result.json` immediately; unknown numeric, Boolean and enum answers remain empty rather than receiving fabricated zero/false/first-choice values. Missing case/task/contract inputs return nonzero and leave an explicit failure record. Work and output directories are case-specific: if initialization detects changed case, task or source hashes, use fresh empty directories rather than mixing cases. Do not replace the case-specific answer with a generic nanopublication template.

Before extracting claims, create `/app/work/coverage.json` from **exact fragments of the original task**. Each item has `required_id`, `task_quote`, and initially an intended coverage decision. This is the independent denominator: it must include requested items that are difficult or missing, not merely topics already extracted. See `references/schema.md`.

## 2. Retrieve bounded evidence

```bash
python /skills/weekly-skill/scripts/nanopub.py search \
  --work /app/work --source d01 --query "short literal term" --context 1 --limit 6
python /skills/weekly-skill/scripts/nanopub.py context \
  --work /app/work --unit d01:p0005:b0008:l0002 --before 1 --after 1
python /skills/weekly-skill/scripts/nanopub.py show \
  --work /app/work --source d01 --page 5 --max-lines 80
```

Omit `--source` to search all indexed sources. Search a distinctive short term, number, symbol or abbreviation; a failed literal search does not establish that the paper does not report an item. Literal retrieval uses Unicode compatibility folding and case folding so an ASCII query can still find full-width digits or ligatures; this retrieval aid never relaxes the separate verbatim evidence check. Use `context` to verify sentence boundaries and scope. Keep source IDs and unit IDs exactly as returned.

For broken operators, math, superscripts, figures, or tables, render only the relevant page and inspect the actual image:

```bash
python /skills/weekly-skill/scripts/nanopub.py render \
  --work /app/work --source d01 --page 5 --dpi 180
```

For tables, first identify the caption and column headers, then retrieve only the target row/cell. Do not bind a number merely because it occurs somewhere in the same table. A table-valued claim needs `kind: table_cell`, an isolated `context_quote` containing only that cell's numeric value and an adjacent row or column label, plus separate row/column label evidence where applicable.

## 3. Decompose into atomic claims

Create `/app/work/claims.json` using `references/schema.md`. Each claim must express **one independently testable relation**:

- Split “A increases B and reduces C” into two claims. Split a causal explanation from the observed association unless the source directly supports both.
- Preserve population, specimen/batch, intervention or exposure, comparator, outcome, time point, experimental conditions, polarity, modality and uncertainty in `qualifiers` or the claim text.
- Preserve direction and subject identity. `associated_with`, `predicts`, and `causes` are not interchangeable. A non-significant difference is not equality or evidence of no effect.
- Keep estimates, uncertainties, sample sizes, test statistics, p-values and intervals in the claim to which they belong. Use one `numeric_bindings` entry per distinct numeric value in scientific content. The checker recognizes both ASCII `-` and mathematical minus `−`; never drop either sign when copying a value.
- Use the controlled `predicate` vocabulary where faithful; otherwise use `other` and preserve `predicate_verbatim`. Never force a source relation into an inaccurate familiar category.
- Use `support_status=supported` only with at least one `role=direct` evidence item, `inferred` only for an explicitly marked inference, and `contradicted` only with explicit `role=conflicting` evidence. High confidence is reserved for directly supported claims and needs a concrete `basis`.
- Use `not_reported` only with a defined `absence_scope` and actual `search_trail`. Its TriG provenance always describes the scoped search, including when separately role-labelled contextual evidence is present, rather than inventing direct evidence. “Not found in the supplied material” is not “the phenomenon does not exist.”

Every claim requires a completed `semantic_review`. Do not delete it to make errors disappear. The review explicitly addresses atomicity, scope, direction, negation, evidence support and numeric context. `evidence_supports=true` applies to supported/inferred claims; use `false` for contradicted or scoped `not_reported` records. Explicit empty `qualifiers` and `numeric_bindings` are recommended for clarity, but omission remains accepted for a simple unqualified/nonnumeric claim to avoid needless rebuilds.

## 4. Bind the shortest sufficient original evidence

For each claim, an evidence item should supply `evidence_id`, `source_id`, ordered `unit_ids`, an exact `quote`, and a `role`. Explicit IDs/roles are recommended; for backward-compatible simple prose, an omitted ID becomes its deterministic position (`E1`, `E2`, …) and an omitted role defaults to `direct`. Do not rely on those defaults for table labels or conflicts. The quote may be a contiguous clause rather than a whole line, but it must remain sufficient without relying on the claim's wording. Use multiple small evidence items when a table cell needs row/column headers or a claim genuinely crosses a figure and caption. Table value evidence must be `direct`; row/column evidence IDs must point to the corresponding `row_label`/`column_label` roles.

The script requires unique, consecutive unit IDs in source order and checks each case-sensitive quote as a whitespace-normalized, NFC-canonical contiguous substring. Compatibility folding is deliberately not allowed here: `x²` is not `x2`, and full-width `２０％` is not a verbatim quote of `20%`. It rejects unnecessary endpoint units, then computes page(s), bounding box, per-unit locators and hashes from the index. Use separate evidence items for noncontiguous support. Do not manually invent coordinates or hashes. Keep qualifiers in scope when shortening a quote; minimality never licenses dropping a condition that changes meaning.

If no passage supports a draft claim, do not promote it to a supported assertion. Record a gap or uncertainty instead.

## 5. Project into the original result contract and build after each batch

Create `/app/work/result-draft.json` with the original contract fields. Answer every case-specific question in its required field; cite claim IDs and preserve qualifications. Use these exact placeholder objects to avoid duplicate transcription:

```json
{
  "case_id": "actual case id",
  "claims": {"$use": "claims"},
  "sources": {"$use": "sources"},
  "uncertainties": {"$use": "uncertainties"},
  "status": {"$use": "status"},
  "change_records": {"$use": "change_records"},
  "validation": {"$use": "validation"}
}
```

A single claim field can be reused with `{"$use":"C001","field":"statement"}`. These two placeholder shapes must be the entire object; an object containing `$use` plus any other key is malformed and fails the build rather than leaking into an otherwise valid result. Adapt field names and nesting to the real contract; the example is not a replacement schema. Do not add runtime fields when a JSON Schema sets `additionalProperties: false` and does not define them. All JSON is strict: `NaN`, infinities and floating-point overflow such as `1e9999` becoming infinity are rejected, while mathematical integral values such as `1.0` satisfy JSON Schema `integer`. For plain field mappings, empty arrays/objects are not rejected merely because of their field names: `conflicts: []`, `gaps: []`, or even a legitimately empty answer list remain contract-valid, while the independent coverage checklist still governs task completeness. An explicitly nullable plain field may be null.

```bash
python /skills/weekly-skill/scripts/nanopub.py build \
  --work /app/work --output /app/output
```

The command always tries to save an inspectable `result.json`, `run-status.json` and `validation.json`; validation errors produce exit code 2. An unresolved placeholder invalidates only that field, preserving unrelated drafted answers. Failed rebuilds remove stale JSON/TriG exports; the last error-free candidate remains under `/app/work/last-good-*` for inspection, not as a current success claim. Resolve errors by correcting the underlying claim, evidence, coverage item or projection. Warnings identify items for scientific review rather than automatic failure. A coverage gap or degraded source yields logical `partial` in `run-status.json`, not a fabricated success; a result-schema status enum may represent this as `failed` when `partial` is unavailable. Record substantive manual corrections in the draft or claim notes; the script appends an actual build record with content hashes.

## 6. Final scientific audit

Before finishing:

1. Re-read the original questions and `coverage.json`; confirm every required item is covered by existing claim IDs or explicitly marked `gap` with a reason.
2. Check every claim against its rendered/source context, especially negation, causality, group direction, table row/column, units and p-value operators. Do not treat successful schema validation as semantic proof.
3. Verify title, authors, year, version and identifiers from the supplied material; leave unreported fields null and state the uncertainty.
4. Ensure `/app/output/result.json` has the real `case_id`, all original output fields, an honest status where defined and no unresolved `$use` object. Confirm `run-status.json` is present and the final build's `validation.json` has no errors.
5. If an RDF library is already available, parse `nanopublications.trig` and check the linked Head/assertion/provenance/publication-info graphs and provenance-to-assertion reference. Do not install a new runtime dependency merely for this optional check; the exporter itself uses only the standard library.
6. With RDFLib or another SPARQL 1.1 engine already available, use `queries/claim-evidence.txt` for a read-only, claim-by-claim verification view. It joins each assertion to its numeric bindings, evidence excerpt/role/hash, source identity/hash, unit/page/bbox locators, and scoped-absence search. Multiple claims and multiple evidence items remain separate rows; `OPTIONAL` patterns keep evidence-free `not_reported` claims visible. For RDFLib, save the compact review table without changing JSON or TriG:

   ```bash
   python - <<'PY'
   import csv
   from pathlib import Path
   from rdflib import Dataset
   dataset = Dataset()
   dataset.default_union = True
   dataset.parse("/app/output/nanopublications.trig", format="trig")
   query = Path("/skills/weekly-skill/queries/claim-evidence.txt").read_text(encoding="utf-8")
   answer = dataset.query(query)
   with open("/app/output/claim-evidence.tsv", "w", encoding="utf-8", newline="") as handle:
       writer = csv.writer(handle, delimiter="\t")
       writer.writerow([str(var) for var in answer.vars])
       writer.writerows(["" if value is None else str(value) for value in row] for row in answer)
   PY
   ```

   The TSV is a review projection, not a scientific-correctness score. Check each direct quote against the claim and each numeric binding against its indicated evidence ID; for table cells also inspect row/column evidence. If no SPARQL engine is available, use the already resolved `result.json` and `context` command instead.
7. If time remains, improve missing required content first, then over-broad evidence or unsupported confidence. Do not spend the remaining budget on optional polish.

## Failure handling

- **Missing/unreadable case or source:** preserve the partial result, identify the exact path and failure, and mark the affected coverage items as gaps.
- **Sparse or absent PDF text layer:** use `render`. If Tesseract is available, `ocr --source d01 --pages 5 --dpi 220` adds page-located OCR units; inspect the image and set `visually_verified=true` only after checking each OCR quote. If OCR is unavailable, report `OCR_unavailable`; never reconstruct text from expectation.
- **Evidence crosses a figure and caption:** use separate evidence items and retain both locations. A purely visual reading without a supporting textual quote is outside the direct-evidence schema: record it as a partial/gap with the rendered path and visual-inspection note, or mark it explicitly as `inferred` with moderate/low confidence when caption evidence partially supports it; never label it a directly verified textual result.
- **Source conflict:** retain separate claims with their own evidence and use `contradicted`/uncertainty; do not silently select the convenient statement.
- **Unsupported or absent claim:** use `not_reported` with a scoped search trail or record a gap; never fill missing values from another row, paper or general knowledge.
- **Contract or field error:** revise `result-draft.json`, not the original `case.json`. Preserve required fields and data types.
- **Approaching timeout:** run `build` with the completed batches, leave unverified items as gaps, and stop expanding scope.

## Minimal example and reusable resources

- `examples/minimal.md`: a fully synthetic input, commands, draft and illustrative output; it is not a formal case result.
- `references/schema.md`: field dictionary, controlled vocabulary, coverage and projection rules.
- `references/method.md`: atomicity, evidence minimality, table binding, provenance, conflict, de-duplication and audit criteria.
- `references/synthetic-examples.md`: 20 synthetic decomposition examples and a reusable review question set.
- `queries/claim-evidence.txt`: portable read-only SPARQL 1.1 claim/evidence/source review query for the four-graph TriG export.

Maintenance: version 1.2.1-local; standard-library Python code, no network service and no undeclared personal files. Test changes with synthetic valid, malformed and deliberately mutated claim/evidence pairs before release. The local development suite uses RDFLib only as an independent TriG parser oracle; RDFLib is not a submitted runtime dependency.
