# 调用接口与合同

## 环境与路径

运行时 Skill 安装于 `/skills/weekly-skill`。核心适配仅依赖 Python 3.10+ 标准库；PDF/PNG 导出需要 LibreOffice/soffice 和 Poppler `pdftoppm`、`pdfinfo`、`pdftotext`。`pdffonts`、`fc-match` 用于可用的字体核验。实测环境为 LibreOffice 24.2.7.2；其他版本须重新记录，不推断版式不变。

官方路径为 `/input`、`/app/work`、`/app/output`。以下命令中的 `S` 均可用 `S=/skills/weekly-skill` 设置。先运行 `python3 "$S/scripts/ppt_adapt.py" --help` 核对当前脚本接口。

## 1. 只读盘点

```bash
python3 "$S/scripts/ppt_adapt.py" inspect \
  --source /input/source.pptx --template /input/target.pptx \
  --output /app/work/initial-inspect
```

输出源/目标的页面对象、尺寸、占位符、layout/master/theme、part、content type 和哈希清单，不修改输入。

## 2. 尽早形成全册 partial

```bash
python3 "$S/scripts/ppt_adapt.py" run \
  --case /input/case.json --task /input/task.md \
  --source /input/source.pptx --template /input/target.pptx \
  --work /app/work --output /app/output --skip-render
```

`run` 在读取合同后立即原子写入 `/app/output/result.json`，状态为 `partial`；随后复制输入、盘点并适配全部页面。源稿/模板文件名可自动发现，但多文件或歧义情况必须显式传 `--source` 和 `--template`。

## 3. 补齐计划并正式渲染

审阅 `/app/work/adaptation_plan.json`、源论文和 `page-records.json`，在同一计划文件中补齐页级证据、layout/槽位决定和偏差，然后运行：

```bash
python3 "$S/scripts/ppt_adapt.py" run \
  --case /input/case.json --task /input/task.md \
  --source /input/source.pptx --template /input/target.pptx \
  --work /app/work --output /app/output --engine libreoffice
```

已有 `/app/work/adaptation_plan.json` 时自动复用；也可用 `--plan /app/work/reviewed-plan.json` 显式指定。每次渲染均在独立临时目录重新产生 PDF 和全页 PNG，旧文件哈希不能冒充新导出。只有实际缺陷才追加一次 `--repair-round 1`；接口只接受初始 0 和修复 1，拒绝后续循环修复。

计划主要字段：

- `case`：实际 case 的只读副本，用于核对冻结约束。
- `audience`、`total_minutes`、`exact_slide_count`：与 case 一致；不一致会产生未解决告警。
- `slide_layout_map`：如 `{"1": "Target Cover", "2": "Target Content"}`。自动/显式选择均检查 placeholder 类型、槽位重叠、页面边界和语义容量；不可行项明确降级。
- `shape_placeholder_map`：如 `{"4": {"6": "body", "7": "obj"}}`，键可为源 shape ID 或 name。剩余对象独立放入目标单元格，不做源组统一缩放。
- `minimum_font_sizes`：`title/body/table` 的点值下限。
- `page_evidence`：每页最小充分来源定位列表。支持实际 PPTX slide/shape/可达部件/XLSX 单元格、PDF 页及可选 quote、UTF-8 文本行或标签回读；PPTX 定位必须含实际 slide part、shape ID、可达部件或工作簿单元格锚点，只有抽象标签会被拒绝。错误来源、错页、漏页和 quote 不匹配均拒绝 complete。
- `page_time_seconds`：如 `{"1": 45, "2": 125}`；必须恰好覆盖全稿、逐页为正且合计等于 `total_minutes × 60`。未提供时生成内容加权非均匀估算；所有时间都标记为估算而非排练。
- `deviations`：逐页替代、直接几何和其他允许偏差。
- `preserve_background_slides`：仅任务明确允许保留源背景的页码。
- `clone_auxiliary_types`：默认 `['ftr', 'sldNum']`；只有任务要求才加入 `dt` 或 `hdr`。
- `uncertainty`：记录实际来源/工具/科学限制；`force_partial` 在 case 要求的验证未闭合时显式阻止 `complete`。

## 4. 逐页视觉复核与终审计

创建 `/app/work/visual-review.json`：

```json
{
  "status": "reviewed",
  "slides": [
    {"slide_number": 1, "checked": true, "source_compared": true, "target_compared": true, "issues": [], "notes": "实际查看该页 PNG 并核对来源与目标 layout"}
  ]
}
```

`slides` 必须覆盖全部终稿页。存在未修问题时保留在 `issues`，不能为通过而省略。

```bash
python3 "$S/scripts/ppt_adapt.py" audit \
  --case /input/case.json \
  --source /input/source.pptx --template /input/target.pptx \
  --work /app/work --output /app/output \
  --visual-review /app/work/visual-review.json
```

该命令重新打开当前 PPTX/PDF/PNG，而非信任适配时缓存；每页 `layout_geometry_check` 缺失或不可行、当前终稿实际使用的 layout 几何不可行、`/app/output` 除 `final.pptx` 外出现其他 pptx/potx，均作为结构错误返回非零。视觉未完成、证据缺失、适配/渲染告警或科学问题均保持 `partial`。

仅重新渲染可运行：

```bash
python3 "$S/scripts/ppt_adapt.py" render \
  --pptx /app/output/final.pptx --work /app/work --output /app/output
```

## 输出文件

- `final.pptx`：唯一终稿，output 根目录不得残留其他 pptx/potx；全页文本、形状、表格和原生图表保持独立可编辑。
- `final.pdf`、`png/slide-NN.png`：同版本导出件。
- `page-records.json`：逐页继承、格式来源、文本/公式/动画、证据、估算时间和偏差。
- `dependency-reconciliation.json`：普通部件字节对账及 `.rels` 语义对账。
- `render-manifest.json`、`audit.json`、`visual-review.json`、`adaptation-warnings.json`、`version.json`：过程与验收记录。
- `evidence-validation.json`、`time-validation.json`：重新打开实际来源后的逐页证据与时间回读，错误会使审计非零并保持 partial。
- `closure.json`：首个完整可编辑稿、首个完整可评分稿、最终闭合和最终合同审计里程碑；`repair_round` 至多为 1。
- `result.json`：精确 `case_id` 加原 `output_contract` 允许的字段。

`case_id` 是 Harbor 明确要求的运行时信封字段。除该字段外，不向闭合合同增加任意键；若合同自身声明 `additionalProperties=false`，其允许列表应显式包含 `case_id`。若实际 case 同时禁止该必填字段，保留上游冲突说明并保持 `partial`，不静默选择方便解释。

`result.json` 只放合同允许的状态、sources、uncertainty、change_records 和主产物/页记录；额外诊断留在上述独立过程文件。所有结果更新采用同目录原子替换，early partial 不会只留在 `/app/work`。
