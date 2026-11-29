# Method: semantic conservation with minimal academic editing

Version 1.2.1. This guide is task-independent and contains no official-case content.

## 1. Editing order

For each source unit, first identify the intended proposition and its evidence-bearing components, then make only edits that correct a defined problem:

1. **Hard correctness:** grammar, agreement, tense where inappropriate, voice only when it obscures the actor, articles, prepositions, number, dangling modifiers, spelling, and punctuation.
2. **Terminological consistency:** preferred glossary form, abbreviation definition and first use, capitalization, hyphenation, symbols, and context-specific senses.
3. **Academic register:** remove colloquialism, promotion, unsupported absolutes, and inappropriate personal address while preserving the author's stance.
4. **Clarity and cohesion:** repair ambiguous modifiers, broken information flow, and misleading connectives; split a long sentence only when the structure is genuinely difficult to parse.
5. **Concision:** remove redundancy only when no condition, actor, evidence, limitation, or discourse relation is lost.

Do not proceed to a higher level when a lower-level edit already solves the problem. Do not replace technical terms with general synonyms for lexical variety.

### Normal-path quality and review economy

The audit does not identify every language error, so a clean token comparison is not permission to leave a known error unrepaired. Conversely, a sound sentence needs no stylistic replacement. Make the smallest actual correction, then record all independent fixes in that unit together.

| Synthetic language problem | Sufficient minimal edit | Reason |
|---|---|---|
| `The results suggests …` | `The results suggest …` | Subject–verb agreement; claim wording is otherwise untouched. |
| `… may increases …` | `… may increase …` | Modal construction; the hedge remains `may`. |
| `The samples was stable.` | `The samples were stable.` | Plural agreement; no factual or terminological rewrite. |
| `The obtained results show …` | `The results show …` | Remove redundant wording only; the certainty cue remains `show`. |

For efficient reuse, omit the input-side `original` field when copying a change decision—the canonical unit ID supplies it—and use `$use` references for generated output fields. Do not paste complete generated texts back into `result.json`, perform cosmetic second-pass rewrites, or add a `semantic_note` when no recognized cue changed. These economies do not remove the final proposition-level read-back.

## 2. Semantic decision rules

| Component | Preserve | Typical prohibited drift |
|---|---|---|
| Hedging | `may/might/could`, `suggest`, `indicate`, `possible`, `可能`、`提示`、`有望` and their strength | Replacing a possibility with a demonstrated fact, or deleting all qualification |
| Certainty | `show`, `demonstrate`, `confirm`, `establish`, `表明`、`证实` according to the source | “Suggests” → “proves”; “初步表明” → “证实” |
| Negation | Negated proposition and its exact scope | “Not significant” → “no effect”; “未观察到” → “不存在” |
| Causality | Causal design and wording actually supported by the source | “Associated with” → “causes”; “相关” → “导致” |
| Conditions | `if`, `unless`, `provided that`, `在……条件下` and all experimental boundaries | Deleting a condition so a conditional result becomes general |
| Quantifiers | `all/some/none/only/most`, `所有/部分/仅/大多数` | “Some” → “all”; adding “only” without source support |
| Comparisons | Comparator, reference group, direction, and statistical meaning | “No significant difference” → “equivalent”; reversing increase/decrease |
| Evidence | Numerical value, unit, uncertainty, interval type, citation, and figure/table target | Moving a value to another group; confusing credible and confidence intervals |
| Limitations | Null findings, contradictory evidence, and stated limits | Removing unfavorable findings because they interrupt a polished narrative |

A non-negation cue change can be legitimate when an equivalent expression replaces it, but it requires a specific `semantic_note`. For same-language edits, the utility compares normalized cue tokens and their cross-category order, not merely counts: `some` → `all` and `not all` → `all … not` therefore remain visible. Ordinary inflections such as `suggests` → `suggest` are normalized to avoid blocking grammar repair. For changes labeled `translation`, it uses cross-language cue counts because literal tokens are not comparable; the agent must perform proposition-level bilingual read-back. A detected same-language negation change or cue-order change involving negation is rejected even when a note is supplied, because a note cannot establish polarity or scope preservation. If the source itself is contradictory or wrong, preserve the claim and flag the issue rather than silently reversing it.

