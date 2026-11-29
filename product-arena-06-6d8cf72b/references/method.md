# Method, verification, and limitations

## Why canonical claims

A scientific statement is stored once and projected into paper cards, original-section notes, answers, and Markdown. This reduces multiple-writer divergence; answers and summaries remain subject to explicit numerical consistency checks because they contain task-specific prose. Parser bibliographic metadata is the default single source, with evidence-anchored overrides for PDF front matter or extraction errors. Generated artifacts are never edited manually.

## Source-aligned coverage

The section denominator is created from the source inventory before interpretation. Every section remains present until it is read, partially read, or explicitly excluded. This detects omissions visible to the parser; it cannot detect a section that the parser itself failed to extract. A low-text page, malformed XML, or failed parse therefore remains a source issue rather than disappearing from coverage statistics.

PDF paragraphs are indexed in Poppler/pypdf extraction order with physical PDF page numbers. JATS XML preserves recursive section and appendix (`app`/`app-group`, including direct `back/app`) hierarchy and element paths. Container-only back-matter parents do not duplicate descendant section text into synthetic aggregate blocks; containers without parsed child sections retain their ordinary text fallback. Figure captions, formulas, and table rows are separate block types. Search returns bounded excerpts and requires reading the full block before quotation.

## Evidence and numerical checks

The builder verifies anchor existence, source/section/page/XML-path/row consistency, quote membership in the anchored block, optional table-cell membership, unique claim IDs, valid roles and collection types, answer-to-claim links, preservation of case-derived question IDs, unique answer IDs and valid answer statuses, source-derived section coverage, repeated transition templates, duplicate concept aliases, final output-contract types, required empty fields, and unresolved `$use` references. Claim/evidence source disagreement is an error. If all anchors are outside the claim's section, the builder emits a review warning rather than forcing a partial result, because tables and supporting definitions can legitimately reside in another section. A closed root schema (`additionalProperties: false`) is applied to both initial and final results. It compares numerical tokens in claims, chapter summaries, and answers with the tokens in their **bound evidence quotes**; unsupported answer or summary numbers are errors.

These checks deliberately do not treat “the number occurs somewhere in the paper” as support. Nevertheless, a correct quote can be interpreted incorrectly, and a textual PDF table does not expose reliable cell geometry. Visual/source review remains necessary for row/column semantics, negation scope, statistical meaning, figure symbols, and sufficiency of evidence. Validation passing is not a correctness proof or benchmark score.

## Conflict and absence semantics

Two inconsistent source statements remain separate claims linked by a conflict record. `unresolved` is the default unless the source explains the discrepancy. “Not reported” requires searched locations; “not significant” is a statistical result, not equivalence or proof of no effect. Author limitations and reviewer inferences use different `basis` values.

## Budget controls

Only section outlines and selected blocks are returned. Table rows are available individually; no full-table expansion is forced. Oversized blocks expose `block_id + char_offset` continuations, and truncated outlines expose `after_section` continuations, so bounding does not lose the unread tail. Initialization saves an honest partial/failed result and validation report. The first substantive build follows the core sections, and subsequent builds accept small batches. Validation errors and malformed canonical JSON do not prevent fresh artifacts from being saved, avoiding an empty submission after a repair loop. Unread sections and unattempted answers prevent success; reasoned inability to determine remains distinct. The recommended workflow is designed for the stated 64-request/900-second evaluation budget but does not claim measured platform improvement without the platform’s paired runs.

## Reusable self-check

Run the builder normally to save artifacts, or with `--strict` after saving when a nonzero exit on errors is useful:

```bash
python /skills/weekly-skill/scripts/notes.py build --work /app/work --output /app/output --strict
```

A useful regression suite includes a correct anchor, a quote moved to a neighboring row, a value replaced by another number from the same paper, a missing section note, a repeated transition, an invalid column, a missing answer reason, malformed XML, and an absent source. Each injected fault should produce the corresponding finding while the builder still writes partial output.

## Maintenance

Version `1.1.0-next.3`. The control plane uses only Python 3.10+ standard-library modules. Optional external tools are detected at runtime. No network service, credentials, fixed paper, or case-specific vocabulary is embedded. Changes should preserve the canonical schema, source-index immutability, output-contract preservation, bounded read/search output, and save-before-error behavior.
