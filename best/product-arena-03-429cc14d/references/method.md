# Method, dependencies, boundaries, and self-check

## Method

The workflow separates evidence decisions from deterministic transformations:

1. **Inventory and snapshot.** The actual case, task, manuscript, and libraries are discovered from `/input`. Original paths, byte counts, manuscript SHA-256, reference-section boundaries, and existing citation contexts are recorded. A partial `result.json` is initialized before parsing.
2. **Canonical records.** BibTeX, RIS, EndNote tagged text/XML, common CNKI/RefWorks tagged text, CSL-like JSON, and keyed JSON records are projected into common fields. Ordinary BibTeX `@string` macros and `#` concatenation are resolved case-insensitively; unknown macros remain literal. Unmapped RIS/EndNote tags are retained under `raw_fields.unmapped_TAG`. EndNote `%F`/XML `<label>` supplies citation keys, and XML reads primary authors (including `<style>` wrappers) plus `secondary-title` when `full-title` is absent. Every record retains its original field map, file, and entry index. Empty or unknown metadata remain empty or `unknown`.
3. **Conservative identity.** Valid normalized DOI equality is authoritative for automatic grouping. Otherwise, exact Unicode-normalized title, identical first author, and identical nonempty year are required. Fuzzy titles, missing corroboration, and DOI/version conflicts are review candidates only. Explicit separation overrides automatic grouping.
4. **Old-entry mapping.** Original bibliography labels are mapped by an explicit decision, unique key, valid DOI, or exact title with corroborating author and year. Unmatched entries become verbatim legacy works rather than disappearing. Ambiguous keys and duplicate conflicting labels are errors.
5. **Claim-level changes.** Exact anchors and occurrences define edits. New citations carry record IDs and evidence; readable quotations are checked after whitespace normalization. The Agent supplies the semantic verdict because title or keyword similarity cannot establish support.
6. **Bidirectional synchronization.** Existing numeric and Pandoc-style markers and resolved placeholders become temporary work-linked tokens. Tokens are scanned in document order, numbering follows first appearance, markers and bibliography are regenerated together, and old→new labels are saved. The default bibliography contains cited works; `all` is explicit.
7. **Independent final checks.** The rebuilt text is scanned again for out-of-range and missing citations, non-monotonic first appearance, bibliography count mismatch, unresolved placeholders, metadata gaps, and unreviewed evidence. DOCX is read back from the actual output archive and compared with the intended text. Passing these checks is not proof of scientific correctness.

## Dependencies and installation

- Required: Python 3.10 or newer; only the Python standard library is used by `contract.py`, `library.py`, and `refgate.py`.
- No package installation, personal configuration, external service credential, or network is required for local parsing and editing.
- Installed path in the evaluator: `/skills/weekly-skill/scripts/` and `/skills/weekly-skill/references/`.
- Optional DOCX preview: preinstalled LibreOffice (`soffice` or `libreoffice`) plus `pdftoppm`. The DOCX itself is written with standard-library ZIP/XML operations. Source namespace declarations (including compatibility-only prefixes) and unedited ZIP members are retained. Preview failure is reported and does not get replaced with a fabricated image.
- Optional external metadata check: network access to the public Crossref API. Requests are URL-encoded, saved incrementally, and limited by per-request and overall deadlines. No API key is embedded.
- All rules and code are original resources included in this Skill; no personal files or undeclared data are required.

## Supported boundaries

- Manuscripts: UTF-8/GB18030 Markdown or text, and OOXML `.docx` containing `word/document.xml`.
- Existing citations automatically interpreted: numeric brackets, numeric ranges/lists, simple HTML superscript numeric markers, Pandoc `@key` markers, and explicit `{{cite:Rxxxx}}` placeholders.
- Other citation syntaxes must be converted through exact, reasoned edits. Potential author-date citations left in the manuscript cause a partial result and bibliography preservation.
- Multiple reference-section headings are not automatically merged. Numbered/common English and Chinese headings are recognized; plain-text references stop at common appendix, acknowledgement, funding, contribution, declaration, and data-availability headings.
- Built-in reference formatting is a practical GB/T 7714—2015 and APA 7 projection for common journal, book/chapter, conference, thesis, report, web/preprint, and unknown types. It is not a claim to implement every publication-specific rule. APA author lists include the 21+ author ellipsis rule; title capitalization is not automatically changed because naive sentence casing can damage proper nouns and chemical symbols.
- Custom task styles use explicit, reasoned per-work overrides. Complex author-name particles, institutional authors, translated titles, and Chinese/English mixed-name conventions require source review.
- Legacy raw entries are preserved in Markdown and JSON but omitted from BibTeX when structured metadata are unavailable; this omission is listed explicitly. DOCX headers, footnotes, endnotes, comments, tracked changes, and text boxes are outside automatic synchronization.
- DOI resolution and title comparison concern metadata only. Claim support still requires the original source and its conditions, population, direction, and limitations.

## Failure handling

- **Missing or ambiguous manuscript/library:** rerun `inspect` with explicit paths, or report missing material. Do not infer content from filenames.
- **Malformed BibTeX, invalid XML, damaged DOCX, undecodable text:** record the parse error and retain the partial result; do not emit a truncated record as valid.
- **Unknown citation key, conflicting aliases, ambiguous edit anchor, invalid range, or forbidden bibliography edit:** stop the apply operation and fix the decision. Existing files are not represented as a completed result.
- **Evidence quote absent:** reject the insertion or review. An unreadable source is marked not script-checked, not verified.
- **Unresolved external DOI or network timeout:** record `unresolved`/`not_checked_budget`; do not relabel it as fake or valid without evidence.
- **Unsupported style or syntax:** preserve the source, use exact conversion or reasoned custom overrides when justified, and state the residual manual work.
- **DOCX round-trip or render failure:** mark the mismatch as an error or the missing preview as a warning, respectively; inspect the real file rather than claiming success.

## Self-check checklist

1. Compare the task's requested sections/actions with `inventory.json` and the final manuscript, not only with the script's citation list.
2. Confirm every original citation and bibliography entry has a mapping, merge reason, legacy preservation record, or task-authorized exclusion.
3. Confirm first-appearance numbering, old→new mapping, reference count, and absence of temporary tokens in `audit.json`.
4. Inspect `evidence.md` for exact claims, sources, locators, verdicts, and negative/partial findings. Empty evidence must remain unreviewed.
5. Check `metadata_conflicts`, `missing_metadata`, and `bibtex_omitted_legacy_entries` before treating the bibliography as clean.
6. Open the final editable artifact and real PDF/PNG preview when present. Verify `result.json` contains `case_id`, all original contract fields with declared types, source records, uncertainties, changes, and actual file hashes.

For local development, synthetic tests can be run outside the submission with `python3 tests/test_refgate.py`. They are deliberately not Skill resources and are not official benchmark results.
