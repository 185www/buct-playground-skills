---
name: design-aware-statistical-analysis
description: >-
  Analyze real research CSV/TSV, Excel, parquet or SQLite inputs when a task
  requires auditable data quality, descriptive or inferential statistics, effect
  sizes, confidence intervals, figures, reproducible code and cautious
  interpretation. Trigger for two-group, paired, multi-group, categorical or
  correlation questions whose design and observation unit can be established
  from the supplied materials. Do not trigger for experimental design,
  sample-size estimation, general manuscript writing, unsupported
  mixed/repeated-measures models or causal identification; return an honest
  needs_review/unsupported state for those instead of forcing a test.
---

# 设计驱动的统计分析与结果解读

目标：从实际工作单和原始数据出发，用随附脚本产出可复算的清洗记录、统计结果、效应量、置信区间、真实 PNG 和谨慎解释。数值只能由脚本计算；不得按 UCI 名称、文件标签或记忆中的案例预置答案。

## 先看这里（硬约束）

1. **先保存 partial**：任何阶段都保留已写入 `/app/output/result.json` 的 `partial`，再逐步增强；不要等全部完成才落盘。
2. **脚本单写数值**：统计量、状态和合同投影由脚本写入；Agent 只写设计决策、领域阈值、因果范围和限制，不手抄 $p$、效应量或 CI。
3. **设计先于方法**：观测单位、配对结构、分组方向或单位无法从材料确定时降为 `needs_review`，不按列名硬选检验。
4. **数据质量不静默**：缺失不当 0，合法极端值默认保留，整行去重必须有来源证据并比较全部原始字段。
5. **必要时保持 `needs_review`**：主要估计缺少可用 CI、family 失败或存在合同/设计缺口时不得声明 `complete`；Welch 多组总体效应当前没有经覆盖验证的区间，必须保持 `needs_review`，不得套用普通 ANOVA 非中心 F 区间。

最短路径：先执行 `inspect`，无需先写 plan 就能立即保存 partial：

```bash
S=/skills/weekly-skill
python3 "$S/scripts/stat_workflow.py" inspect \
  --input /input --work /app/work --output /app/output
```

退出码 0 且 `/app/output/result.json` 存在即表示 partial 已保存；它不等于分析完成。写好 plan 后按第 3 步使用单一 `analyze`。

## 1. 读取输入并保存 partial

做什么：先读 `/input/case.json`、`/input/task.md`、实际数据字典和字段约束；运行上一步 `inspect`。只读 `/app/work/next-actions.json` 与研究问题相关的 `/app/work/data-profile.json` 部分，不把整表预览展开到上下文。

读什么：`/app/output/result.json`、`/app/work/next-actions.json`、`/app/work/data-profile.json`。

通过条件：`inspect` 退出码 0；`result.json` 状态为 `partial`；来源 SHA-256、允许范围内的原始快照和质量概览已保存。

失败怎么办：对照第 7 节失败表；路径、输入缺失或格式问题直接保留真实错误，不伪造数据。

## 2. 建立设计决策表

做什么：复制 `/app/work/analysis-plan.template.json` 为 `/app/work/analysis-plan.json`，按 [`references/PLAN_SCHEMA.md`](references/PLAN_SCHEMA.md) 填写。`decision_table` 可省略，脚本随后只从各项 `analyses` 已登记字段确定性派生；省略不会补全缺失语义，需要保留额外设计依据时仍显式填写。

| 分析要素 | 必须确定的依据 |
|---|---|
| 问题与结果变量 | 工作单要求、字段语义、结局类型和单位 |
| 观测单位与设计 | 实验单位、ID、时间、重复测量、聚类、独立或配对证据 |
| 分组与方向 | 参照/比较水平、事件/非事件、配对前后；两组方向为 comparison−reference |
| 方法与假设 | 设计匹配、样本量、分布、方差、ties、线性和实际推断目标 |
| 效应量与区间 | 与原估计、单位、方向和方法绑定 |
| family | 哪些主要结局或两两比较共同控制错误率，Holm 或 BH |

通过条件：每项分析的问题、设计、观测单位、结果单位、分组顺序和方向都有材料依据；不支持的组合保留 `unsupported/needs_review` 及原因。方法适用边界见 [`references/METHODS.md`](references/METHODS.md)。

