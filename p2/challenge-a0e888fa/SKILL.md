---
name: auditable-research-data-cleaning
description: 当 /input 提供聚合表转录（CSV/TSV/TXT/JSON/JSONL/XLSX）及 case.json、数据字典、workorder 或逐指标 QC/单位规则时，按实际规则完成可审计清洗并产出 result.json；用于“清洗已发表聚合表转录”“规则预检与 Markdown 规则转录”“缺失/重复/单位/日期处理与质量报告复核”；不用于原始实验总体推断、统计建模与假设检验、自动插补或填补缺失、凭文件名猜科学事实，也不用于没有表格材料的论文写作。
---

# 可逆、可审计的科研数据清洗

## 0. 先看这里

目标：依据当前 `/input/case.json`、`task.md`、实际表格、数据字典和 workorder，产出可复跑、可逐字段复核的清洗结果与质量报告。

硬约束：

- 只执行当前材料明确支持的操作。**不得填补缺失或无效源值，不推断总体统计，不把聚合表当原始实验，不按文件标签猜科学事实，不等待 `quality-gold.md`。**
- 数值只走精确十进制路径；不静默丢精度，不自行添加时区或有效位。
- 确定性字段（`status`、`sources`、`uncertainty`、`change_records`、清洗表、质量报告等）只由脚本写入，Agent 不手工覆盖。
- 任何非核心数值结果（含嵌套数值）必须绑定输出内实际复算代码和 JSON 数值指针；孤立字面数值会被清洗器与独立核验共同拒绝。
- 先保存合同完整的诚实 partial，再逐步补全；材料缺失、规则未决或校验失败时保持 `partial`，不得伪造 `success`。

最短路径（立即运行并保存 partial）：

```bash
S=/skills/weekly-skill
PYTHONDONTWRITEBYTECODE=1 python3 "$S/scripts/cleaning.py" run --input /input --work /app/work --output /app/output
```

运行后先读 `/app/output/next_action.txt`（有且仅有一行）和 `/app/output/rule_preflight.json`，再按需只读 `review_required.json`、`quality_report.json` 及必要目标记录；不要把整张原表粘贴进上下文。输出字段见 `references/outputs.md`，规则接口见 `references/rules.md`。

标准库路径支持 CSV/TSV/TXT、JSON/JSONL 及 JSON 规则；YAML 规则需要 PyYAML，XLSX 表格或规则需要 openpyxl。输入表、字典和 workorder 由内容与实际文件发现，不使用开发机个人路径。

## 1. 触发与题意边界

当 `/input/case.json` 和 `/input/task.md` 要求清洗聚合表转录，并提供或引用数据字典、单位/QC 规则和 workorder 时启用。材料可能含显式注入的存储/编码故障。

只执行当前材料支持的操作。前文若出现可选插补等泛化示例，当前案例的明确 workorder 和 revision2 优先。近似重复、语义不明或任务特有分析可由 Agent 判断，但必须写来源、理由和审计。

## 2. 编号流程

### 2.1 读取实际输入与规则

读取 `/input/case.json`、`task.md` 和实际发现的表格、字典、workorder。确认表、主键、保留顺序、缺失码、目标单位、QC 和 `output_contract` 形式。

- 通过条件：能指出每条科学规则的来源文件与位置；不能确认的规则保持未决。
- 失败处理：材料缺失或损坏时不要猜值，记录 `material_missing`/`material_corrupt`，仍运行入口保存可用 partial。

### 2.2 运行入口并读取预检

执行第 0 节命令。它先原子写入合同完整的 partial，再解析表格并生成清洗产物。

- 读取：`next_action.txt`、`rule_preflight.json`、`result.json`。
- 通过条件：已产出 `result.json`；`rule_preflight.status` 不为 `failed`，或失败项可逐条追溯。
- 失败处理：预检最多列 100 项。被引用但未绑定的规则会明确失败，不得猜接口或静默改标成功；按 `next_action` 修复后完整重跑。

### 2.3 机器不可读的规则（Markdown 等）

