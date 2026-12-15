# 设计驱动的统计分析与结果解读

## 好任务

科研统计交付的常见风险并不限于数值计算：缺失记录可能被静默当作零，重复导出可能膨胀样本量，研究设计与检验方法可能不匹配，只有 $p$ 值而缺少原尺度效应和置信区间也会妨碍解释。本作品面向 CSV/TSV、Excel、parquet 和只读 SQLite 实际输入，把数据质量、显式设计、统计计算、效应量、区间、图形、解释和复现证据连接为可执行流程。

作品交付的是可由 Agent 调用的 Skill，不包含组织方正式案例、预制答案或白板。统计数值只能由随附脚本根据实际输入和分析计划计算，不依据数据集名称或记忆中的案例补写答案。

## 好作品

### 调用与输入输出

`SKILL.md` 使用合法的 `name: design-aware-statistical-analysis` 和 `description` YAML frontmatter。运行时需要 Python 3.10+、NumPy、pandas 和 SciPy；Matplotlib、openpyxl、xlrd 及 parquet 引擎分别用于图形和相应输入格式。statsmodels 只用于开发侧独立数值复核，不是 Skill 运行依赖。

设 Skill 安装目录为 `$S`，实际输入、工作和输出目录分别为 `/input`、`/app/work`、`/app/output`：

```bash
python3 "$S/scripts/stat_workflow.py" inspect \
  --input /input --work /app/work --output /app/output
python3 "$S/scripts/stat_workflow.py" run \
  --input /input --work /app/work --output /app/output \
  --plan /app/work/analysis-plan.json
python3 "$S/scripts/stat_workflow.py" finalize \
  --input /input --work /app/work --output /app/output
python3 "$S/scripts/stat_workflow.py" validate \
  --input /input --output /app/output
```

`inspect` 保存来源哈希、允许范围内的原始快照、字段质量概览和诚实的 `partial` 结果。Agent 根据工作单与数据字典建立显式 `analysis-plan.json`，登记问题、观测单位、设计、分组方向、方法、效应量、区间和多重比较 family；`run` 逐项保存计算结果，避免把核心结果留到最后。`finalize` 合并上下文解释和任务特有的非计算字段，`validate` 重新读取实际交付并审计。

正式输出包括合同约束下的 `result.json`、完整 `analysis-results.json`、行级纳入/排除记录、质量报告、报告、真实 PNG、分析计划、实际代码、环境版本和复现命令。SQLite 分析另存参数化查询及参数。顶层或嵌套对象声明 `additionalProperties: false` 时，只输出合同声明的键，数组项也递归服从；开放对象保留合法已有字段。合同诊断独立保存于 `contract-validation.json`，不会通过向闭合结果塞入错误列表来规避合同。

[`examples/EXAMPLE.md`](examples/EXAMPLE.md) 给出明确标注的合成最小输入、四阶段命令和一次本地示意输出。该示例不是正式案例结果。

### 方法边界

当前实现覆盖独立、配对和单样本连续结局，独立多组连续结局，独立分类结局，Pearson/Spearman 相关，原尺度效应量与区间，Holm/BH 校正，行级质量记录和只读参数化 SQLite。缺失值不作为零，合法极端值默认保留，整行去重必须有来源证据并比较全部原始字段。方法、估计方向、单位和区间绑定到同一分析项。

配对分类、多层级/聚类推断、多重插补、因果识别及其他未实现设计不会被静默替换为其他 estimand。Welch ANOVA 的非加权 $\eta^2$ 仅作描述分解；当前没有已验证的 Welch 专属总体 CI，以其为主要总体效应时保留 `needs_review`，不以普通 ANOVA 区间冒充。

## 好效果

本修复版本已执行以下本地验证：

- 原合成单元与反向测试 34/34 通过；新增开放/闭合/嵌套合同、简写合同、合法字段与额外键篡改审计和 Welch 降级探针 14/14 通过。
- Concrete XLS、明确 bezdek 变体 Iris CSV 和 Wine SQLite 均完成 inspect/run/finalize/validate 四阶段，全部命令退出码为 0，最终状态均为 `complete`。
- 使用 statsmodels、直接 NumPy/SciPy 公式、手工秩和及非中心 F 根方程独立复核公开结果，92/92 通过。
- 在新建干净目录复跑 Iris，忽略实测耗时后的分析结果一致，PNG SHA-256 完全一致。
- 文档最小合成示例四阶段通过，`complete` 且审计有效；文档所列样本量、均值差和 Welch $p$ 值与本次输出一致。

这些结果证明所列本地回归和泛化检查通过，不是平台分数，也不预测隐藏案例表现。本轮未重新开展无 Skill/有 Skill 的配对模型实验，因此不据此宣称相对基础 Agent 的质量或效率增益。本地测试输入、正式运行输出和日志均保留在候选目录之外。
