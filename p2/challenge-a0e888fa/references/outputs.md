# 输出、核验与失败语义

## 正式输出

每次运行在 `/app/output` 生成下列文本产物；`result.json` 只含实际合同字段及 Harbor 全局要求的 `case_id`。

| 文件 | 内容与复核用途 |
|---|---|
| `cleaned.csv` | 最终保留记录；`table_id`、内部稳定行 ID 和科学字段分开。源表自有 `record_id` 原样保留，内部 ID 使用 `_clean_record_id` 或无冲突替代名，实际列名与来源映射见 `provenance.json.tables[].lineage`；CSV headers 包含全部实际字段 |
| `excluded_records.csv` | 被排除记录、排除原因、重复组和保留记录对照；非重复排除的保留 ID 为空 |
| `raw_records.jsonl` | 原始记录、原文件 SHA-256、来源记录位置 |
| `audit_records.jsonl` | 每条输入的原值、清洗值、主键、行状态、QC 标记、change ID 和排除信息 |
| `change_records.jsonl` | 每字段原值、规范值、规则、真实可解析的来源指针、动作、理由、状态及换算参数 |
| `missingness.csv` | 缺失/无效单元格的类别、原值、规范缺失表示、原因和来源 |
| `duplicate_review.json` | 精确重复、主键冲突、近似候选和受保护差异组；含 key_valid 与缺失语义 |
| `quality_report.json` / `.md` | 输入/最终/排除行数、逐字段缺失分子分母及类别、重复组、转换、QC 与交叉核对 |
| `resolved_rules.json` | 本次实际执行的合并规则和规则来源哈希 |
| `rule_preflight.json` / `next_action.txt` | 最多 100 项的规则绑定预检及唯一下一步；Markdown 骨架在实际 work 目录，不含预制答案 |
| `analysis_evidence.json` | 非核心数值字段对应的复算代码路径、独立 JSON 指针及嵌套 value_path |
| `review_required.json` | 材料缺失、规则不明、冲突、不支持任务等未决事项 |
| `provenance.json` | 输入哈希、编码/分隔符、规则、决策文件、实际 Skill 脚本哈希、Python 版本与当前状态 |
| `run_state.json` | 输入指纹和核心文件哈希，用于阻止陈旧结果被重新标成功 |
| `independent_verification.json` | 独立读取最终文件后的检查、错误与重算指标 |
| `run_log.json` | 当前状态、结束时间、未决错误和校验结果 |
| `result.json` | 从当前 `case.json.output_contract` 投影的结构化结果 |

清洗表只含保留记录，因此最终行数是 `cleaned.csv` 的数据行数。字段缺失率分母是该表最终保留且包含该字段的记录数；排除记录不进入分子或分母。零行表的缺失率为 `null`，分母为 0。转换数和 QC 标记另区分保留记录与全部输入记录，不用同一计数器同时充当分子和分母。

## 独立核验

校验器不导入清洗器，重新读取输入和最终 CSV/JSONL：

- 重算输入指纹与核心文件哈希；
- 直接回读 CSV/TSV/TXT/JSON/JSONL 源单元格，并在 openpyxl 可用时独立回读 XLSX 源单元格（按 sheet 与源记录号核对），按真实列名核对 raw/audit/change 原值及 locator；列交换和空行偏移不改变绑定；
- XLSX 独立回读使用与清洗读取器相同且已披露的规范化：原生时间转 ISO 文本，openpyxl 的 IEEE double 数值按最短往返十进制文本转 Decimal；结果在 `metrics.source_oracle.checked_xlsx_records` 中计数；
- 从实际 JSON rule locator 比较单位因子/偏移/方向、QC 限值/动作及主键，不以 `resolved_rules.json` 自证；`metrics.rule_oracle` 列出已读 JSON 规则来源与未做值核验的非 JSON 规则来源；
- 核对原始、保留、排除集合及行分区；
- 从 missingness 明细重算每字段缺失数、类别分布、分母和缺失率；
- 从重复组与审计核对保留/排除关系，禁止已排除记录出现 retained 动作；
- 从 change 记录重算转换数并用独立精确算术复核公式；
- 验证规则 JSON Pointer 实际可解析；
- 对实际使用的 `records`、`cleaned_records`、`cleaned_data`、`rows` 别名逐记录逐字段比较到同一最终 CSV，空单元格也不能省略嵌入键；对质量报告、change 对象/ID 和来源做内容等值比较；
- 检查 `properties`、直接字典、`fields` 和列表四种合同的精确键集、递归 required/JSON 类型/additionalProperties、精确 case_id 和 success 门禁；按 lineage 映射分别核对源 `record_id` 与内部行 ID；
- 拒绝没有复算证据的孤立非核心数值，并核对代码文件、独立 JSON 指针及实际数值。

