---
name: design-aware-statistical-analysis
description: >-
  Analyze real research CSV/TSV, Excel, parquet or SQLite inputs when a task requires auditable data quality, descriptive or inferential statistics, effect sizes, confidence intervals, figures, reproducible code and cautious interpretation. Trigger for two-group, paired, multi-group, categorical or correlation questions whose design and observation unit can be established from the supplied materials. Do not trigger for experimental design, sample-size estimation, general manuscript writing, or unsupported mixed/repeated-measures models; return an honest needs_review/unsupported state for those instead of forcing a test.
---

# 设计驱动的统计分析与结果解读

目标是从**实际工作单和数据**得到可复算的分析，不是输出若干 $p$ 值。数值只能由随附脚本计算；不得按 UCI 名称、文件标签或记忆中的案例预置答案。

## 1. 输入发现与尽早保存

运行时安装目录通常为 `/skills/weekly-skill`：

```bash
S=/skills/weekly-skill
python3 "$S/scripts/stat_workflow.py" inspect \
  --input /input --work /app/work --output /app/output
```

先读 `/input/case.json`、`/input/task.md`、实际数据字典和字段约束，再读 `/app/work/next-actions.json` 及与研究问题有关的 `/app/work/data-profile.json` 部分。不要把所有预览或大表展开到上下文。

`inspect` 会发现 CSV/TSV、Excel、parquet、SQLite 和文档，保存来源 SHA-256、允许范围内的原始快照、质量概览以及合同完整的 `partial` 正式输出。它不是完成分析；核心统计结果应在 `run` 的每一项结束后立即写入 `/app/output`。

## 2. 建立设计决策表

复制 `/app/work/analysis-plan.template.json` 为 `/app/work/analysis-plan.json`，按 `references/PLAN_SCHEMA.md` 替换模板。每项写清：

| 分析要素 | 必须确定的依据 |
|---|---|
| 问题与结果变量 | 工作单要求、字段语义、结局类型和单位 |
| 观测单位与设计 | 实验单位、ID、时间、重复测量、聚类、独立或配对证据 |
| 分组与方向 | 参照/比较水平、事件/非事件、配对前后；两组方向为 comparison−reference |
| 方法与假设 | 设计匹配、样本量、分布、方差、ties、线性和实际推断目标 |
| 效应量与区间 | 与原估计、单位、方向和方法绑定 |
| family | 哪些主要结局或两两比较共同控制错误率，Holm 或 BH |

不得只凭列名把三组塞进两样本检验，不得给独立行编造 pair ID，不得把分类结局或聚类观测当独立连续样本。未支持的多时间点重复、混合模型、聚类/层级、配对分类、ANCOVA、生存和等效性设计应保留 `unsupported/needs_review` 及原因。能力矩阵和公式见 `references/METHODS.md`。

## 3. 数据质量规则

1. 先报原始 $n$、有效 $n$、各组 $n$、缺失、非法数值、非有限值、重复和排除。`inclusion-records.csv` 必须能逐行解释纳入/排除。
2. 不把缺失当 0，不默认均值填补，不静默 complete-case。额外 missing token 只能由数据字典声明，并一致应用于连续、分类和 ID 字段。分类 `outcome_order` 必须覆盖所有纳入水平。
3. 完全重复行默认保留；只有材料支持“非独立导出副本”时才使用 `exact_row_keep_first` 和书面理由。整行指全部原始字段而非分析列子集；配对、重复或聚类设计禁止按整行贸然去重。
4. 合法极端值默认保留。IQR 标记不是删除依据；敏感性分析另列，不以最小 $p$ 选择主结果。
5. 单位不明、观测单位不明或独立假设与重复 unit ID 冲突时，状态必须降为 `needs_review`。

## 4. 执行正常分析路径

```bash
python3 "$S/scripts/stat_workflow.py" run \
  --input /input --work /app/work --output /app/output \
  --plan /app/work/analysis-plan.json
```

`run` 逐项保存 `analysis-results.json`、行级记录、异常记录、真实 PNG、SQL/参数、实际代码和版本，并持续投影 `result.json`。先读取终端的紧凑摘要和正式结果，不要为了“再检查”重复计算。

统计选择遵循以下边界：

- 独立两组连续结局通常以 Welch 均值差为主；配对保留差值结构。Shapiro/Levene 是诊断，不是按 $p<0.05$ 自动跳转的开关。
- 至少三组使用普通或 Welch ANOVA；明确秩推断目标时用 Kruskal–Wallis。两两比较统一 Holm，不能拆成多个未校正两样本检验；任一嵌套检验失败时整族不校正且父分析降级。
- 二分类独立两组使用 Fisher 框架，同时报告风险差/Newcombe CI；分类 $R\times C$ 使用 $\chi^2$ 时检查期望数。
- Pearson/Spearman 必须显式选择，不允许 `auto` 偷换 estimand；保留完整配对、散点图与方向。Pearson 另需 `predictor_unit`，使斜率机器单位与 outcome 单位绑定；小样本和大量 ties 保留限制。
- 主要估计应有实际尺度及所需 CI；缺失 CI 时降为 `needs_review`，不得 `complete`。标准化效应量不能替代原单位差值。区间不是个体范围，未检出不证明相等，显著不证明实际重要或因果。

