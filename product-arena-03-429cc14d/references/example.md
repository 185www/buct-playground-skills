# Minimal synthetic calling example

**This is an interface example invented for documentation, not an official case, prepared contest answer, or measured benchmark result.**

## Input

`/input/case.json`:

```json
{
  "case_id": "synthetic-documentation-example",
  "manuscript": "manuscript.md",
  "library": "library.bib",
  "output_contract": {
    "type": "object",
    "required": ["revised_manuscript", "reference_list"],
    "properties": {
      "revised_manuscript": {"type": "string"},
      "reference_list": {"type": "string"}
    }
  }
}
```

`/input/manuscript.md`:

```markdown
Alpha treatment reduces the synthetic endpoint [@alpha2024].
Gamma treatment preserves the synthetic secondary endpoint.

## References

[1] Smith J. Alpha treatment in synthetic systems. Journal of Tests. 2024. DOI: 10.1000/alpha.
```

`/input/library.bib` (the DOI is intentionally synthetic and is not claimed to resolve):

```bibtex
@article{alpha2024,
  author = {Smith, John},
  title = {Alpha treatment in synthetic systems},
  journal = {Journal of Tests},
  year = {2024},
  doi = {10.1000/alpha}
}
@article{gamma2025,
  author = {Wang, Chen},
  title = {Gamma treatment in synthetic systems},
  journal = {Journal of Tests},
  year = {2025},
  doi = {10.1000/gamma},
  abstract = {Gamma treatment preserves the synthetic secondary endpoint.}
}
```

## Invocation and decisions

```bash
S=/skills/weekly-skill
python3 "$S/scripts/refgate.py" inspect --case /input/case.json --input-dir /input --work /app/work --output /app/output
```

After reading the actual parsed records, `/app/work/decisions.json` for this synthetic example is:

```json
{
  "style": {"citation": "numeric-bracket", "bibliography": "gbt7714"},
  "insertions": [
    {
      "anchor": "Gamma treatment preserves the synthetic secondary endpoint.",
      "records": ["R0002"],
      "claim": "Gamma treatment preserves the synthetic secondary endpoint.",
      "rationale": "The supplied abstract states the same synthetic proposition.",
      "evidence": {
        "source": "/input/library.bib",
        "locator": "R0002 abstract",
        "quote": "Gamma treatment preserves the synthetic secondary endpoint.",
        "status": "supported_by_supplied_abstract"
      }
    }
  ]
}
```

```bash
python3 "$S/scripts/refgate.py" apply --case /input/case.json --work /app/work --output /app/output --decisions /app/work/decisions.json
```

A matching `/app/work/result.draft.json` uses the paths requested by this illustrative string-valued contract:

```json
{
  "revised_manuscript": "manuscript.md",
  "reference_list": "references.md"
}
```

```bash
python3 "$S/scripts/refgate.py" finalize --case /input/case.json --work /app/work --output /app/output --draft /app/work/result.draft.json
```

## Illustrative output excerpt

```markdown
Alpha treatment reduces the synthetic endpoint [1].
Gamma treatment preserves the synthetic secondary endpoint [2].

## References

[1] SMITH J. Alpha treatment in synthetic systems[J]. Journal of Tests, 2024. DOI: 10.1000/alpha.

[2] WANG C. Gamma treatment in synthetic systems[J]. Journal of Tests, 2025. DOI: 10.1000/gamma.
```

The real run additionally writes `references.json`, `references.bib`, `audit.json`, `evidence.md`, and a hash-linked `result.json`. The pre-existing Alpha citation remains `not_semantically_reviewed` unless the Agent actually reads its source and adds a `citation_reviews` decision; therefore an honest status can be `complete_with_uncertainty` rather than `complete`.