XLSX 源单元格 oracle 依赖 openpyxl；缺失 openpyxl 或 XLSX 单表读取失败时，该表进入 `source_oracle.unsupported_tables`，相关记录进入 `unsupported_raw_records`。CSV/YAML/XLSX 等非 JSON 规则文档的规则值仍不在独立 rule oracle 的完整覆盖范围内，报告用 `rule_oracle.non_json_value_unverified_sources`、`unverified_explicit_unit_rules`、`unverified_qc_rules` 披露；任意 `.py`/`.sql` 仅检查存在、路径与数值一致，verifier 不执行其代码。校验器通过只证明上述已检查项目一致，不证明科学规则本身完整、任意分析代码语义正确或隐藏评分结果。

## 状态与退出码

- `success`：所有合同必需字段有证据值，无未决科学/材料问题，独立校验通过。
- `partial`：已完成部分可用，但有材料缺失、规则不明、主键冲突、合同缺项、不支持的任务或其他明确限制。partial 可用 `null` 保留已披露的占位，Agent 续做后重跑。
- `failed`：无法取得可用表格、case 损坏或发生阻止正常收尾的工具失败。
- `run` 在 success 或结构完整且可复核的 partial 时退出 0；校验失败、无法保留合同完整结果或 finalize 失败时退出非 0。`independent_verification.valid=true` 仅表示已执行的一致性与合同检查通过，不单独等同于任务 success；仍须读取 `result.status` 和 `review_required.json`。命令参数错误由 argparse 返回 2。

损坏文件、缺失字典、规则不明、工具失败和不支持的任务分别记录，不能混写成“完成”。空表是合法输入：可成功交付零行和零分母，但不得据此推断总体。整列缺失可在规则完整时成功交付，所有值仍为规范缺失。

## 合同闭合冲突

若闭合合同没有声明 Harbor 全局必需的 `case_id`，脚本仍输出 `case_id`，同时写入 `contract_conflict` 并禁止 success；不会把该字段伪装成合同已声明字段。其他额外字段一律不输出。可选但非 nullable 的未知字段为 `null` 时也阻止 success。

## 可编辑 Office、图形与预览

仅当当前 workorder 明确要求时生成 Office/slide/diagram。可编辑源文件和真实渲染的 PDF/PNG 预览都必须放在 `/app/output`，并实际打开渲染结果检查页数、尺寸和可读性。渲染器缺失或失败时保留可编辑文件，记录 `tool_failure`/`unsupported_task` 并维持 partial，不能用空白占位图或声称已渲染。运行时 PDF、PNG、DOCX、PPTX 等二进制不属于只收文本的 Skill 提交包。

## 保存节奏与预算

`run` 在解析表格前先原子写入合同完整的 partial，随后统一写出核心产物、状态和独立校验。规则或人工裁决发生变化时完整重跑；`finalize` 只用于不改变核心数据的合同字段补全或复核。避免把整张原始表粘贴进模型上下文：优先查看 `review_required.json`、质量报告、目标记录及相应 change ID。正式产物优先于装饰性分析，适配 64 次模型请求、900 秒和单次 16384 tokens 的运行预算。
