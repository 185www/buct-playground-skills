# analysis-plan.json 与动态合同

## 1. 单一入口与回退

显式计划及可选上下文文件准备好后，一次执行：

```bash
python3 "$S/scripts/stat_workflow.py" analyze \
  --input /input --work /app/work --output /app/output \
  --plan /app/work/analysis-plan.json \
  --narrative /app/work/narrative.json \
  --contract-values /app/work/contract-values.json
```

无可选文件时省略相应参数。`analyze` 只编排现有 `inspect/run/finalize/validate`，保留各阶段失败状态，不代替 Agent 形成研究设计。原四个子命令仍可用于诊断和回退。

## 2. 顶层结构

```json
{
  "seed": 20250308,
  "max_rows": 10000,
  "decision_table": [],
  "analyses": [],
  "families": []
}
```

- `seed`：所有 bootstrap 和图形抽样的默认随机种子。
- `max_rows`：SQLite 有界读取，1–100000；达到上限后若仍有行，结果为 `needs_review`，不能静默分析截断样本。
- `decision_table`：可选的审阅设计清单，不触发计算。缺省时仅从 `analyses` 已登记字段确定性派生；`question/design/observation_unit/outcome_type` 等缺失语义保留为 `null` 并按既有规则失败或降级，不自动猜测独立单位、配对关系、研究问题或因果设计。显式提供时原样保留。派生表写入开放结果的 `decision_table` 和运行状态；输出中的 `analysis-plan.json` 仍是原始计划快照，不回填派生字段。
- `analyses`：唯一数值计算入口，`analysis_id` 必须非空且唯一。
- `families`：跨主要结局的 Holm/BH 校正定义。

## 3. 每个 analysis 的字段

| 字段 | 必需性 | 含义 |
|---|---|---|
| `analysis_id` | 必需 | 稳定 ID，用于结果、行级记录、图形和 family |
| `dataset` | 必需 | 相对 `/input` 的真实 CSV/TSV/XLS(X)/parquet/SQLite 路径；拒绝逃逸路径 |
| `question` | 推断必需 | 工作单中的分析问题，不是根据列名生成的问题；缺失为 `needs_review` |
| `design` | 必需 | `independent`、`paired`、`one_sample`、`correlation`、`descriptive`；不支持的设计也应如实登记 |
| `method` | 必需 | `auto`、`welch`（仅独立两组）、`paired_t`、`one_sample_t`、`anova`、`kruskal`、`mann_whitney`、`wilcoxon`、`fisher`、`chi_square`、`pearson`、`spearman`、`descriptive`；三组及以上不能用显式 `welch`，由 `auto` 在方差比 >4 或零方差无法加权时选择 Welch ANOVA |
| `outcome` | 通常必需 | 结果变量列名 |
| `outcome_type` | 通常必需 | `continuous`、`binary`、`categorical` |
| `observation_unit` | 推断必需 | 数据字典支持的实验/观测单位；缺失会触发 `needs_review` |
| `outcome_unit` | 连续推断必需 | 原尺度单位；缺失不会停止数值计算，但状态为 `needs_review` |
| `group`、`group_order` | 组间分析必需 | 分组字段与显式水平顺序；两组时顺序为 reference、comparison，多组两两方向为后项−前项 |
| `pair_id` | 配对必需 | 配对实验单位 ID；不能用行号伪造配对 |
| `unit_id` | 有则填写 | 用于发现独立假设下重复观测单位；与 `pair_id` 角色不同 |
| `predictor` | 相关必需 | $x$ 列；`outcome` 为 $y$ 列；相关必须显式选 `pearson` 或 `spearman` |
| `predictor_unit` | Pearson 必需 | $x$ 的原尺度单位，与 `outcome_unit` 组成机器可读斜率单位，如 `MPa/day` |
| `outcome_order` | Fisher 必需 | 二分类顺序为非事件、事件；必须覆盖所有纳入水平，未登记水平不会被静默省略 |
| `alternative` | 可选 | `two-sided`（默认）、`greater`、`less`，必须与研究问题预先一致 |
| `alpha` | 可选 | 默认 0.05；区间和检验共用 |
| `null_value` | 单样本可选 | 默认 0 |
| `role` | 可选 | `primary` 或 `sensitivity`；不能按最小 $p$ 改角色 |
| `duplicate_policy` | 可选 | 默认 `retain`；`exact_row_keep_first` 需另行证据，且只比较全部原始字段，不使用 group/outcome 子集冒充整行 |
| `duplicate_justification` | 去重必需 | 材料中支持“非独立导出副本”的规则依据 |
| `missing_tokens` | 可选 | 数据字典明确声明的额外缺失标记列表，不默认把 `?` 或 0 当缺失 |
| `bootstrap` | 可选 | 默认 500；仅影响明确标注的 bootstrap CI |
| `seed` | 可选 | 覆盖该分析的种子 |

Excel 可用 `sheet` 指定工作表。SQLite 二选一：

