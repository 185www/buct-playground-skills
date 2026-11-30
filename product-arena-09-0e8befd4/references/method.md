# Scientific method and quality rules

## 1. Atomicity

An atomic claim has one subject scope, one relation and one object/outcome under shared qualifiers, and can be judged true or false without accepting another scientific relation. Apply these tests in order:

1. **Independence:** could a reader falsify this statement without deciding another embedded statement? If not, split it.
2. **Coordination:** split distinct results joined by “and”, semicolons or parallel clauses. Do not split a single inherently comparative relation merely because two group names occur in it.
3. **Causation:** separate “A was associated with B” from “therefore A causes B”. The second needs explicit support and an appropriate design; the first does not establish it.
4. **Statistics:** keep an effect estimate, its uncertainty and its test result linked to the same outcome and comparison. Separate outcomes or subgroups require separate claims.
5. **Qualifiers:** carry population, specimen/batch, intervention/exposure, comparator, time, conditions, polarity and modality into every split claim. Splitting must not broaden scope.

Examples of non-atomic statements include “treatment improved memory and reduced reaction time”, “the marker predicts survival and should guide therapy”, and “groups did not differ, so the treatment is safe”. Each contains relations with different evidence requirements.

## 2. Minimum sufficient evidence

A sufficient fragment lets another reader verify the complete claim, including subject, relation, object, direction and essential qualifiers. A minimal fragment has no removable sentence or clause whose absence leaves the claim equally supported. Sufficiency takes precedence over shortness.

- Prefer a contiguous clause or sentence from the results, abstract, caption or table cell that directly supports the claim.
- Include a methods/design fragment when the claim concerns causal inference, diagnostic performance, sample identity or another design-dependent property.
- Use separate evidence items for noncontiguous row/column labels, figure/caption links or conflicting statements. Do not concatenate unrelated passages into a synthetic quotation.
- Do not use the whole abstract, an entire table, or a full page as a convenient substitute for alignment.
- Check hyphenation, mathematical symbols, superscripts, Greek letters and comparison operators against the rendered page when the text layer is suspect.

Evidence `role` distinguishes the direct fragment from contextual labels and conflicting material. A supported claim must retain a direct fragment; a contradicted claim must point to explicit conflicting evidence and set `semantic_review.evidence_supports=false`. `support_status=inferred` marks the Agent's inference; it must not be phrased as an observation made by the paper. A scoped not-reported record has a search trail, not invented direct evidence or an empty provenance graph. Its TriG retains the scoped-search activity even when separately labelled contextual evidence is present. Missing evidence IDs/roles retain deterministic simple-prose defaults for compatibility, but explicit roles are required in practice to disambiguate table cells, labels and conflicts.

## 3. Numeric and table alignment

For prose, bind every distinct numeric value in the scientific content to the evidence item in which it occurs. Confirm its meaning, unit, operator and denominator in context. In particular, distinguish $p<0.03$ from $p=0.03$, percent from percentage points, standard deviation from standard error, and confidence from credible intervals. Preserve both ASCII and mathematical minus signs; `−0.20` and `0.20` are not interchangeable.

For tables, mark the numeric binding `kind: table_cell`; three independent bindings are required where applicable:

1. the isolated cell value in `context_quote`;
2. the row label and its source fragment;
3. the column label and its source fragment.

The isolated context contains no second numeric value. This prevents a same-row substitution from passing a simple “number appears somewhere” test. When row and column headers are hierarchical, include enough header fragments to disambiguate the full path. A figure/table number is a locator, not a scientific measurement.

If a number is calculated by the Agent rather than reported, label the claim `inferred`, attach evidence for every input and use a `derived` numeric binding with a declared operation and input list. The script recomputes supported arithmetic. Do not place an unreported derived value in a directly supported source claim.

## 4. Provenance and identity

The traceability chain is:

`case_id → claim_id → evidence_id → source_id + unit_ids + page/locator + quote hash → source SHA-256 + bibliographic metadata + identifiers`.

Verify title, author role/order, publication year, version and identifiers in the supplied material. The presence of a name on a page does not make that person an author; editors, reviewers and software contributors retain their distinct roles. Unknown metadata remains null with an uncertainty rather than being filled from memory.

Physical samples, synthesis batches and test conditions are not interchangeable with material concepts. Keep their qualifiers attached. Across papers, matching names alone are insufficient for specimen identity.

