# 最小调用示例（示意，非正式案例或预制答案）

此例仅说明接口。假设实际输入含 `/input/case.json`、`/input/task.md`、一份真实论文 `/input/materials/paper.pdf` 和一个不含页面的真实模板 `/input/template.pptx`。案例冻结为同行听众、英文、1 页、60 秒。先运行：

```bash
export S=/skills/weekly-skill
python3 "$S/scripts/ppt_workflow.py" discover \
  --input /input --work /app/work --output /app/output
```

阅读实际论文后建立 `/app/work/deck-spec.json`。以下内容是结构示意；路径、hash、引文和页面主张必须替换为输入中的真实值：

```json
{
  "case_id": "actual-case-id",
  "template": "/input/template.pptx",
  "template_sha256": "<actual template SHA-256>",
  "constraints": {
    "audience": "peer research group",
    "language": "en",
    "slide_count": 1,
    "total_seconds": 60,
    "target_software": "LibreOffice",
    "target_version": "<required version>"
  },
  "sources": [
    {"source_id": "paper", "path": "/input/materials/paper.pdf", "sha256": "<actual paper SHA-256>"}
  ],
  "slides": [
    {
      "slide_id": "s01",
      "layout": 0,
      "title": "<one claim actually supported by the source>",
      "body": "<source-faithful editable text>",
      "notes": "<transition or limitation not repeating the page>",
      "time_seconds": 60,
      "footer": "<paper and PDF page>",
      "semantic_anchors": ["<source concept>"],
      "evidence": [
        {"source_id": "paper", "sha256": "<actual paper SHA-256>", "locator": "PDF p. 1; Abstract", "quote": "<shortest sufficient original sentence>"}
      ]
    }
  ]
}
```

生成并真实渲染：

```bash
python3 "$S/scripts/ppt_workflow.py" generate \
  --spec /app/work/deck-spec.json --work /app/work --output /app/output
python3 "$S/scripts/ppt_workflow.py" render \
  --version v001 --work /app/work --output /app/output
python3 "$S/scripts/ppt_workflow.py" audit --version v001 --work /app/work
```

查看 `/app/output/working-pages/page-1.png` 并回查论文后，把实际检查写入 `review.json`。验收与最终交付：

```bash
python3 "$S/scripts/ppt_workflow.py" review \
  --version v001 --review /app/work/review.json --work /app/work
python3 "$S/scripts/ppt_workflow.py" finalize \
  --version v001 --result-payload /app/work/result-payload.json \
  --work /app/work --output /app/output
```

示意输出（不是此处已生成的文件）：`presentation.pptx`、`presentation.pdf`、`slides/page-1.png`、`evidence/s01.json`、`notes/s01.txt`、`version-record.json`、`render-report.json` 和严格符合原合同的 `result.json`。若实际任务是编辑 starting deck，不得使用上述 `generate`；改用 `import-baseline` 和定向 patch，完整结构见 `references/interface.md`。
