# 最小调用示例（示意，不是正式案例结果）

## 示意输入

`/input/case.json`：

```json
{
  "case_id": "demo-only",
  "materials": [{"source_id": "d01", "path": "paper.pdf"}],
  "output_contract": {
    "type": "object",
    "required": ["case_id", "task_response", "status", "uncertainty"],
    "properties": {
      "case_id": {"type": "string"},
      "full_text": {"type": "string"},
      "pages": {"type": "array"},
      "tables": {"type": "array"},
      "task_response": {"type": "object"},
      "status": {"type": "string"},
      "uncertainty": {"type": "array"}
    }
  }
}
```

`/input/paper.pdf` 是用户实际提供的论文；`/input/task.md` 包含一个需要原文证据的问题。本示例不附带论文，也不包含该问题的答案。

## 调用

```bash
S=/skills/weekly-skill
PYTHONDONTWRITEBYTECODE=1 python3 "$S/scripts/paperparse.py" run \
  --case /input/case.json --input-root /input \
  --work /app/work --output /app/output --budget-seconds 300

python3 "$S/scripts/paperparse.py" inspect --work /app/work \
  --source d01 --query '实际任务关键词' --max-chars 8000
```

Agent 核对命中块后，将真实答案写入 `/app/work/answers.json`，再执行：

```bash
PYTHONDONTWRITEBYTECODE=1 python3 "$S/scripts/paperparse.py" finalize \
  --case /input/case.json --work /app/work --output /app/output \
  --answers /app/work/answers.json
```

## 示意输出

以下 JSON 只说明接口形状；`b00010001` 和引文不是任何论文的实测内容，不能直接用于正式结果。

```json
{
  "case_id": "demo-only",
  "task_response": {
    "answer": "示例答案",
    "evidence": [
      {
        "source_id": "d01",
        "page": 1,
        "block_id": "b00010001",
        "quote": "示例原文片段"
      }
    ]
  },
  "status": "partial",
  "uncertainty": [
    {"type": "example_only", "message": "示意输出，需替换为实际解析与核验结果"}
  ]
}
```

实际交付还必须包含契约要求的其他字段、真实 `sources` 和 `change_records`。若证据未找到，应保留 `partial` 或 `unable_to_judge`，而不是复制本示例。