跨结局 family 必须在 plan 中预先登记，成员唯一、属于主要分析、互不重叠且都有有限原始 $p$。脚本同时保存原始和校正 $p$；family 校验失败写入不可清除的 `workflow_errors`，不能悄悄缩小分母。多种合理敏感性分析不能竞争“最显著”。

## 5. SQLite 专用边界

只读实际数据库，明确表、字段、观测单位和数据字典单位。plan 使用 `table` 或单条 `SELECT/WITH` 与命名 `parameters`；脚本还执行 URI `mode=ro`、`PRAGMA query_only=ON`、authorizer、单语句检查和有界读取。

保留生成的 `queries.sql` 与 `query-parameters.json`。查询失败、数据库损坏、空结果或结果被上限截断均不是科学“无效应”；空结果为 `empty_result`，截断为 `needs_review`。不要用字符串拼接值替代参数化查询。SQLite exact-row 去重只接受全表原始字段，SELECT/列投影必须保留记录或改用有证据的全行提取。

## 6. 解释、动态合同与最终审计

统计数字由脚本单一写入。Agent 只在 `/app/work/narrative.json` 补充实际意义阈值、设计/因果范围和特定限制，不手抄 $p$、效应量或 CI。若实际 `output_contract` 有任务特有的非计算字段，写入 `/app/work/contract-values.json`；受保护的计算字段不能覆盖。

```bash
python3 "$S/scripts/stat_workflow.py" finalize \
  --input /input --work /app/work --output /app/output \
  --narrative /app/work/narrative.json \
  --contract-values /app/work/contract-values.json
python3 "$S/scripts/stat_workflow.py" validate \
  --input /input --output /app/output
```

没有相应文件时省略该可选参数。`finalize` 从**本次实际** `case.json.output_contract` 投影动态字段。顶层或嵌套对象声明 `additionalProperties: false` 时，该对象只保留 `properties` 中声明的键，数组的 `items` 也递归遵守同一规则；开放对象保留合法已有字段。闭合合同中，`required` 但未在 `properties` 声明的字段不会被强行塞入，而是以 `needs_review` 和诊断错误处理。开放合同仍保留 `case_id`、`status`、`sources`、`uncertainty`、`change_records` 等标准字段；完成 `run` 后，完整统计数组保存在 `analysis-results.json`，合同诊断保存在 `contract-validation.json`，不依赖向闭合 `result.json` 添加额外键。所有计算字段及别名受保护，不能由补丁、`const` 或 `$use` 改写。只有全部计划项成功、主要 CI 可用、family 无失败且合同 required/type/additionalProperties 均通过时才为 `complete`；未算、失败或无法解释不得用占位数字包装。

`validate` 独立重读实际 `result.json`，递归检查合同必需路径、类型和额外键，并检查状态一致性、样本量守恒、估计方向、CI–SE–df 绑定、标准化效应方向、family 校正和正式文件存在性。闭合合同省略或裁剪统计数组时，数值审计读取完整 `analysis-results.json`；开放结果中的 `analyses` 被篡改时不会被 sidecar 工件掩盖。通过只表示已实施规则通过，不替代统计设计复核。

## 7. 失败处理与预算

- 单项失败不会阻止其他已登记分析；先保留 `failed/unsupported/needs_review` 的真实原因，再修复可复现的输入或 plan 错误。
- 空表、全缺失、单组、样本过少、零方差、常数列、极端值、非法无穷、空查询和损坏数据库均有明确状态，不伪造成功。
- Python 3.10+、NumPy、pandas、SciPy 是必需依赖；Matplotlib、openpyxl、xlrd、parquet 引擎分别用于图形和对应格式。statsmodels 不是运行依赖。缺失可选依赖时记录实际错误，不以错误近似替代。
- 按 64 请求、900 秒和单次 16384 tokens 使用紧凑索引；优先保证正式数值、解释和 `result.json`，不做无证据的方法扩张。
- 若案例另需可编辑 Office/slide/diagram，使用真实可用工具生成到 `/app/output`，并同时保存实际渲染 PDF/PNG 预览；不能仅改扩展名。

## 8. 最小示例与复现

`examples/EXAMPLE.md` 给出**明确标注的合成输入、命令和一次本地实测示意输出**，不是正式答案。正式运行保留输入快照/哈希、plan、行级映射、代码、SQL、环境版本、seed 和图形，使他人可从原始输入复算。CLI 的完整参数以 `python3 "$S/scripts/stat_workflow.py" --help` 和各子命令 `--help` 为准。
