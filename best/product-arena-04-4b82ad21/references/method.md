# Writing method: from evidence to a paper-ready argument

## 1. Establish the actual task and evidentiary range

Read the requested operation before drafting. Distinguish new composition, revision, citation completion, contribution audit, and bilingual transformation. Preserve the requested audience, venue conventions, section order, length, language, and citation style. Do not impose the default two-section layout when the case supplies a template.

The evidence range is the actual supplied/read material, not the topic implied by a filename or discipline label. Separate the target paper, cited originals, supplements, bibliographic records, fact sheets, and instructions. A bibliography establishes metadata; an abstract establishes only abstract-level claims; a full text can support statements only at the locations actually read.

External retrieval is not a default completeness ritual. Retrieve only a missing key work or needed metadata when the task permits it and available tools can obtain the actual record. Save retrieved text and provenance. Do not replace the supplied corpus with a newly selected narrative.

## 2. Convert reading into atomic, strength-calibrated claims

Use the smallest proposition that can be checked independently. Split compound claims when they require different sources or locators. Preserve the source's subject, task, data, conditions, comparator, metric, direction, and qualifiers.

Distinguish the following:

- **Observed/measured result:** report the actual sample and conditions; do not generalize beyond them.
- **Authors' interpretation:** attribute it to the cited authors where needed; do not turn a proposed mechanism into a demonstrated mechanism.
- **Cross-work synthesis:** state the shared comparison dimension and the works on which it is based.
- **Inference:** mark the inference and its scope; do not present it as a quoted finding.
- **Present proposal:** do not use future work or a method description as evidence of an achieved result.

For numerical statements, verify that the value is bound to the correct row, column, unit, denominator, and experimental condition. A number occurring elsewhere in the same paper or table is not sufficient. Preserve negative and non-significant findings. Do not convert correlation into causation, percentage points into percent, or a non-significant result into equivalence.

## 3. Compose the research background as a concrete problem chain

Start with the specific scientific or technical problem, not a generic importance slogan. Establish the relevant research trajectory using representative supplied works. Explain the operational constraint that makes the problem difficult: data regime, assumptions, measurement requirements, computational cost, evaluation coverage, theoretical condition, or conflicting evidence.

Develop the background as a problem chain rather than a collection of topic sentences:

1. identify the research object, task setting, and concrete problem;
2. state what representative supplied works establish, with their conditions;
3. explain the constraint, conflicting result, or missing evaluation that makes the problem difficult;
4. draw the consequence that motivates the scoped gap.

A paragraph should have one recognizable job in this chain. Its final sentence may expose the question developed by the next paragraph, but must not introduce an unsupported causal link. Use `by contrast` only for an actual contrast and `therefore` only for a stated inference; avoid filler such as `with the rapid development of` or `as mentioned above`.

Each factual clause receives its own adjacent citation. Avoid a citation bundle at paragraph end that leaves the supported proposition ambiguous. If a sentence combines propositions from different works, split it into source-specific clauses and, where needed, a separate synthesis sentence. The background should make the subsequent gap intelligible; it need not enumerate every known application or restate the entire field history.

For Chinese academic prose, use formal impersonal expressions such as `本文` or `本研究`, full-width punctuation, and parallel technical phrasing. Define an abbreviation at first use, for example `人工智能（AI）`. Use `表明`/`证实` only for established evidence, `初步表明` for preliminary evidence, and `有望` for prospects. For English prose, similarly distinguish `demonstrates`, `suggests`, `is hypothesized`, and `proposes`.

## 4. Organize Related Work by analytical dimensions

Choose groups because they share a problem setting, methodological route, theoretical assumption, or evaluation regime—not because they were published in adjacent years. Within each group, compare works on the same dimensions:

1. task and assumptions;
2. method/technical route;
3. data and evaluation;
4. demonstrated conditions and limitations.

Build a coherent paragraph for each meaningful group rather than a heading followed by isolated paper summaries. A reliable internal sequence is:

- a topic sentence naming the route/problem and the comparison dimension;
- source-specific sentences that accurately state each work's approach, evidence, and conditions, with adjacent claim markers;
- an explicit comparison or synthesis whose `basis_claim_ids` identify the premises actually used;
- when relevant, a closing sentence that identifies the unresolved condition developed in the gap, without repeating the gap verbatim.

For example, identify two routes, explain their respective assumptions, compare what their evaluations actually establish, and then state the unresolved condition. Avoid a sequence of “Author A proposed… Author B proposed…” with no explicit comparison. Do not use one work's evidence to support another work's result, and do not turn one study into a field-wide consensus. Merge very small groups or shorten the treatment when the supplied corpus does not support several developed paragraphs; never pad with repeated summaries.

