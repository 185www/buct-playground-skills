# Final review checklist

Use this after the first successful build. The deterministic audit checks structure, exact text, and locations; the semantic review below remains necessary.

## Task and contract

- [ ] The requested operation, audience, language, venue/template, length, and citation style were followed.
- [ ] `case_id` exactly matches the input; no identifier was invented.
- [ ] Every original `output_contract` field exists at the correct path with the correct type; custom required fields have truthful values.
- [ ] `result.json` and the editable artifacts reopen from disk; all listed artifacts exist and are current.
- [ ] Status reflects actual completion. A contract status fallback is disclosed as an error, not silently converted to `complete`.

## Independent coverage and metadata

- [ ] Every inventoried source has a cite/target/exclude/instruction/unreadable decision and a reason where required.
- [ ] Exclusions include relevant but unreadable/duplicate/out-of-scope works; the coverage denominator is not merely the selected citation set.
- [ ] Each cited reference has exact supplied title, authors, year, venue/source, and source identity; DOI/URL fields are present only when confirmed.
- [ ] Preprint/journal duplicates and inconsistent metadata are explicitly handled rather than double-counted.

## Claim-level semantic fidelity

For every `external_fact`, `external_limitation`, `target_method`, and `target_result`, ask:

- [ ] Does the quoted passage actually entail the marked clause, rather than merely share keywords?
- [ ] Are subject, task, dataset/sample, conditions, comparator, metric, unit, direction, and time frame preserved?
- [ ] Are negation, modality, uncertainty, and causality preserved?
- [ ] Is the clause a paraphrase at the same strength as the source, not a stronger generalization or promotional claim?
- [ ] For numeric table claims, do the row and column labels identify the exact cell? Does a figure/table need rendered inspection?
- [ ] Does an abstract-only source avoid precise or detailed result claims?
- [ ] Are conflicting and unfavorable results retained?

A correct quote on the wrong page, a correct number in the wrong row, and a genuine quote attached to a reversed clause are distinct failure modes. The first two can be mechanically tested; the third requires this review.

## Background and Related Work

- [ ] The deliverable contains the full requested Introduction and Related Work body prose, not only headings, an outline, an evidence table, or graph records.
- [ ] The background establishes a concrete problem and technical/scientific constraint rather than generic importance.
- [ ] Each paragraph has a clear role in the argument; evidence sentences and the closing comparison/transition develop that role rather than repeat a topic slogan.
- [ ] Citations sit beside the exact clauses they support, not only in an ambiguous sentence- or paragraph-end bundle. Multi-source sentences are split or separately bound so no citation supports an unrelated proposition.
- [ ] Groups have explicit problem/method/assumption rationales and shared comparison dimensions.
- [ ] Multi-work groups contain actual comparison/synthesis, not one-summary-per-paper prose or chronology alone; each synthesis rests on the cited source-specific premises.
- [ ] Key, representative, and recent supplied works are covered or deliberately excluded with reasons.
- [ ] Related Work adds analytical comparison beyond the Introduction instead of repeating the same summaries.

## Gap and contributions

- [ ] Every gap descends from at least one documented external limitation or a synthesis of such limitations, and the prose visibly distinguishes the cited premise from the inferred gap.
- [ ] The gap states why the unresolved condition matters and is scoped to the evidence actually reviewed; it introduces no unsupported factual premise.
- [ ] Absence of mention has not been converted into field-wide absence; no unsupported `first`/`no prior work`/`首次` claim remains.
- [ ] Each contribution links to actual target-paper sections and appropriate target claims.
- [ ] For every claimed gap–contribution relationship, the gap's `addressed_by_contribution_ids`, the contribution's `gap_ids`, and the prose describe the same actual response; shared keywords alone are not treated as a mapping.
- [ ] The approach/contribution paragraph names the specific condition it addresses, without claiming that a method description or a limited experiment solves the entire gap.
- [ ] Every numeric/comparative empirical contribution has direct result-level evidence and preserves its measured scope.
- [ ] Method descriptions, proposals, and future work are not represented as achieved improvements.

## Language, coherence, changes, and boundaries

- [ ] Adjacent paragraphs form a readable chain from context and constraints to comparison, gap, approach, and contributions; transitions express real contrast, consequence, or response rather than boilerplate.
- [ ] Repeated summaries, dangling references, abrupt list-like openings, and duplicated Introduction/Related Work prose have been removed without exceeding the requested length.
- [ ] Revision records contain real before/after differences; unaffected text remains unchanged unless the task authorizes rewriting.
- [ ] Parallel variants preserve numbers, citations, claim IDs, qualifiers, and scientific meaning; language-specific fields contain the correct variant.
- [ ] Formal Chinese uses impersonal academic voice and full-width punctuation; abbreviations are defined at first use.
- [ ] Uncertainties name specific material gaps, conflicts, extraction limits, or author-confirmation items. Generic boilerplate caveats are removed.
- [ ] Clean manuscripts contain no internal `[[claim:...]]`, `[[gap:...]]`, or `[[contribution:...]]` markers.
- [ ] No benchmark score, comparison gain, software state, source access, or experimental result is claimed without an actual record.
