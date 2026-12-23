# 统计方法与适用边界

## 1. 设计先于计算

正式分析由实际 `case.json`、`task.md`、数据字典和字段约束决定。UCI 数据集名称、列名和文件后缀不能替代研究设计。Agent 必须先确定 decision table 的科学内容：分析问题、结果变量、观测单位、设计、分组/配对结构、对照方向、方法、效应量、区间及多重比较 family。可显式填写 `decision_table`，也可由 `analyze` 仅从 `analyses` 的已登记字段确定性派生；缺省派生不会猜测缺失语义，也不会回填原始 plan 工件。脚本执行显式 plan，不搜索“最显著”的方法。

| 问题与设计 | 可用方法 | 主要估计与区间 | 效应量与区间 | 限制 |
|---|---|---|---|---|
| 单组连续结局，与固定值比较 | `one_sample_t` | 均值−零值，Student t CI | 单样本 Cohen d，正态近似 CI | 零方差或 $n<2$ 为 `needs_review` |
| 独立两组连续结局 | `auto`/`welch`；`mann_whitney` 为明确注册的秩分析 | Welch 均值差及 Welch–Satterthwaite CI；秩分析另给 HL 位移 | Hedges g 及正态近似 CI；秩双列相关及分层 bootstrap CI | Welch 是常规主框架；不因 Shapiro 或 Levene 的单个 $p$ 值机械切换 |
| 独立至少三组连续结局 | `auto`、`anova`、`kruskal`（显式 `welch` 仅用于独立两组；`auto` 在方差比 >4 时选择 Welch ANOVA） | 各组描述与 Welch 两两均值差 CI；Kruskal 另列秩对比 | 普通 ANOVA 的 $\eta^2$（非中心 F CI）和 $\omega^2$；Kruskal 的 $\epsilon^2$（bootstrap CI）、两两 Hedges g 与秩效应 | 两两检验使用 Holm；两两 CI 明确标为未校正区间。Kruskal 的 Holm 仅属 Mann–Whitney 秩检验，均值尺度区间是另一 estimand。Welch ANOVA 的 $\eta^2$ 仅作非加权描述分解，未验证的总体 CI 不可用并使主分析降为 `needs_review` |
| 配对两组连续结局 | `paired_t`；`wilcoxon` | 配对差均值及 t CI；配对差中位数及配对行 bootstrap CI | Cohen $d_z$；匹配秩双列相关及 bootstrap CI | 必须有 `pair_id` 和每个 ID 的两个条件；不完整/重复对排除并列明 |
| 独立两组二分类结局 | `fisher` | 风险差及 Newcombe hybrid-score CI；各组风险 Wilson CI | 风险比；事件 odds ratio 及 Woolf CI | 方向为比较组−参照组、比较组/参照组；零格不静默加 0.5 |
| 独立多行多列分类结局 | `chi_square` | 各类别计数/比例 | Cramer's V 及行条件多项 bootstrap CI | 最小期望数 <1 或超过 20% 期望数 <5 时为 `needs_review`，不冒充精确 $R\times C$ 检验 |
| 独立观测的两个连续变量 | 显式 `pearson` 或 `spearman` | Pearson $r$ 及 Fisher z CI；另给 $y$ 对 $x$ 的斜率与 t CI | Spearman $\rho$ 及配对行 bootstrap CI | 必须检查散点图、线性和 ties；Pearson 需 `predictor_unit` 绑定斜率单位；相关不是因果，不允许 `auto` 替换 estimand |
| 仅描述 | `descriptive` | 原始/有效 $n$、均值、SD、SE、中位数、分位数、极值、偏度；分类计数/比例 | 不适用 | 不生成无依据的推断 $p$ 值 |
| 多时间点重复测量、聚类/层级、配对分类、ANCOVA、一般回归、生存、多变量、等效性检验 | 不计算，返回 `unsupported` 或 `needs_review` | 保留描述与原因 | 不以不匹配效应量代替 | 需相应模型、设计和人工确认 |

声明了 `unit_id` 时，独立设计、单样本推断或普通相关中同一单位重复出现会触发 `needs_review`；已声明但缺失的 unit ID 也会记录为无法完整核查独立性。没有 ID 不等于自动证明独立；`observation_unit` 和设计依据仍需来自材料。

`design × method` 在执行前检查。单样本设计不会改用 Welch，相关设计不会把其他方法静默换成 Spearman，独立组间设计不会静默改成单样本检验。不兼容组合是明确的 plan 错误。

