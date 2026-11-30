# Minimal synthetic invocation example

This is a **synthetic interface example only**, not a formal case, a real scientific result, or a prepared answer.

## Input

`/input/case.json`:

```json
{
  "case_id": "synthetic-demo",
  "questions": ["What value is reported for M under condition T?"],
  "output_contract": {
    "paper_card": {"type": "object"},
    "section_notes": {"type": "array"},
    "question_answers": {"type": "array"},
    "main_result": {"type": "string"}
  }
}
```

`/input/toy.md`:

```markdown
# Results

In this synthetic demonstration, M was 1.2 arbitrary units under condition T.
```

## Calls

```bash
S=/skills/weekly-skill
python "$S/scripts/notes.py" init --input /input --work /app/work --output /app/output
python "$S/scripts/notes.py" outline --work /app/work
python "$S/scripts/notes.py" read --work /app/work --source S001 --section S001-SEC002
```

After reading the actual generated block ID, one illustrative canonical claim is:

```json
{
  "claim_id": "C001",
  "source_id": "S001",
  "section_id": "S001-SEC002",
  "roles": ["result"],
  "text": "In the synthetic demonstration, M was 1.2 arbitrary units under condition T.",
  "conditions": ["condition T"],
  "basis": "source_reported",
  "parameters": [{"name": "M", "value": "1.2", "unit": "arbitrary units"}],
  "evidence": [{
    "source_id": "S001",
    "block_id": "S001-B00001",
    "quote": "M was 1.2 arbitrary units under condition T"
  }],
  "search_terms": ["M", "condition T"]
}
```

The corresponding `answer_patch.json` is:

```json
{
  "paper_card": {"$use": "paper_card"},
  "section_notes": {"$use": "section_notes"},
  "question_answers": {"$use": "task_response"},
  "main_result": {"$use": "C001", "field": "text"}
}
```

Build with:

```bash
python "$S/scripts/notes.py" build --work /app/work --output /app/output
```

The illustrative `main_result` is the synthetic sentence above. The actual result also contains `case_id="synthetic-demo"`, sources with a real file hash, status, uncertainty, change records, and artifact links. Actual block IDs, section IDs, status, and validation findings must come from running the parser; the IDs shown here are illustrative.
