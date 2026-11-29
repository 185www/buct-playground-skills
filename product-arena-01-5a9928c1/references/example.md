# Minimal synthetic invocation example

**This example is entirely synthetic and illustrates the interface only. It is not an official case, a prepared formal answer, or a measured evaluation result.**

## Input

`/input/case.json`:

```json
{
  "case_id": "SYNTHETIC-DEMO",
  "target_language": "zh-CN",
  "glossary": [{"source": "credible interval", "target": "可信区间"}],
  "output_contract": {
    "type": "object",
    "properties": {
      "case_id": {"type": "string"},
      "status": {"type": "string"},
      "sentences": {"type": "array"},
      "sources": {"type": "array"},
      "uncertainty": {"type": "array"},
      "change_records": {"type": "array"}
    }
  }
}
```

`/input/article.xml`:

```xml
<article><body><fig id="g001"><label>Figure 1</label><caption><p>The shaded region shows the 95% credible interval. See <xref ref-type="fig" rid="g001">Figure 1</xref>.</p></caption></fig></body></article>
```

`/input/task.md`:

```text
Translate only figure g001 into Chinese. Preserve sentence IDs, XML paths, and inline markup.
```

`/app/work/scope.json`:

```json
{"selectors": ["id:g001"]}
```

## Call

```bash
python3 /skills/weekly-skill/scripts/translation_workbench.py prepare \
  --input /input --work /app/work --output /app/output --scope /app/work/scope.json
python3 /skills/weekly-skill/scripts/translation_workbench.py next \
  --work /app/work --max-chars 4000
```

Preparation immediately creates a partial `result.json`. For this input, the complete block inventory precedes scope filtering; if the figure's label and caption are the first two blocks, their IDs are `P00001` and `P00002`. The second block has sentences `P00002.S001` and `P00002.S002`. Actual IDs must always be read from the emitted batch rather than inferred from this illustration.

Illustrative `next` item for the cross-reference sentence:

```json
{
  "sentence_id": "P00002.S002",
  "source_path": "body[1]/fig[1]/caption[1]/p[1]",
  "source": "See [[T000]]Figure 1[[T001]].",
  "expected_terms": [],
  "protected_tokens": {
    "[[T000]]": "<xref ref-type=\"fig\" rid=\"g001\">",
    "[[T001]]": "</xref>"
  }
}
```

Write `/app/work/patch_001.json` containing every item in the emitted batch. The cross-reference entry is:

```json
{
  "batch_id": "B_P00001.S001",
  "translations": [
    {"sentence_id": "P00001.S001", "translation": "图1", "status": "translated"},
    {"sentence_id": "P00002.S001", "translation": "阴影区域表示95%可信区间。", "status": "translated"},
    {"sentence_id": "P00002.S002", "translation": "见[[T000]]图1[[T001]]。", "status": "translated"}
  ]
}
```

Apply and finalize:

```bash
python3 /skills/weekly-skill/scripts/translation_workbench.py apply \
  --work /app/work --output /app/output --patch /app/work/patch_001.json
python3 /skills/weekly-skill/scripts/translation_workbench.py finalize \
  --work /app/work --output /app/output
```

## Illustrative output

The restored target for `P00002.S002` is:

```json
{
  "sentence_id": "P00002.S002",
  "source_path": "body[1]/fig[1]/caption[1]/p[1]",
  "source": "See <xref ref-type=\"fig\" rid=\"g001\">Figure 1</xref>.",
  "translation": "见<xref ref-type=\"fig\" rid=\"g001\">图1</xref>。",
  "status": "translated"
}
```

For this complete synthetic patch, `audit.json` would report three translated sentences out of three expected sentences, subject to the implemented checks. `bilingual.md` presents the same source/target pairs in readable form, while `alignment.jsonl` retains one editable record per sentence. If any sentence were omitted, `result.json` would remain `partial` and list its paragraph coverage issue instead of claiming success.

## Reusing the same minimal flow for a full document

For a normal full-document request, use the same input files and patch format but **omit `--scope` and do not create a selectors file**:

```bash
python3 /skills/weekly-skill/scripts/translation_workbench.py prepare \
  --input /input --work /app/work --output /app/output
python3 /skills/weekly-skill/scripts/translation_workbench.py next \
  --work /app/work --max-chars 10000
```

Translate every emitted item into a new patch and apply it immediately. Repeat `next` → patch → `apply` until `next` exits `3`; keep accepted work if another item is rejected, and repair only IDs in `last_rejected.json`. Add settled terminology as it is encountered rather than delaying the first patch for a whole-paper glossary. Finish with `finalize` once, then inspect `result.json` and `audit.json`; a separate final `audit` is unnecessary unless a nonzero shell status is required. This changes only the invocation scope, not the interface or the synthetic output shown above.