## 2. 数值口径

### 2.1 Welch 与配对分析

独立两组方向固定为第二组（comparison）减第一组（reference）。设组均值、样本方差和样本量为 $\bar x_i,s_i^2,n_i$：

$$
\hat\Delta=\bar x_2-\bar x_1,\qquad SE=\sqrt{s_1^2/n_1+s_2^2/n_2}
$$

自由度使用 Welch–Satterthwaite 公式，区间和检验共用同一估计、SE、方向与 $\alpha$。Hedges g 使用合并 SD 和精确 gamma 小样本校正 $J$；其 CI 明确标记为正态近似，原尺度均值差 CI 是单位解释的主区间。总 SE 为零或自由度未定义时不填 $p=0$ 或 $p=1$。

配对分析只在一个 `pair_id` 同时具有两个已注册条件且各一行时计算差值。Cohen $d_z=\bar d/s_d$ 不使用独立两组的合并 SD。配对 Wilcoxon 的零差按 `wilcox` 规则处理，另报零差数量。

### 2.2 多组与多重比较

普通单因素 ANOVA 报告平方和分解、F、自由度、$\eta^2$ 和 $\omega^2$；$\eta^2$ CI 由非中心 F 参数反演并标记方法。Welch ANOVA 使用组方差倒数权重及修正分母自由度；其总体效应区间当前不提供，分布与假设详见第 6 节。`auto` 在至少三组时依据预设的方差比规则选择 Welch 或普通 ANOVA；正态性和 Brown–Forsythe/Levene 诊断单独报告，不以其 $p<0.05$ 作为唯一切换条件。

Kruskal–Wallis 和 Mann–Whitney 的 bootstrap 只重抽样观测，不重抽样检验选择。所有多组两两 $p$ 值在同一个预先界定的 family 内使用 Holm；任一嵌套检验失败或原始 $p$ 不可用时，整族不校正、父分析降为 `needs_review`，不以较小分母继续。Kruskal 的两两 Mann–Whitney/Holm 属秩或随机排序对比，不默认解释为均值或中位数差检验；同方向另交付的 Welch 均值差 CI 与 pooled-SD Hedges g 是原尺度辅助估计，区间为未校正区间，不与秩 $p$ 强行要求跨零一致。跨主要结局的 family 在 plan 的 `families` 中显式列出，可选 Holm 或 BH。原始 $p$、校正 $p$、family、方法和 $m$ 同时保存。复现信息保存必须沿用已经应用 family 的内存状态，不能从较早磁盘快照覆盖调整结果；`validate` 还以已保存 plan 为独立登记来源，检查每个成员的校正 $p$ 和 `multiplicity` 记录。事后区间标为未校正估计区间，不声称与 Holm 同时覆盖等价。

### 2.3 分类与相关

二分类表固定为“参照/比较 × 非事件/事件”。风险差 CI 为 Newcombe 的 Wilson 分数组合，非 Wald 区间。Fisher $p$ 为条件精确推断；样本 OR 和 Woolf CI 标为非条件估计，不与精确条件 OR 混称。任何零格都保留说明，风险差和 Fisher 检验仍按原表计算。

Pearson $r$ 使用 Fisher z 区间；斜率只描述线性关联。Spearman 的 $p$ 值保留 SciPy 渐近口径与 ties 限制，CI 使用配对行 bootstrap。所有 bootstrap 使用固定 seed，并保存实际有效重抽样次数。

## 3. 数据质量与行级追踪

- `raw_rows`、`included_rows`、`excluded_rows` 必须守恒，另列各组有效 $n$、非法数值、非有限值和排除原因。
- 不把空字符串、NA 或非法字符串当 0；额外 missing token 只能由数据字典在 plan 中声明，并一致应用于连续、分类和 ID 字段。分析级 complete-case 是明示的观测值分析，不是静默全表删行。分类 `outcome_order` 必须覆盖纳入水平，列联表总数和组边际与纳入记录强制核对。
- 完全重复行默认保留，因为相同测量可以来自不同实验单位或重复测量。只有材料证明是非独立导出副本时，才可使用 `exact_row_keep_first` 并填写 `duplicate_justification`；这里的“整行”指全部原始字段（仅排除合成行号），不是 group/outcome 子集。配对/重复/聚类设计禁止该规则。
- IQR 异常记录只标记，不自动排除。敏感性分析须另列、保持主分析口径，不选择最小 $p$ 作为主结论。
- `inf/-inf`、非法数值和缺失分别记录；零方差、常数列、单组、样本不足和空表不会包装成成功推断。数值分组/分类标签中的整数浮点值统一规范为 `"1"` 形式，普通 NA 不会把有效组改成未登记的 `"1.0"`。
- SQLite 的 exact-row 去重仅允许 `SELECT *` 等价的全表读取；任意 SELECT 或列投影不包含全部原始字段，必须保留记录或使用有来源证据的全行提取。