## 5. De-duplication and merging

Merge claims only when all of the following agree:

- normalized subject identity and scope;
- relation code and direction;
- object/value and units;
- population, specimen/batch, intervention, comparator, time and conditions;
- source/version, unless deliberately creating a separately marked cross-source synthesis.

When merging exact duplicates, retain one stable claim ID, union distinct evidence items, record the removed IDs in `notes` or the case's change record, and update every coverage/answer reference. If any qualifier or polarity differs, keep claims separate. If values conflict, preserve both with their own evidence and record the conflict; never average or choose silently.

## 6. Confidence calibration

- `high`: a direct, legible and sufficient source fragment supports the complete scoped claim; all semantic and numeric checks pass.
- `moderate`: support is indirect, an inference is required, metadata is incomplete, or visual/OCR interpretation introduces limited uncertainty.
- `low`: evidence is fragmentary, conflicting or substantially uncertain.

The `basis` names the actual reason. Confidence is not a decorative score and must not remain high after support becomes inferred, contradicted or not reported.

## 7. Questions, gaps and conflict

Answer the case's actual questions in the contract fields, citing claim IDs where useful. A question about causality, generality or clinical use requires an assessment of study design and scope, not just a repeated result. Separate these situations:

- **not reported:** a requested field/concept is absent within a stated search scope;
- **cannot judge:** evidence is illegible, inaccessible or insufficient for the requested decision;
- **source conflict:** two supplied passages support incompatible statements;
- **runtime failure:** a tool, input or contract operation failed.

Do not convert any of these into a factual claim that the underlying phenomenon is absent.

## 8. Review and regression strategy

Use a small valid synthetic case to test initialization, quote resolution, contract projection and TriG export. Then deliberately introduce:

- a wrong or noncontiguous quote, including Unicode compatibility substitutions such as full-width digits or `²`→`2`;
- an unknown source/unit ID or an incorrect evidence role;
- a changed estimate, p-value, or removed mathematical minus sign;
- substitution by a different value from the same table row, or replacing a row/column label role with direct evidence;
- removal of `semantic_review`;
- reversed group direction or negation;
- a missing independent coverage item;
- a missing original contract field, a malformed `$use` object with extra keys, or non-JSON `NaN`/infinity (including float overflow such as `1e9999`);
- high confidence attached to an inferred claim;
- an unsupported `not_reported` statement or one with no scoped-search provenance;
- TriG without a linked Head graph, with a literal instead of an IRI predicate, with disconnected provenance/publication-info, with lost control-character escaping, or with colliding sanitized claim identifiers.

Also run positive controls, not just mutations: a normal nonnumeric claim with omitted optional fields, empty conflict/gap/answer collections, false/zero values, explicitly nullable plain fields, root-`$ref` and integral-float contracts, scoped conflicts/absence, NFC canonical text, and real PDF evidence. Literal search may compatibility-fold full-width text for retrieval, but the same substitution must still fail verbatim quote validation. A checker that never rejects mutations is not auditing the intended property; one that rejects ordinary valid outputs is not usable. Passing all checks establishes only the implemented properties, so manually compare a sample of claims with the rendered original to detect semantic blind spots. When RDFLib or another conformant parser is available in development, inspect graph names and links rather than merely searching for `np:Nanopublication`; parser success still does not prove scientific truth.

### Portable claim–evidence review query

`queries/claim-evidence.txt` is a read-only SPARQL 1.1 projection over the existing four named graphs. It returns one row per claim/evidence pair with the original statement, predicate code, support state, numeric-binding and semantic-review JSON, exact evidence excerpt and role, quote/source hashes, unit IDs, pages, bbox and detailed locations, plus available source title/year/DOI. Scoped-absence scope and search trail are selected independently, so an evidence-free `not_reported` claim is not dropped by the evidence join. The `SKILL.md` final-audit section shows how to save these rows as `claim-evidence.tsv` with an already installed RDFLib; any conformant SPARQL 1.1 engine may be used instead.

Use the rows to review every requested claim, not only the first result: first map claim IDs back to `coverage.json`, then compare each direct excerpt with the complete scoped statement and each numeric binding with its evidence ID. A row's presence proves graph connectivity and exposes the recorded values; it does not prove atomicity, source fidelity or numeric meaning. The query does not mutate `result.json` or `nanopublications.trig`, adds no model request, and is not a new validation requirement.
