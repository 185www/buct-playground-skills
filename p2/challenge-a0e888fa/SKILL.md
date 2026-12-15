---
name: auditable-research-data-cleaning
description: 用于 Agent 按实际 workorder、数据字典和逐指标 QC 规则清洗已发表聚合表转录，处理缺失语义、存储编码故障、重复冲突、单位日期转换与质量复核；不用于原始实验总体推断、统计建模、自动插补或无表格材料的论文写作
---

# 可逆、可审计的科研数据清洗

## 1. 触发与题意边界

当 `/input/case.json` 和 `/input/task.md` 要求清洗聚合表转录，并提供或引用数据字典、单位/QC 规则和 workorder 时启用。材料可能含显式注入的存储/编码故障。

只执行当前材料支持的操作。**不得填补缺失或无效源值，不推断总体统计，不把聚合表当原始实验，不按文件标签猜科学事实，不等待 `quality-gold.md`。** 前文若出现可选插补等泛化示例，当前案例的明确 workorder 和 revision2 优先。

近似重复、语义不明或任务特有分析可由 Agent 判断，但必须写来源、理由和审计。确定字段只能由脚本写入，Agent 不得手工覆盖。

## 2. 最小完整路径

先阅读实际 case、task、字典和 workorder，确认表、主键、缺失码、目标单位、QC 和输出合同。立即执行一次完整入口；它会在解析表格前写入合同完整的诚实 partial，再继续处理：

```bash
S=/skills/weekly-skill
PYTHONDONTWRITEBYTECODE=1 python3 "$S/scripts/cleaning.py" run --input /input --work /app/work --output /app/output
```

标准库路径支持 CSV/TSV/TXT、JSON/JSONL 及 JSON/YAML 规则；XLSX 需要 openpyxl，YAML 需要 PyYAML。输入表、字典和 workorder 由内容与实际文件发现，不使用开发机个人路径。

运行后只读紧凑的 `review_required.json`、`quality_report.json`、`resolved_rules.json` 和必要的目标记录，不要把整张原表粘贴进上下文。正式输出位于 `/app/output`，包括清洗表、原值层、逐记录审计、change 记录、质量报告、provenance、独立校验和 `result.json`。字段语义见 `references/outputs.md`。

## 3. 按未决类型续做

### 机器不可读的规则

若字典或 workorder 是 Markdown 等说明，读取原文并在 `/app/work/agent_rules.json` 转录为 `references/rules.md` 所述 JSON。必须写 `source_locator`。该文件只补充缺失规则；与现有字典/workorder 不同的重叠条款会保留原条款并报告 `rule_conflict`。然后完整重跑上述 `run`。

### 缺失、单位和日期

- 空单元格可归类为录入缺失；`ND`、`-999` 等只有在实际规则中才能映射为相应语义。未映射时保留原值并审查。
- 区分未测、低于检出限、录入缺失、无效源值和真实 0；所有缺失类别只规范化为指定缺失表示，绝不计算替代值。数值型 `missing_output`（包括 `0`）不得充当普通数值缺失标记：实际记录合同允许 `null` 时改用显式 `null` 并保留逐单元格类别；合同不能表达时拒绝该表示、保留原值或待审转换值并维持 partial。
- 单位按量纲、精确因子和方向转换，保留原始文本与公式。JSON/YAML 规则、override 和 JSON 数据在 Decimal 化之前不经过二进制 float；JSON 数值按原精度输出。源单位缺失、量纲不符、显式因子与已知 SI 关系冲突或反向换算不能有限精确表示时，保留原值并维持 partial。
- 日期仅按声明格式转换，不添加时区或有效位规则。

### 重复与异常

- 主键及保留顺序来自 task/workorder。缺失语义参与精确重复判定；缺失、无效或未决主键禁止自动排除。
- 近似重复只生成候选。批次、时间或受保护来源语义不同则保留分离，不因同名覆盖。
- 软离群只标记保留。硬 QC 的 `invalid` 或 `exclude` 只有规则明示时执行，且保留原值、原因和排除对照。
- 需要 Agent 裁决时按 `references/rules.md` 写 `/app/work/decisions.json`，包含 group ID、动作、理由和真实 `source_locator`，再完整重跑 `run`。

### 合同中的任务特有分析

若实际 `output_contract` 还要求统计、代码结果或其他非固定字段，根据当前材料完成并将字段值写入 `/app/work/result_overrides.json`，同时在 `/app/output` 保存分析代码/来源。Schema 的 `default`/`const` 只是约束注解，不能代替真实计算；没有确定结果或显式 override 时保留诚实缺失并阻止 success。不得覆盖 case ID、状态、来源、不确定性、change records、清洗记录、质量报告等确定字段，不得增加合同外字段。优先完整重跑 `run`。

仅当核心清洗数据不变、只需补全非确定合同字段或复核既有输出时，才使用：

```bash
PYTHONDONTWRITEBYTECODE=1 python3 "$S/scripts/cleaning.py" finalize --input /input --work /app/work --output /app/output
```

`finalize` 会检查输入指纹、核心哈希和结果内容；篡改、陈旧或仍有未决事项时不能重新标 success，并同步更新所有当前状态文件。

## 4. 可编辑产物和真实预览

若 workorder 明确要求 Office、slide 或 diagram，必须在 `/app/output` 同时保存可编辑源文件和实际渲染的 PDF/PNG 预览，并检查真实渲染内容。渲染器不可用或失败时保留可编辑文件、说明工具失败并维持 partial；不得伪造预览。运行时二进制不纳入文本 Skill 包。

## 5. 最终独立核验

每次最终交付前执行：

```bash
PYTHONDONTWRITEBYTECODE=1 python3 "$S/scripts/verify_outputs.py" --input /input --output /app/output --report /app/output/independent_verification.json
```

核验从最终 CSV/JSONL 独立重算行分区、缺失分子/分母/类别、重复组、QC 和转换，复核精确公式、规则指针及递归合同 required/type/additionalProperties。实际使用的 `records`、`cleaned_records`、`cleaned_data`、`rows` 别名均与同一最终 CSV 逐记录逐字段比较，包括空单元格对应键；源 `record_id` 与内部 lineage ID 按 provenance 映射分别回读。报告与结果不一致、输入指纹陈旧或存在未决审查时不得声称 success。

- `success`：合同完整、无未决问题且独立校验通过。
- `partial`：已完成部分可用，明确列出材料缺失、规则不明、冲突或不支持的任务；可用已披露的 null 占位等待续做。
- `failed`：没有可用表格、case 损坏或工具故障阻止正常收尾。

`run` 对可复核的 success/partial 返回 0；校验或收尾失败返回非 0。即使返回 0，也必须读取实际 status。空表可交付零行/零分母；整列缺失可交付全缺失表；二者都不得引出总体结论。

## 6. 预算与保存纪律

按 64 次模型请求、900 秒、单次 16384 tokens 控制：先运行并保存 partial，优先完成正式清洗和合同字段，再处理少量未决项；只查看相关记录和 change ID，避免重复全表展开。规则/决策变更后完整重跑，不让多个写入者覆盖同一字段。失败时保留已完成的正式产物，并区分 `material_missing`、`material_corrupt`、`rule_unresolved`、`tool_failure` 和 `unsupported_task`。

最小合成调用与示意输出见 `examples/minimal/README.md`。该示例不是正式案例、答案或平台成绩。