失败怎么办：缺少科学语义时不猜测。不得只凭列名把三组塞进两样本检验，不得给独立行编造 pair ID，不得把分类结局或聚类观测当独立连续样本。

## 3. 单一入口执行分析

做什么：按需准备 `narrative.json` 与 `contract-values.json`（第 5 节），然后一次调用：

```bash
python3 "$S/scripts/stat_workflow.py" analyze \
  --input /input --work /app/work --output /app/output \
  --plan /app/work/analysis-plan.json \
  --narrative /app/work/narrative.json \
  --contract-values /app/work/contract-values.json
```

没有相应可选文件时省略该参数。`analyze` 内部依次执行现有 `inspect/run/finalize/validate`，任一阶段的非零状态都会保留在汇总中；逐项 `run` 会立即保存 `analysis-results.json`、行级记录、异常记录、真实 PNG、SQL/参数、实际代码和版本，并持续投影 `result.json`。

读什么：终端紧凑摘要、`/app/output/result.json`、`contract-validation.json`；闭合合同下完整统计数组读 `analysis-results.json`。

通过条件：阶段汇总中的退出码符合预期；状态为 `complete` 或带明确原因的 `needs_review`；每个主要估计都有实际尺度和所需 CI。

失败怎么办：不要为“再检查”重复计算，也不要盲目在非空正式输出上重跑；按第 7 节定位，需要时新建 work/output 并用第 6 节分阶段命令诊断。

## 4. 方法选择边界

- 独立两组连续结局通常以 Welch 均值差为主；配对保留差值结构。Shapiro/Levene 是诊断，不是按 $p<0.05$ 自动跳转的开关。
- 至少三组使用普通或 Welch ANOVA（`auto` 在方差比 >4 时选 Welch；显式 `welch` 只用于独立两组）；明确秩推断目标时用 Kruskal–Wallis。两两检验统一 Holm，不能拆成多个未校正两样本检验；任一嵌套检验失败时整族不校正且父分析降级。Kruskal 的 Holm 只作用于 Mann–Whitney 秩检验；另列的 Welch 原尺度均值差 CI 与 Hedges g 是不同 estimand 的未校正辅助估计，不冒充秩检验反演区间。
- Welch ANOVA 的非加权 $\eta^2$ 只作描述性分解；当前没有通过覆盖验证的 Welch 总体效应 CI，以其为主要总体效应时保持 `needs_review`，不得用普通 ANOVA 非中心 F 区间冒充（见 [`references/METHODS.md`](references/METHODS.md) 第 6 节）。
- 分类独立分析的 `auto` 仅在实际登记表为 $2\times2$ 时使用 Fisher，同时报告风险差/Newcombe CI；其他合法 $R\times C$ 进入既有 $\chi^2$ 路线并检查期望数。稀疏表降级，不伪造精确 $R\times C$。显式 `fisher` 仍严格要求 $2\times2$。
- Pearson/Spearman 必须显式选择，不允许 `auto` 偷换 estimand；保留完整配对、散点图与方向。Pearson 另需 `predictor_unit`，使斜率机器单位与 outcome 单位绑定；小样本和大量 ties 保留限制。
- 主要估计应有实际尺度及所需 CI；缺失 CI 时降为 `needs_review`，不得 `complete`。标准化效应量不能替代原单位差值。区间不是个体范围，未检出不证明相等，显著不证明实际重要或因果。
- 跨结局 family 必须在 plan 中预先登记，成员唯一、属于主要分析、互不重叠且都有有限原始 $p$。脚本同时保存原始和校正 $p$；family 校验失败写入不可清除的 `workflow_errors`，不能悄悄缩小分母。多种合理敏感性分析不能竞争“最显著”。

## 5. 数据质量、解释与动态合同