Include key, representative, and recent works when present in the supplied evidence range. Record deliberate exclusions and unreadable works so coverage can be checked against the independent inventory. Duplicate preprint/journal versions should not be counted as independent evidence unless their content differs materially.

## 5. Derive a scoped research gap

A gap is a constrained inference from documented limitations, uncovered evaluation conditions, or contradictory findings. The derivation has three parts:

- the cited limitation or conflict;
- the precise unresolved condition and why it matters;
- the scope within which the gap is claimed.

Make this derivation visible in the prose. Put the limitation or conflict premise in a cited sentence, then use a separate sentence for the inference and its gap marker. A useful bridge is `Taken together, within the reviewed studies, … remains unresolved because …`, but use it only when the preceding evidence actually supports that statement. The gap sentence must not smuggle in a new factual premise absent from its basis claims. Explain why the unresolved condition matters for the stated task rather than merely saying that it is `underexplored`.

An explicit limitation can directly support a gap. An evaluation-coverage gap should be phrased as a limitation of the reviewed evaluations, not proof that no related work exists. Contradictory findings may motivate a replication or condition-resolving study; they should not be rewritten as agreement. If another supplied source already addresses the proposed gap, revise or discard the gap.

Use formulations such as `within the reviewed studies` or `在本文所引研究中` when the evidence is corpus-bounded. Do not claim `first`, `no prior work`, `首次`, or `填补国内外空白` without evidence capable of establishing that field-wide assertion.

## 6. Align the present approach and contributions

Introduce only the approach actually described in the target material. Before writing the contribution paragraph, check the existing graph mapping in both directions: `gap ID → limitation/basis claims → contribution IDs → target claims, sections, and artifacts`. The prose should make the same mapping intelligible: name the unresolved condition, introduce the actual response to that condition, and then state the contribution with its target-method or target-result binding. Reuse precise terminology for the shared condition instead of relying on a vague `this problem`.

Each contribution should answer one identifiable part of the gap and point to target-paper evidence:

- method contribution → Methods/design/algorithm evidence;
- empirical contribution → Results plus the relevant table/figure and exact comparison conditions;
- theoretical contribution → definitions, assumptions, theorem/proposition, and proof location;
- dataset/resource contribution → construction, annotation, availability, and evaluation evidence actually reported.

A method contribution can explain how the design addresses a condition; it cannot by itself establish that the whole gap is solved. An empirical contribution reports only the measured result and scope, not universal effectiveness. Keep `addressed_by_contribution_ids` and contribution `gap_ids` consistent with this actual relationship, not merely symmetric by keyword. If the target evidence does not support a claimed response, narrow the statement or disclose the unresolved link rather than inventing a connection.

A method description cannot support claims of improvement, significance, superiority, or generality. An abstract-only improvement claim must not become a precise contribution without result-level verification. Preserve uncertainty, unfavorable results, and scope. Avoid promotional terms such as `革命性` or `颠覆性` unless the supplied evidence warrants them.

## 7. Maintain coherence and editability

Deliver the requested Introduction and Related Work as developed, readable body prose, not as headings, an outline, evidence tables, or graph records alone. Unless the case supplies a template or length, a compact default is a short sequence of Introduction paragraphs for context, route/constraint development, scoped gap, and present approach/contributions, followed by one coherent Related Work paragraph per meaningful group. These are organizing moves, not a mandatory paragraph count or a reason to exceed case limits.

Read the clean manuscript once as a continuous argument. Check the handoff between adjacent paragraphs: context should expose the constraint, comparison should motivate the gap, and the gap should lead naturally to the actual approach and contributions. Related Work should deepen the comparison rather than repeat the Introduction verbatim. Remove duplicated summaries, dangling pronouns, abrupt list-like contribution openings, and ornamental transitions that do not express a real relation. Terminology, symbols, abbreviations, figure/table identifiers, and citation keys must remain consistent across languages and sections.

Keep internal markers in the work draft only. The clean manuscript contains rendered citations and prose; the evidence map contains IDs, exact excerpts, locators, grouping rationale, gap derivation, and contribution alignment. Changes record substantive revisions, and uncertainties identify only specific unresolved issues. This separation allows another author or reviewer to audit claims without reading implementation details into the manuscript. Fix identified semantic or logical breaks in one focused revision; do not create extra review rounds for stylistic polishing.
