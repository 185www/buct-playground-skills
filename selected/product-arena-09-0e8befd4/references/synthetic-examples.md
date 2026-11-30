# Twenty synthetic claim-decomposition examples and review questions

Every sentence and value below is **synthetic and illustrative**, not an official case answer or a real scientific result. The examples teach scope and evidence decisions; they must not be copied into an unrelated paper's output.

| # | Synthetic source statement | Atomic claim plan | Required check |
|---|---|---|---|
| 1 | “Treatment A improved memory by 12% and reduced reaction time by 80 ms.” | Two claims: memory effect; reaction-time effect. | Bind 12% and 80 ms to their own outcome fragments; do not share one undifferentiated numeric binding. |
| 2 | “Biomarker B was associated with mortality, indicating that B causes death.” | One source-reported association; treat the causal clause separately and assess its support. | Do not rewrite association as causation; preserve any author speculation as such. |
| 3 | “Groups did not differ significantly in age (p = 0.20).” | One `no_significant_difference` claim for age between the named groups. | Bind p = 0.20 to age; state neither equality nor proven absence of an age effect. |
| 4 | “The treated group responded more rapidly (p < 0.05).” | One directional comparison with its statistical qualifier. | Inspect the rendered operator; `<` must not become `=`. |
| 5 | “Accuracy rose from 10% to 15% after calibration.” | One before/after accuracy claim under the stated calibration condition. | If deriving the change, label 5 percentage points as an inference, not 5% relative growth. |
| 6 | “The posterior mean was 2.4 with 95% credible interval 2.0–2.8.” | One estimate claim and, if required by the contract, one interval claim linked to the same outcome. | Do not call the credible interval a confidence interval. |
| 7 | “At 25 °C, batch B1 formed particles; at 80 °C, batch B2 formed films.” | Two claims, each retaining temperature and batch identity. | Never transfer B1's temperature to B2 or merge both as a generic material result. |
| 8 | “Figure 2 shows increased signal in the treated cells; the caption identifies the blue channel as marker C.” | One visual observation with figure and caption evidence items. | Inspect the actual figure; do not claim a quantitative effect if only a qualitative image is supplied. |
| 9 | “In Table 2, Total/Earth is 8,740,000 and Total/Ocean is 2,210,000.” | Separate Earth and Ocean value claims if both are requested. | Isolate each cell and bind Total row plus the correct column; test same-row substitution. |
| 10 | “Scores were higher than baseline at one hour but not at six hours.” | Separate one-hour and six-hour claims. | Preserve time and negation; one time point must not inherit the other's significance. |
| 11 | “Doses 5, 10 and 20 mg increased response monotonically in the tested range.” | One dose–response trend if the source directly tests the trend; otherwise separate dose-specific comparisons. | Do not infer an untested maximum or extrapolate beyond 20 mg. |
| 12 | “Compound D inhibited cultured cell growth.” | One in-vitro inhibition claim with cell/model conditions. | Do not broaden to clinical efficacy or human treatment. |
| 13 | “EEG feature E predicted six-month survival in 21 observed patients.” | One prognostic association/prediction claim with sample and horizon. | Do not infer that modifying E changes survival; prognosis is not treatment causality. |
| 14 | “Adverse events were not assessed.” | One methods-scope statement if the task asks about safety assessment. | Do not convert lack of assessment into “safe” or “no adverse events occurred”. |
| 15 | “The title page lists five authors and, separately, one academic editor.” | Source metadata with five authors; editor retained as a distinct role if needed. | Author count and order must exclude the editor. |
| 16 | “The supplied preprint is version 2 and displays a DOI; its later journal pagination is absent.” | Version 2 preprint metadata with the verified DOI; pagination unknown. | Do not invent journal year, volume or pages from the DOI pattern. |
| 17 | “Commercial graphene oxide was used in experiment 1; laboratory-synthesized graphene oxide was used in experiment 2.” | Two distinct specimen/material-use claims. | Matching material names do not establish specimen or batch identity. |
| 18 | “The text reports 0.90 seconds, whereas Table 3 reports 0.84 seconds for the same endpoint.” | Two source-specific values linked to a conflict/uncertainty record. | Preserve both; do not select one silently or average them. |
| 19 | “OCR reads `p ,0.03` beside a plotted comparison.” | No numeric claim until the rendered image resolves the operator. | Inspect the image; OCR commas and broken less-than signs are not reliable evidence. |
| 20 | “Group F contained 30 samples and group G contained 10 samples; no ratio was reported.” | Two sample-size claims; optionally one explicitly inferred ratio of 3 if requested. | Mark the ratio as computed from the two source claims, with operation and inputs, not as a direct quote. |

## Reusable scientific review question set

Apply only questions relevant to the actual task and claim:

1. Does each claim contain exactly one independently testable relation?
2. Are all population, specimen, batch, condition, comparator, outcome and time qualifiers preserved after splitting?
3. Is the subject/object direction correct, including which group has the larger or smaller value?
4. Does the evidence directly support the claim, or is the Agent making an inference?
5. Has any association, prediction or prognostic result been broadened into causation or clinical utility?
6. Does non-significance remain a statistical result rather than equality, safety or proof of no effect?
7. Are negation, hedging and author speculation preserved?
8. Does every number have the correct outcome, unit, operator, denominator and statistical meaning?
9. For table values, do the isolated cell, row label and complete column-header path agree?
10. Were broken mathematical symbols, superscripts, Greek letters and comparison operators checked against the rendered source?
11. Are title, authors, year, version and identifiers supported by source locations, with editors excluded from authors?
12. Are multiple papers, material concepts, physical specimens and experimental conditions kept distinct unless identity is justified?
13. Is every original task item represented in the independent coverage checklist, including missing or unreadable items?
14. Are conflicts retained with separate evidence rather than resolved by preference?
15. Does each `not_reported` statement have a scoped search trail and avoid claiming physical absence?
16. Is confidence justified by evidence type and legibility rather than by generic self-assessment?
17. Does the case-specific answer address the actual question, including causality or applicability limitations where asked?
18. Are exact duplicates merged only with identical scope, direction, values and source identity, and are all references updated?
19. Does `result.json` contain every original output field and the actual `case_id` without unresolved placeholders?
20. Which semantic properties remain unchecked even when all mechanical validation passes?