- `table`：真实表/视图名，可选 `columns` 列表；脚本引用标识符。只有不指定列的全表读取可考虑 exact-row 去重；列投影禁止冒充完整原始记录。
- `sql`：单条 `SELECT`/`WITH`，`parameters` 使用 SQLite 命名参数，例如 `{"cutoff": 10}`。禁止堆叠语句和写操作。

SQL 示例：

```json
{
  "analysis_id": "strength_welch",
  "dataset": "research.sqlite",
  "sql": "SELECT arm AS \"group\", strength_mpa FROM measurements WHERE visit = :visit",
  "parameters": {"visit": 1},
  "question": "visit 1 的组间平均强度差",
  "design": "independent",
  "observation_unit": "独立试件",
  "outcome": "strength_mpa",
  "outcome_type": "continuous",
  "outcome_unit": "MPa",
  "group": "group",
  "group_order": ["control", "treatment"],
  "method": "welch",
  "alternative": "two-sided",
  "alpha": 0.05,
  "duplicate_policy": "retain"
}
```

## 4. 多重比较 family

```json
{
  "families": [
    {"id": "primary_strength_outcomes", "method": "holm", "members": ["strength_7d", "strength_28d"]},
    {"id": "secondary_fdr", "method": "bh", "members": ["secondary_a", "secondary_b"]}
  ]
}
```

family 应先由工作单中的主要问题/结局界定，成员必须存在、唯一、属于主要分析且不能重叠进入多个顶层 family。方法只允许 `holm` 或 `bh`。所有成员都必须有有限原始 $p$ 值；校验失败时不以较少成员作分母，并将 `workflow_errors` 保留到最终状态。多组两两比较由脚本自动建立对应 family，不应再与主要结局 family 混为一个分母。应用跨结局调整后，复现信息保存沿用当前状态，避免较早 `result-state` 覆盖调整；审计按输出计划中的 family 逐项检查调整值与记录是否实际持久化。

## 5. narrative.json 与 contract-values.json

`narrative.json` 用于补充上下文，不能覆盖数值：

```json
{
  "case_summary": "依据实际任务概括分析范围和状态。",
  "analyses": {
    "strength_welch": {
      "practical_interpretation": "结合材料给出的工程阈值解释；未给阈值则明确未评价。",
      "causal_scope": "说明随机分配、观察性分组及其他设计证据。",
      "limitations": ["特定数据或设计限制"]
    }
  }
}
```

实际 `case.json.output_contract` 支持 JSON Schema 风格 `properties/required/type/items/additionalProperties/default/$use`、字段到说明的映射及字段名列表。标准字段自动从计算状态投影。任务特有且无法由标准字段映射的非数值内容，可写入 `contract-values.json`；`case_id/status/sources/uncertainty/change_records/analyses/results/data_quality`、`analysis_results` 及合同诊断等所有计算字段和别名受保护，补丁、`const` 或 `$use` 均不能覆盖。required/type/additionalProperties 在 finalize 状态判定前递归校验，错误不通过类型转换掩盖。

动态字段保持原名称和嵌套结构。对象声明 `additionalProperties: false` 时只投影其 `properties` 允许键；数组 `items` 中的对象同样递归投影。开放对象保留合法已有字段。闭合对象中仅列入 `required`、但未在 `properties` 声明的字段不会被强行加入；这种不可同时满足的合同会产生必需字段错误并使状态为 `needs_review`。开放合同中，required 字段即使未同时列入 `properties`，也会投影并检查。

未解析字段和校验错误记录于 `contract-validation.json`；若合同为开放或显式允许，也分别投影到 `contract_missing_fields` 与 `contract_validation_errors`。不得以 0、空泛“正常”或虚构结果填满后声明 `complete`，也不能通过从闭合 `result.json` 删除诊断键来隐藏错误。

## 6. 正式输出

- `result.json`：动态合同字段；开放合同另保留 `case_id/status/sources/uncertainty/change_records` 等标准字段，闭合合同不增加未声明键。多组 Welch ANOVA 的总体效应 CI 当前不提供，其分析保持 `needs_review`；不要为使其 `complete` 而改写状态或填入普通 ANOVA 区间（依据见 [`METHODS.md`](METHODS.md) 第 6 节）。
- `contract-validation.json`：独立的必需字段、类型、额外键和最终状态诊断，即使闭合合同不允许诊断键也可审查。
- `analysis-results.json`（完成 `run` 后）、`report.md`、`quality-report.json`。
- `inclusion-records.csv`、`outlier-records.csv`（有记录时）。
- 每分析一个真实 PNG（数据足够且 Matplotlib 可用）。
- `source-snapshot/`（单源不超过 25 MiB 且非符号链接）、来源 SHA-256。
- `analysis-plan.json`、实际脚本、`environment.json`、`reproduce.sh`；finalize 使用的 `narrative.json`/`contract-values.json` 也复制到输出并写入复现命令。在输出目录用 `bash reproduce.sh [input目录]` 执行，无需可执行位。
- SQLite 案例另有 `queries.sql`、`query-parameters.json`。

若任务另需可编辑 Office/slide/diagram，应使用环境实际可用工具在 `/app/output` 生成，并同时渲染真实 PDF/PNG 预览；本统计脚本不会伪造这些格式。