若字典或 workorder 是 Markdown 等说明，`run` 会生成 `/app/work/agent_rules.skeleton.json`，带实际文件名、行号范围、接口字段和占位符。读取原文，按骨架在 `/app/work/agent_rules.json` 转录为 `references/rules.md` 所述 JSON，必须保留真实 `source_locator`，然后完整重跑第 0 节命令。

- 占位符不是科学默认值；不要手工编写或预置另一套中间计划。
- 该文件只补充缺失规则；与现有字典/workorder 不同的重叠条款会保留原条款并报告 `rule_conflict`。
- 通过条件：`rule_preflight.status=passed` 且对应 Markdown 问题不再出现；否则保持 partial。

### 2.4 缺失、单位和日期

- 空单元格可归类为录入缺失；`ND`、`-999` 等只有在实际规则中才能映射为相应语义。未映射时保留原值并审查。
- 区分未测、低于检出限、录入缺失、无效源值和真实 0；所有缺失类别只规范化为指定缺失表示，绝不计算替代值。数值型 `missing_output`（包括 `0`）不得充当普通数值缺失标记：实际记录合同允许 `null` 时改用显式 `null` 并保留逐单元格类别；合同不能表达时拒绝该表示、保留原值或待审转换值并维持 partial。
- 单位按量纲、精确因子和方向转换，保留原始文本与公式。JSON/YAML 规则、override 和 JSON 数据在 Decimal 化之前不经过二进制 float；JSON 数值按原精度输出。源单位缺失、量纲不符、显式因子与已知 SI 关系冲突或反向换算不能有限精确表示时，保留原值并维持 partial。
- XLSX 数字由 openpyxl 暴露为 IEEE double；读取器按最短往返十进制文本转 Decimal 并在 warning 中披露，不把 Python 二进制 float 带入算术或 JSON。XLSX 原生时间对象记录为带单元格位置的 ISO 序列化 warning。
- 日期仅按声明格式转换，不添加时区或有效位规则。

### 2.5 重复与异常

- 主键及保留顺序来自 task/workorder。缺失语义参与精确重复判定；缺失、无效或未决主键禁止自动排除。
- 近似重复只生成候选。批次、时间或受保护来源语义不同则保留分离，不因同名覆盖。
- 软离群只标记保留。硬 QC 的 `invalid` 或 `exclude` 只有规则明示时执行，且保留原值、原因和排除对照。
- 需要 Agent 裁决时按 `references/rules.md` 写 `/app/work/decisions.json`，包含 group ID、动作、理由和真实 `source_locator`，再完整重跑第 0 节命令。

### 2.6 合同中的任务特有分析

若实际 `output_contract` 还要求统计、代码结果或其他非固定字段，根据当前材料完成并将字段值写入 `/app/work/result_overrides.json`，同时在 `/app/output` 保存分析代码与来源。

- 合同可为 `properties`、直接字典、`fields` 包装或字段列表；闭合键集、required、嵌套类型和原始 case ID 均按原合同保留。
- **任何非核心数值结果（含嵌套数值）都必须按 `references/rules.md` 绑定输出内实际复算代码和 JSON 数值指针；孤立字面数值会由清洗器与独立核验共同拒绝。**
- Schema 的 `default`/`const` 只是约束注解，不能代替真实计算；没有确定结果或显式 override 时保留诚实缺失并阻止 success。
- 不得覆盖 case ID、状态、来源、不确定性、change records、清洗记录、质量报告等确定字段，不得增加合同外字段。

仅当核心清洗数据不变、只需补全非确定合同字段或复核既有输出时，才使用 `finalize`：

```bash
PYTHONDONTWRITEBYTECODE=1 python3 "$S/scripts/cleaning.py" finalize --input /input --work /app/work --output /app/output
```

`finalize` 会检查输入指纹、核心哈希和结果内容；篡改、陈旧或仍有未决事项时不能重新标 success，并同步更新所有当前状态文件。优先完整重跑 `run`。

### 2.7 可编辑产物和真实预览

