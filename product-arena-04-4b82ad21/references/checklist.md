# Final review checklist

Use this after the first successful build. The deterministic audit checks structure, exact text, and locations; the semantic review below remains necessary.

## Task and contract

- [ ] The requested operation, audience, language, venue/template, length, and citation style were followed.
- [ ] `case_id` exactly matches the input; no identifier was invented.
- [ ] Every original `output_contract` field exists at the correct path with the correct type; custom required fields have truthful values.
- [ ] String-valued canonical fields contain readable prose/text rather than serialized JSON arrays; object-valued manuscript fields contain the full title/section/paragraph tree and correct language variant.
- [ ] `result.json`, clean `manuscript.md`, and structured `manuscript.json` reopen from disk; every section/paragraph is retained and all listed artifacts exist and are current.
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
- [ ] Are numeric-equivalence and multi-source citation warnings reviewed semantically, without altering valid prose just to suppress a warning?
- [ ] Are conflicting and unfavorable results retained?

A correct quote on the wrong page, a correct number in the wrong row, and a genuine quote attached to a reversed clause are distinct failure modes. The first two can be mechanically tested; the third requires this review.

## Background and Related Work

- [ ] The background establishes a concrete problem and technical/scientific constraint rather than generic importance.
- [ ] Citations sit beside the clauses they support, not only in an ambiguous paragraph-end bundle.
- [ ] Groups have explicit problem/method/assumption rationales and shared comparison dimensions.
- [ ] Multi-work groups contain actual comparison/synthesis, not one-summary-per-paper prose or chronology alone.
- [ ] Key, representative, and recent supplied works are covered or deliberately excluded with reasons.

## Gap and contributions

- [ ] Every gap descends from at least one documented external limitation or a synthesis of such limitations.
- [ ] The gap states why the unresolved condition matters and is scoped to the evidence actually reviewed.
- [ ] Absence of mention has not been converted into field-wide absence; no unsupported `first`/`no prior work`/`首次` claim remains.
- [ ] Each gap names at least one contribution that addresses it, and `addressed_by_contribution_ids` / `gap_ids` are reciprocal.
- [ ] Each contribution links to actual target-paper sections and appropriate target claims.
- [ ] Every numeric/comparative empirical contribution has direct result-level evidence and preserves its measured scope.
- [ ] Method descriptions, proposals, and future work are not represented as achieved improvements.

## Language, changes, and boundaries

- [ ] Revision records contain real before/after differences; unaffected text remains unchanged unless the task authorizes rewriting.
- [ ] Parallel variants preserve numbers, citations, claim IDs, qualifiers, and scientific meaning; language-specific fields contain the correct variant.
- [ ] Formal Chinese uses impersonal academic voice and full-width punctuation; abbreviations are defined at first use.
- [ ] Uncertainties name specific material gaps, conflicts, extraction limits, or author-confirmation items. Generic boilerplate caveats are removed.
- [ ] Clean manuscripts contain no internal `[[claim:...]]`, `[[gap:...]]`, or `[[contribution:...]]` markers.
- [ ] No benchmark score, comparison gain, software state, source access, or experimental result is claimed without an actual record.