## 3. Register by genre

- **Journal article or abstract:** precise actors, methods, conditions, and findings; restrained interpretation; standard tense and terminology; no promotional framing.
- **Thesis:** consistent chapter terminology and explicit logical relations, without inflated claims or unnecessary first-person narration.
- **Grant proposal:** formal, goal-oriented language may describe proposed work and expected impact, but must distinguish established results from preliminary evidence and prospects. Do not convert “有望” into a guaranteed outcome.
- **Review response:** direct, respectful, and specific responses to each comment; distinguish actions taken from explanations; do not claim a manuscript change that is absent from the supplied material.
- **Bilingual abstract:** proposition-level equivalence, authorized term pairs, and matched qualifiers, numbers, citations, and cross-references. Natural target-language syntax is preferable to literal word order, but not to paraphrastic content changes.

When the genre is not stated and cannot be inferred reliably from the actual document, preserve the existing register and record an ambiguity rather than imposing a journal-specific rewrite.

## 4. Terminology governance

Treat a glossary entry as a concept–context–preferred-form relation, not a blind find/replace rule. Record the source of each choice. Different contexts may require different forms, but the context must be explicit. Conflicting entries with the same concept and context remain unresolved until the case supplies a priority rule or a human decides.

For abbreviations, check the requested first occurrence in each independent output scope, retain the required full form and abbreviation, and use the authorized form thereafter. Do not expand mathematical symbols or established abbreviations when the task requires them unchanged.

## 5. Change-record quality

A useful reason lets a third party decide whether the edit is justified:

- Weak: “Improved the sentence.”
- Useful: “Changed ‘results suggests’ to ‘results suggest’ for subject–verb agreement; the plural subject and hedged claim are unchanged.”
- Weak: “Used better terminology.”
- Useful: “Applied the supplied glossary mapping ‘credible interval’ → ‘可信区间’; did not substitute ‘置信区间’, which denotes a different interval.”

One record per changed source unit is normally sufficient. Multiple independent corrections in that unit share a record and receive all applicable type labels. Unchanged units remain visible in `source_map.json` and `reviewed_units` but do not need fabricated reasons.

## 6. Validation interpretation

The deterministic utility establishes exact reconstruction of selected sources, a complete and hash/path-bound scope manifest, explicit review coverage, original-to-change binding, ordered recognized-token equality, terminology non-conflict, supported contract constraints, and artifact integrity. Citation checks include bare and bracketed Pandoc keys, prefixed BibLaTeX commands, and starred cross-references; segmentation distinguishes trailing citations from sentence-initial cross-references. Required nested paths are prechecked only through required ancestors, optional subtrees are still schema-validated when supplied, and verification independently rechecks required non-empty values in the saved result. Cue checks identify selected shifts in negation, hedging, certainty, causality, correlation, condition, and quantifier scope. Terminology occurrence counts and edit similarity expose unapplied mappings and broad rewrites for inspection; neither is a language-quality score. Rejected or unresolved risky revisions are withheld from the main text, which retains the original unit; the candidate remains visible in the audit. These are targeted checks, not a proof of scientific or linguistic correctness.

The final read-back therefore asks proposition-level questions: Who did what, under which conditions, with what evidence, and with how much certainty? Does every requested source unit survive exactly once in the intended order? Do all terms and cross-references retain their targets? Are all unresolved items visible to the user? A clean script audit never substitutes for these judgments.

## 7. Maintenance and reuse

Keep the utility standard-library-only and the examples task-independent. When extending a protected-content pattern or semantic cue, add both (1) a deliberately corrupted negative fixture that must be caught and (2) a normal language-repair positive fixture that must remain applicable. Also check exact source reconstruction and repeated-assembly byte stability. Do not add a stricter rule merely because it catches more text; require a concrete semantic-drift counterexample and inspect false positives on ordinary prose. Synchronize the script, Skill workflow, method version, and examples whenever the interface changes. Synthetic tests establish only the listed behavior, not official-case performance.