若 workorder 明确要求 Office、slide 或 diagram，必须在 `/app/output` 同时保存可编辑源文件和实际渲染的 PDF/PNG 预览，并检查真实渲染内容。渲染器不可用或失败时保留可编辑文件、说明工具失败并维持 partial；不得伪造预览。运行时二进制不纳入文本 Skill 包。

### 2.8 最终独立核验

每次最终交付前执行：

```bash
PYTHONDONTWRITEBYTECODE=1 python3 "$S/scripts/verify_outputs.py" --input /input --output /app/output --report /app/output/independent_verification.json
```

- 读取：`independent_verification.json` 的 `valid`、`errors`、`metrics.source_oracle`、`metrics.rule_oracle`。
- 通过条件：`valid=true`，`result.status` 为 `success` 或可复核的 `partial`，且没有未决 `review_required.json` 条目。
- 失败处理：按 `errors` 指出的文件、记录或 rule locator 修复输入/规则/decisions 后**完整重跑 `run`**；不要手工改清洗表或哈希来“修绿”。

核验器独立回读 CSV/TSV/TXT/JSON/JSONL 源单元格，并在 openpyxl 可用时独立回读 XLSX 源单元格（按 sheet 与源行绑定，使用与读取器相同、已披露的单元格规范化）；它比较 locator 指向的真实 JSON 单位因子、QC 限值、主键与执行规则，也从最终 CSV/JSONL 重算行分区、缺失分子/分母/类别、重复组、QC 和转换，复核精确公式、四种合同形式、数值复算证据及递归 required/type/additionalProperties。实际使用的 `records`、`cleaned_records`、`cleaned_data`、`rows` 别名均与同一最终 CSV 逐记录逐字段比较，包括空单元格对应键；源 `record_id` 与内部 lineage ID 按 provenance 映射分别回读。

XLSX 源单元格在 openpyxl 缺失或读取失败时、非 JSON 规则文档（CSV/YAML/XLSX 规则）的规则值不在独立 oracle 的完整覆盖范围；报告以 `unsupported_*`、`unverified_*`、`rule_oracle.non_json_value_unverified_sources` 明确披露。任意 `.py`/`.sql` 只检查存在、路径与数值一致，verifier 不执行其代码。报告与结果不一致、输入指纹陈旧或存在未决审查时不得声称 success。

- `success`：合同完整、无未决问题且独立校验通过。
- `partial`：已完成部分可用，明确列出材料缺失、规则不明、冲突或不支持的任务；可用已披露的 null 占位等待续做。
- `failed`：没有可用表格、case 损坏或工具故障阻止正常收尾。

`run` 对可复核的 success/partial 返回 0；校验或收尾失败返回非 0。即使返回 0，也必须读取实际 status。空表可交付零行/零分母；整列缺失可交付全缺失表；二者都不得引出总体结论。

## 3. 常见失败与处理

| 症状 | 原因 | 处理 |
|---|---|---|
| `rule_preflight.status=failed`，含 `unbound_markdown_rule` 或 `unbound_rule_reference` | 规则来源为 Markdown，或引用/操作字段未绑定到可执行规则 | 读 `next_action.txt`；Markdown 按带行号的 skeleton 转录到 `/app/work/agent_rules.json` 并保留 `source_locator`；JSON 引用绑定到真实字段或删除无效引用；完整重跑 `run` |
| `flag_unclassified_token` 或缺失码 `-999`/`ND` 被保留 | 字典/workorder 未给出该 token 的缺失语义 | 不自行猜测；按实际来源补充 `missing_tokens` 或录入 decision/审查；无法确认时保持 partial |
| `flag_unresolved_unit`、单位换算被拒绝或 `rule_conflict` | 源单位缺失、量纲不符、显式因子与 SI 关系冲突、反向不可有限表示，或数值型 `missing_output` 与合同冲突 | 核对源单位和实际规则；补充正确 `unit_column`/`conversions` 或改合同允许的 `null` 表示；不能解决时保留原值并维持 partial |
| XLSX 运行报 openpyxl 缺失或读取失败 | 环境未安装 openpyxl、文件损坏或含非有限数字 | 安装/换可用读取路径前不要静默转 CSV；记录 `tool_failure`/`material_corrupt`，保留 partial；XLSX 数字浮点单元格现按最短往返十进制转 Decimal 并记录 warning |
| verifier 报 `Raw source-cell mismatch`、`Change original_value differs`、因子/QC/主键不符或 `input_fingerprint` 陈旧 | 输入或规则被改、候选产物被手工编辑、规则 locator 指向错误 | 撤销手工修改；从源文件与真实规则重新 `run`；不要通过刷新哈希掩盖差异 |
| `finalize` 失败或状态回退为 partial | 核心清洗数据已变、输入指纹陈旧、仍有未决审查或合同字段缺失 | 改用完整 `run` 重跑；只对不改变核心数据的合同补全使用 `finalize` |
| 非核心数值被拒绝：`isolated literal` / `lacks one recomputation binding` | override 中是孤立字面数值，缺实际复算代码或独立 JSON 指针 | 在 `/app/output` 保存非空 `.py`/`.sql` 与独立 JSON，按 `values` + `evidence` 绑定 `recompute_path`/`code_path` 后重跑 |