1. 先报原始 $n$、有效 $n$、各组 $n$、缺失、非法数值、非有限值、重复和排除。`inclusion-records.csv` 必须能逐行解释纳入/排除。
2. 不把缺失当 0，不默认均值填补，不静默 complete-case。额外 missing token 只能由数据字典声明，并一致应用于连续、分类和 ID 字段。分类 `outcome_order` 必须覆盖所有纳入水平。
3. 完全重复行默认保留；只有材料支持“非独立导出副本”时才使用 `exact_row_keep_first` 和书面理由。整行指全部原始字段而非分析列子集；配对、重复或聚类设计禁止按整行贸然去重。
4. 合法极端值默认保留。IQR 标记不是删除依据；敏感性分析另列，不以最小 $p$ 选择主结果。
5. 单位不明、观测单位不明或独立假设与重复 unit ID 冲突时，状态必须降为 `needs_review`。

解释：统计数字由脚本单一写入。只在 `/app/work/narrative.json` 补充实际意义阈值、设计/因果范围和特定限制，不手抄 $p$、效应量或 CI；把未检出写成等效或把关联写成确定因果会触发降级/审计错误。若实际 `output_contract` 有任务特有的非计算字段，写入 `/app/work/contract-values.json`；`case_id`、状态、证据和计算统计等受保护字段在任意嵌套层级均不能覆盖。

动态合同：`finalize` 从**本次实际** `case.json.output_contract` 投影。顶层或嵌套对象声明 `additionalProperties: false` 时只保留 `properties` 声明的键，数组 `items` 也递归遵守；开放对象保留合法已有字段。闭合合同中 `required` 但未在 `properties` 声明的字段不会被强行塞入，而是以 `needs_review` 和诊断错误处理。拒绝与修复规则见 [`references/PLAN_SCHEMA.md`](references/PLAN_SCHEMA.md)。

SQLite 专用边界：只读实际数据库，明确表、字段、观测单位和数据字典单位。plan 使用 `table` 或单条 `SELECT/WITH` 与命名 `parameters`；脚本执行 URI `mode=ro`、`PRAGMA query_only=ON`、authorizer、单语句检查和有界读取。保留 `queries.sql` 与 `query-parameters.json`。查询失败、数据库损坏、空结果或结果被上限截断均不是科学“无效应”：空结果为 `empty_result`，截断为 `needs_review`。不要用字符串拼接值替代参数化查询；SQLite exact-row 去重只接受全表原始字段。

## 6. 分阶段诊断与回退

仅在需要逐阶段定位或回退时使用；保留原阶段退出码，不改变研究设计：

```bash
python3 "$S/scripts/stat_workflow.py" inspect \
  --input /input --work /app/work --output /app/output
python3 "$S/scripts/stat_workflow.py" run \
  --input /input --work /app/work --output /app/output \
  --plan /app/work/analysis-plan.json
python3 "$S/scripts/stat_workflow.py" finalize \
  --input /input --work /app/work --output /app/output \
  --narrative /app/work/narrative.json \
  --contract-values /app/work/contract-values.json
python3 "$S/scripts/stat_workflow.py" validate \
  --input /input --output /app/output
```

没有相应文件时省略该可选参数。`validate` 独立重读实际 `result.json`，递归检查合同必需路径、类型和额外键，并检查状态一致性、样本量守恒、估计方向、CI–SE–df 绑定、标准化效应方向、family 校正和正式文件存在性。闭合合同省略或裁剪统计数组时，数值审计读取完整 `analysis-results.json`；开放结果中的 `analyses` 被篡改时不会被 sidecar 工件掩盖。

## 7. 常见失败与处理

