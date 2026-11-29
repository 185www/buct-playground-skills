# Decision file specification

The decision file is a UTF-8 JSON object. All fields are optional unless needed by the actual task. Stable record IDs (`R0001`, …) come from `records.md` or `records.json`; never invent them. Work IDs (`W001`, …) are generated deterministically after grouping, but new decisions should normally use record IDs or original citation keys.

## Complete shape

```json
{
  "style": {
    "citation": "numeric-bracket",
    "bibliography": "gbt7714",
    "heading": "## References"
  },
  "bibliography": {
    "include": "cited",
    "allow_empty": false
  },
  "merges": [
    {
      "record_ids": ["R0001", "R0002"],
      "decision": "merge",
      "preferred_record_id": "R0001",
      "reason": "Both supplied records have the same valid normalized DOI."
    }
  ],
  "reference_map": {
    "1": "R0001",
    "old-key": "R0003"
  },
  "insertions": [
    {
      "anchor": "An exact, unique claim sentence.",
      "occurrence": 1,
      "position": "before_terminal_punctuation",
      "records": ["R0004"],
      "locator": "p. 25",
      "claim": "The specific proposition supported by this citation.",
      "rationale": "Why this record supports this claim at this location.",
      "evidence": {
        "source": "/app/work/sources/paper-a.txt",
        "locator": "PDF p. 4, Results, second paragraph",
        "quote": "The shortest contiguous original passage that supports the claim.",
        "status": "supported_by_supplied_source"
      }
    }
  ],
  "citation_reviews": [
    {
      "anchor": "An exact phrase in the cited claim",
      "citation_id": "",
      "apply_to_all": false,
      "verdict": "supports",
      "rationale": "The source reports the same population, comparison, and direction.",
      "evidence": {
        "source": "/app/work/sources/paper-a.txt",
        "locator": "PDF p. 5, Table 2 caption",
        "quote": "Original supporting passage.",
        "record_ids": ["R0001"]
      }
    }
  ],
  "text_edits": [
    {
      "old": "An exact original span or unsupported citation marker.",
      "new": "The requested replacement, optionally containing {{cite:R0002}}.",
      "occurrence": 1,
      "reason": "Task-supported reason for this exact replacement."
    }
  ],
  "removals": [
    {
      "target": "An exact body citation or requested obsolete span.",
      "occurrence": 1,
      "reason": "Why removal is requested and does not delete supporting evidence."
    }
  ],
  "format_overrides": {
    "R0005": {
      "text": "A complete reference in the task-specified custom style.",
      "reason": "Task requires a named house style; all values come from R0005."
    }
  }
}
```

## Field rules

### `style`

- `citation`: `numeric-bracket` (default), `numeric-superscript`, or `author-date`.
- `bibliography`: `gbt7714` (default), `apa7`, or `custom`.
- `heading`: optional. Preserve the original heading unless the task specifies another one.
- Multiple adjacent numbers are sorted and consecutive sequences of three or more are compacted. Locators suppress range compaction so page information remains attached to its work.
- Author-date conversion of arbitrary prose is intentionally not guessed. Convert exact markers through reasoned `text_edits`. Same-author/same-year disambiguation and complex narrative citations require manual review.

### `merges`

- Automatic grouping already handles shared valid DOI and exact normalized title with identical first author and year. Do not repeat an automatic group merely to approve it; its rule and source records are logged automatically.
- A manual `merge` needs at least two record IDs and a reason grounded in supplied evidence. A `keep_separate` decision overrides automatic grouping.
- Different valid DOIs are treated as a version/identity conflict. Merge a preprint and journal version only when the materials explicitly establish that relation and the task requests version consolidation.
- `preferred_record_id` selects field precedence. All competing values remain in `metadata_conflicts`; no conflicting value is erased from the audit.

### `reference_map`

Maps an old bibliography label (for example `1`, `2`, or a bracketed key) to a supplied record ID, work ID, DOI, or unique citation key. Use it only after reading the original entry and target record. Ambiguous citation keys are rejected.

### `insertions`

- `anchor` must be an exact, unique span outside the bibliography. If repeated, use a one-based `occurrence`; adding more context is safer.
- `position`: `before_terminal_punctuation` (default), `after_anchor`, or `before_anchor`.
- `records`: one or more supplied record IDs. `record_ids` is accepted as an alias.
- `evidence.source` must identify a supplied file or its text extraction under `/app/work/sources/`; `locator` must retain the original page/section/table location. Both are required. A record abstract may be used with locator `Rxxxx abstract`.
- The insertion's `records` automatically populate `evidence.record_ids`. A readable quote must be contiguous after whitespace normalization. A mismatch is an error. For a multi-record library, only selected records' abstract/raw fields are searched. A nonexistent source is `source_missing`; an existing unreadable source remains not script-checked.
- No evidence, empty evidence, or missing source/locator yields `not_semantically_reviewed`, never `source_evidence_recorded`.

### `citation_reviews`

Reviews existing citations without changing their textual claim. Use `supports`, `partially_supports`, `contradicts`, `not_relevant`, or `uncertain`. Record contrary and partial findings rather than forcing agreement; every verdict other than `supports` generates a follow-up uncertainty. Evidence must contain `source`, `locator`, and `quote`. For multi-work markers, explicitly name `record_ids` belonging only to the citation's works; for a legacy work with no canonical records, use its cited `work_ids`. A single-work marker may omit the redundant binding: the script infers and records it as `inferred_single_cited_work` before checking the quote. Missing binding on a multi-work marker leaves the review unapplied semantically; an explicitly out-of-citation binding is an error. An anchor matching multiple citation occurrences is not applied unless `apply_to_all` is true. A `citation_id` from a prior `audit.json` is unambiguous when decisions and manuscript have not changed.

### `text_edits` and `removals`

Targets are exact and outside the rebuilt bibliography. `text_edits` require a reason. `{{cite:R0001}}` placeholders are resolved and then renumbered with all other citations. These mechanisms are for requested corrections and format conversion, not for adding unsupported scientific content.

### `bibliography`

- `include: "cited"`: retain cited works only. Unmatched old entries that are cited remain as verbatim legacy records.
- `include: "all"`: include every canonical library work after cited works. Use only when requested.
- If a nonempty bibliography has no parseable citations, the script preserves its original entries and reports an error instead of deleting them. `allow_empty: true` is required for deliberate empty output.

### `format_overrides`

For `custom` style, every included work needs an override keyed by any of its source record IDs or another resolvable alias. Each override requires `text` and `reason`. Overrides are recorded as changes and must not add metadata absent from the materials.