## 4. 状态与解释

单项状态为 `success`、`needs_review`、`unsupported`、`empty_result` 或 `failed`。`inspect` 和 `run` 阶段顶层为 `partial`；只有 `finalize` 后，全部计划项及嵌套两两推断成功、主要估计具有所需 CI、family 无失败且动态合同类型/required 均已通过时才可为 `complete`。存在单位不明、重复单位、截断查询、CI 不可用、合同缺项/类型错误或失败时为 `needs_review`；全失败为 `failed`。family 成员必须唯一、属于已注册主要分析且具有有限原始 $p$ 值，校验和调整是原子操作；失败写入不可被 finalize 清除的 `workflow_errors`。

自动解释区分统计证据、估计大小、精度、实际意义和因果范围。未检出不写成证明相等，$p<0.05$ 不写成证明有效，参数 CI 不写成个体范围。Agent 的 `narrative.json` 只补充领域阈值、设计证据和限制，不手抄脚本拥有的统计数字。

## 5. 依赖与降级

必需：Python 3.10+、NumPy、pandas、SciPy。Matplotlib 用于真实 PNG 图形；openpyxl 用于 `.xlsx`；xlrd 用于旧 `.xls`；parquet 引擎用于 `.parquet`。SQLite 使用 Python 标准库。statsmodels 不是运行依赖，只在开发测试中作独立 oracle。

可选读取依赖缺失时，该输入/分析标记失败并保留原因，不换成错误近似。Matplotlib 不可用时保留数值结果，但图形失败使相关成功项降为 `needs_review`。不把包未安装、数据库损坏或空查询写成科学“无效应”。

## 6. Welch 多组总体效应区间：当前不提供

Welch ANOVA 报告 Welch $F$、$\mathrm{df}_1$、$\mathrm{df}_2$ 与 $p$。非加权描述性 $\eta^2=SSB/(SSB+SSW)$ 仅作分解，不是 Welch 模型的非中心参数；普通 ANOVA 的非中心 F 反演区间依赖独立同分布、等方差正态模型，不能复用到 Welch。以其为主要总体效应时必须保持 `needs_review`。

R3 重新做了独立覆盖模拟（脚本在测试目录 `p3-tests/welch_ci_coverage.py`，不随 Skill 交付；每场景 600 次重复、$\alpha=0.05$、seed `20261223`），预定保留标准为每个主要场景覆盖率 0.90–0.98 且交付率至少 0.99。结果：

- R2 的百分位 bootstrap（未加权固定比例混合 $\eta^2$）在 5 个主要场景覆盖率 0.685–0.897，均未通过（R2 早前 400 次重复结果为 0.60–0.85，方向一致）。
- 偏差校正百分位/BCa、解析 delta 与 logit 区间等候选在重尾 $t_3$ 小样本（$n=12$/组）只有约 0.76–0.80（不平衡 $t_3$ 部分候选到 0.92），且至少一个主要场景低于 0.90。
- 以 Welch 非中心参数定义的设计相关 $\eta^2_W=\lambda/(\lambda+N)$ 并用非中心 F 反演，在平衡/不平衡正态主要场景覆盖率 0.950–0.962、配对 0.960、不平衡 $t_3$ 0.947，但在平衡重尾 $t_3$ 场景为 0.828，低于预定下限；且它属于不同 estimand，不能贴到描述性 $\eta^2$ 上。

因此当前版本不输出 Welch 多组总体效应 CI，不把 `needs_review` 改成 `complete`；报告时以各组描述、Welch $F$/$\mathrm{df}$/$p$ 和两两原尺度均值差未校正 CI 为主，并明确这些两两区间不是总体效应区间。该有限模拟只覆盖上述场景，不证明普遍覆盖率。若将来数据有独立证据支持正态/温和异方差并接受设计相关 $\eta^2_W$，需重新运行覆盖模拟后再实现，不得用未验证区间声称覆盖。