| 症状 | 原因 | 处理 |
|---|---|---|
| `inspect` 非 0 或找不到输入 | 路径/文件名不符、文件格式不受支持或输入缺失 | 核对 `/input` 实际文件与 `case.json`；修正后重跑，保留真实错误，不造数据 |
| 只有 `partial`，没有分析结果 | 只运行了 `inspect`，或 plan 缺失/未通过校验 | 按第 2 节完成 `analysis-plan.json` 后执行 `analyze`；不手写统计结果 |
| 主要估计缺 CI、状态为 `needs_review` | CI 不可用（如多组 Welch 总体效应）或样本/零方差退化 | 保留原因、描述统计和两两原尺度 CI；不得用普通 ANOVA 区间或占位数字改成 `complete` |
| 合同 required/type/additionalProperties 失败 | 动态合同字段不符，或闭合合同缺必需属性 | 读 `contract-validation.json`；修正 `contract-values.json` 中非计算字段，不向闭合结果加诊断键 |
| family 或两两校正失败 | 成员不存在/不唯一/非主要/原始 $p$ 不可用，或嵌套检验失败 | 整族不校正并降级；按 plan 修正成员，不以较小分母或伪造调整值继续 |
| SQLite 空结果、截断或只读失败 | 查询无行、超过 `max_rows`、写操作或数据库损坏 | 空结果记 `empty_result`；截断/读取失败为 `needs_review`；不把失败写成无效应 |
| 可选依赖缺失（xlrd/parquet/Matplotlib） | 运行环境未安装对应包 | 记录实际错误；数值可保留，但相关读取/图形项降级；不换成错误近似 |
| `validate` 报错 | 输出被手改、状态矛盾、CI/方向/效应符号/family 不一致 | 用脚本结果重新生成对应产物；不手改 `result.json` 绕过审计 |
| `analyze` 中途非零 | 某一阶段失败（输入、plan、合同或审计） | 读阶段汇总和 stderr，用第 6 节分阶段命令重跑诊断；保留已保存的 partial |

## 8. 收尾检查清单

- [ ] `/app/output/result.json` 存在，含 `case_id`、状态、来源、不确定性和变更记录；闭合合同只含声明键。
- [ ] `inspect → run → finalize → validate` 或 `analyze` 各阶段退出码已记录，`validate` 返回 `valid=true`。
- [ ] 原始/有效/排除行守恒；缺失、非法数值、非有限值、重复和极端值逐项解释，`inclusion-records.csv` 可逐行核对。
- [ ] 每个主要分析有实际尺度估计、95% CI、样本量、单位与方向；缺失 CI 或 Welch 多组总体效应未被伪装为 `complete`。
- [ ] 检验方法与设计、观测单位、分布诊断匹配；两两与跨结局 family 校正已登记并实际持久化。
- [ ] 解释区分统计证据、效应大小、精度、实际意义和因果范围，无“证明有效”“不显著证明相等”等表述。
- [ ] `report.md`、真实 PNG、`analysis-results.json`、`contract-validation.json`、plan、实际代码、环境版本、复现命令和来源哈希齐备。
- [ ] SQLite 案例保留参数化 `queries.sql`、`query-parameters.json` 与只读执行证据。
- [ ] 检查通过只表示已实施规则通过，不等于统计设计或科学结论正确；不确定处保留 `needs_review`。

## 9. 不要做

- 不要手抄或手改脚本计算的 $p$、效应量、CI、状态或合同投影，也不要绕过单一入口临时覆盖结果。
- 不要把缺失当 0、删除合法极端值，或没有来源证据就按分析列子集整行去重。
- 不要把三组以上数据塞进两样本检验、给独立行编造 pair ID，或按最小 $p$ 反复更换检验方法。
- 不要为追求 `complete` 把普通 ANOVA 非中心 F 区间套到 Welch 多组，或伪造/占位 CI 与调整 $p$。
- 不要在非空正式输出目录盲目重跑覆盖；需要新运行时新建 work/output，不伪造安装状态、数据或平台证据。

## 10. 最小示例与复现

[`examples/EXAMPLE.md`](examples/EXAMPLE.md) 给出明确标注的**合成输入、命令和一次本地实测示意输出**，不是正式答案。正式运行保留输入快照/哈希、plan、行级映射、代码、SQL、环境版本、seed 和图形，使他人可从原始输入复算；在输出目录用 `bash reproduce.sh [输入目录]` 复跑。CLI 完整参数以 `python3 "$S/scripts/stat_workflow.py" --help` 和各子命令 `--help` 为准。

依赖与降级：Python 3.10+、NumPy、pandas、SciPy 是必需依赖；Matplotlib、openpyxl、xlrd、parquet 引擎分别用于图形和对应格式。statsmodels 不是运行依赖，缺失可选依赖时记录实际错误，不以错误近似替代。预算按 64 请求、900 秒和单次 16384 tokens 使用紧凑索引；优先保证正式数值、解释和 `result.json`。若案例另需可编辑 Office/slide/diagram，使用真实可用工具生成到 `/app/output` 并保存真实渲染 PDF/PNG 预览，不能仅改扩展名。