## 4. 收尾检查清单

交付前逐条勾选；每项对应合同字段或已知缺陷：

- [ ] `result.json` 的 `status` 为 `success` 或诚实 `partial`；`success` 仅在合同完整、`review_required.json` 为空且 `independent_verification.valid=true` 时使用。
- [ ] `result.json` 键集与当前 `output_contract` 完全一致，`case_id` 等于 `case.json` 原始值，无合同外字段。
- [ ] `cleaned.csv`、`excluded_records.csv` 与 `raw_records.jsonl` 行分区一致；源 `record_id` 与内部 lineage ID 均按 provenance 保留。
- [ ] 缺失/无效单元格全部进入 `missingness.csv`，类别正确、无插补、真实 0 未计为缺失；数值型 `missing_output` 冲突未被静默接受。
- [ ] 单位换算保留原值、公式、方向、因子与偏移；QC 动作与规则一致；原值/change 与独立源回读一致。
- [ ] 重复组保留/排除有明确规则或 decision 理由；缺失/无效主键未被自动排除；受保护批次未被合并。
- [ ] 非核心数值均有独立复算代码与 JSON 指针，`analysis_evidence.json` 与 `result.json` 数值一致。
- [ ] `independent_verification.json` 已查看：`source_oracle.unsupported_*`、`rule_oracle.non_json_value_unverified_sources`、`unverified_*` 均已理解并写入不确定性/限制；XLSX 表格在 openpyxl 可用时已进入 `checked_xlsx_records`。
- [ ] 没有伪造文件、凭据、预览或平台分数；任何未决项均保留在 `review_required.json` 与 `uncertainty`。【检查通过不等于科学正确；校验器不执行任意分析代码，也不证明隐藏评分结果。】

## 5. 不要做

- 不要按列均值/中位数/前后值填补缺失，也不要把“未检测”和真实 0 混为一谈。
- 不要凭文件名、领域标签或 `quality-gold.md` 猜科学事实；不要手工覆盖脚本生成的确定字段或哈希。
- 不要让孤立字面数值冒充分析结果；不要把 `default`/`const` 或占位符当真实计算。
- 不要为让 verifier 变绿而改清洗表、审计、change 记录或刷新哈希；修复源规则后完整重跑。
- 不要对缺失/无效主键做自动去重，不要因统计位置删除真实观测，也不要伪造渲染预览。

## 6. 预算与保存纪律

按 64 次模型请求、900 秒、单次 16384 tokens 控制：先运行并保存 partial，优先完成正式清洗和合同字段，再处理少量未决项；只查看相关记录和 change ID，避免重复全表展开。规则/决策变更后完整重跑，不让多个写入者覆盖同一字段。失败时保留已完成的正式产物，并区分 `material_missing`、`material_corrupt`、`rule_unresolved`、`tool_failure` 和 `unsupported_task`。

最小合成调用与示意输出见 `examples/minimal/README.md`。该示例不是正式案例、答案或平台成绩。
