# 最小调用示例（合成示意，非正式案例答案）

输入为两篇文件名的占位示例：`/input/source.pptx`（2 页源稿）、`/input/target.pptx`（含真实 master/layout/theme）、`/input/case.json` 和论文 `paper.pdf`。冻结条件为方法评审听众、8 分钟、恰好 2 页。`minimal-plan.json` 展示计划和证据格式，不含任何正式案例内容。

```bash
S=/skills/weekly-skill
python3 "$S/scripts/ppt_adapt.py" run \
  --case /input/case.json --task /input/task.md \
  --source /input/source.pptx --template /input/target.pptx \
  --plan /skills/weekly-skill/examples/minimal-plan.json \
  --work /app/work --output /app/output
```

逐页实际查看 `/app/output/png/slide-01.png` 和 `slide-02.png`，写入 `/app/work/visual-review.json` 后运行 `audit`（完整命令见 `references/interface.md`）。

示意输出结构：

```text
/app/output/final.pptx                 # 可编辑的 2 页终稿
/app/output/final.pdf                  # 同一 PPTX 哈希对应的新导出
/app/output/png/slide-01.png           # 第 1 页实际渲染
/app/output/png/slide-02.png           # 第 2 页实际渲染
/app/output/page-records.json          # 每页继承、证据和偏差
/app/output/evidence-validation.json   # 实际来源回读
/app/output/time-validation.json       # 190+290=480 秒的非均匀估算
/app/output/closure.json               # 首个全稿、最终闭合和合同复核
/app/output/result.json                # case_id + 动态合同字段
```

只有结构、内容、来源证据和逐页视觉复核均闭合时，示例状态才可为 `complete`；否则保留 `partial` 并列出具体限制。此示例不附带预制 PPTX，也不代表平台三案例或任何得分。
