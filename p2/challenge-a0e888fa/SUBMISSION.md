# SUBMISSION — 科研数据清洗与处理

## 好任务

已发表聚合表在转录和存储中可能出现缺失码、编码错乱、单位异写、重复转录及主键冲突。这些问题若被均值插补、同名合并或统计删点处理，会把存储故障误作科学观测，并破坏后续复核。本作品聚焦当前 revision2 限定的任务：依据实际 workorder、数据字典和逐指标 QC 规则完成可逆、可审计的清洗。它不是原始实验分析，不推断总体统计，不填补缺失或无效源值，也不依赖 `quality-gold.md`。

## 好作品

Skill 入口为 `scripts/cleaning.py`，以 `/input/case.json`、`/input/task.md`、实际表格、字典和 workorder 为输入，在 `/app/work` 保存 Agent 决策，在 `/app/output` 保存清洗表和正式结果。标准命令：

```bash
S=/skills/weekly-skill
PYTHONDONTWRITEBYTECODE=1 python3 "$S/scripts/cleaning.py" run --input /input --work /app/work --output /app/output
PYTHONDONTWRITEBYTECODE=1 python3 "$S/scripts/verify_outputs.py" --input /input --output /app/output --report /app/output/independent_verification.json
```

核心能力包括：

- 原文件哈希、来源记录、稳定内部行 ID、源 `record_id` 独立保留与映射、原值/清洗值分层及逐字段 change 记录；
- 未测、低于检出限、录入缺失、无效源值、真实 0 的分类，不使用插补；
- 主键精确重复、冲突、近似候选及批次/时间受保护语义，保留顺序确定且可复现；
- 十进制精确数值、科学计数法、量纲/方向/公式齐全的单位换算，显式日期格式且不自行添加时区；
- 软离群只标记保留，硬 QC 的判无效或排除仅按明确规则执行；
- 有界规则预检和单一 `next_action`，未绑定引用明确失败；Markdown 自动生成带原始行号的转录骨架；预检文件在提前异常路径也会写出，`next_action` 按实际 JSON/Markdown 来源给出对应动作；
- XLSX 表格经 openpyxl 读取（数字单元格按最短往返十进制文本转 Decimal 并记录 warning，时间对象按 ISO 序列化并记录 warning）；独立校验器在 openpyxl 可用时按 sheet 与源行独立回读 XLSX 源单元格；
- `properties`、直接字典、`fields` 和列表四种 `output_contract` 的精确投影、递归 required/type/additionalProperties、闭合字段检查、原始 case ID、诚实 partial/failed、输入指纹和核心产物哈希；Schema `default`/`const` 不替代真实计算，孤立非核心数值必须补实际复算代码与 JSON 指针；
- 独立校验器直接回读 CSV/TSV/TXT/JSON/JSONL 源单元格及 openpyxl 可用的 XLSX 源单元格和真实 JSON 规则 locator，核对 raw/change 原值、单位因子、QC 限值和主键，并从最终文件重算行数、缺失分子/分母、类别、重复组和转换，将四种记录别名逐字段比较到同一 CSV；未覆盖的 XLSX（缺 openpyxl）与非 JSON 规则来源在 `source_oracle`/`rule_oracle` 中明确披露。

`SKILL.md` 给出触发条件和完整操作顺序；`references/rules.md` 定义规则接口；`references/outputs.md` 定义输出、失败与核验语义；`examples/minimal/` 是明确标注的合成最小示例，不是正式案例或答案。

## 好效果

本地验证均使用合成输入，不是平台成绩：

- 反向测试在朴素基线上实际击中 6 类缺陷：静默插补、跨批次误合并、合法极值删除、单位方向错误、陈旧计数和闭合合同额外字段。
- 旧功能/异常回归 27 个场景、102 项断言和旧独立审查 16 个探针全部通过。旧专项 24 个场景中 20 个通过；其余 4 个正是旧版允许孤立数值 override 成功的断言，现按新增科学门禁拒绝。数值精度本身未回退，新增的带复算证据标量、嵌套数值及高精度正例均通过。
- 新留出验证 20 个场景、76 项检查全部通过，覆盖嵌套/重命名规则、`rules` 包装、Markdown workorder、四种合同、孤立数值拒绝、源行偏移、列交换、CSV/JSON 原值，以及因子、QC、主键和复算值篡改。
- R3 新增 8 个场景、40 项检查全部通过：XLSX 十进制单元格清洗与独立源 oracle 计数、多 sheet XLSX 绑定、刷新哈希后 XLSX 源单元格篡改拒绝、缺 openpyxl 时 XLSX 覆盖限制披露、JSON 未绑定规则与 Markdown 的 `next_action` 区分、提前异常仍写出 failed 预检与单一动作、CSV 规则来源列入未核验披露。
- R2 阶段曾完成同一未见 Markdown/`fields` 合同案例的三臂 fresh-context SciMaster 对照：无 Skill、冻结旧版、R2 的独立科学错误均为 0；完成状态分别为 success、partial、success，模型请求 30/44/31，墙钟 170.511/218.334/106.339 秒。该历史结果属于 R2 脚本，R3 未重新运行 fresh-model 冷启动，不把其冒充 R3 新证据；它也不是官方 DeepSeek Harness 或平台得分。

平台正式三案例、隐藏白板、`environment/resources.yaml` 和实际平台得分在开发环境中不可得，因此不声称已覆盖所有未公开材料或取得特定分数。
