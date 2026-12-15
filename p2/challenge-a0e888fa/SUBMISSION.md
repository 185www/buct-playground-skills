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
- 动态 `output_contract` 精确投影、递归 required/type/additionalProperties、闭合字段检查、诚实 partial/failed、输入指纹和核心产物哈希；Schema `default`/`const` 不替代真实计算；
- 独立校验器从最终文件重算行数、缺失分子/分母、类别、重复组和转换，并将四种记录别名逐字段比较到同一 CSV。

`SKILL.md` 给出触发条件和完整操作顺序；`references/rules.md` 定义规则接口；`references/outputs.md` 定义输出、失败与核验语义；`examples/minimal/` 是明确标注的合成最小示例，不是正式案例或答案。

## 好效果

本地验证均使用合成输入，不是平台成绩：

- 反向测试在朴素基线上实际击中 6 类缺陷：静默插补、跨批次误合并、合法极值删除、单位方向错误、陈旧计数和闭合合同额外字段。
- 功能/异常/回归套件最终通过 27 个场景、102 项断言，覆盖完整正常端到端、空表、整列缺失、编码与分隔符、等价及反向单位、长精度、真实/伪重复、主键冲突、硬 QC、损坏文件、缺字典、闭合动态合同、篡改及陈旧 success 防线，并包含干净目录复制安装后的端到端复跑。
- 针对提交窗口七项阻断及联合语义新增的 24 个专项场景、90 项检查全部通过；修复前同一套核心探针实际失败 14 个场景，另有两项边界反例分别在严格空列键和默认合同 null 修复前实际失败。覆盖 default/const 不补值、嵌套合同、四种别名 999 篡改、显式 null/真零、长精度 JSON 数字、源 ID 冲突及重复运行。
- 两位独立只读子 Agent 此前形成的 16 个针对性探针全部通过；本轮另一独立只读复核直接重读七项真实产物、重算 17 个单位转换并检查脚本/核心文件哈希，未发现阻断级回归。该复核也促成空 CSV 单元格缺键和默认合同 null 两项补充修复。
- 同一未见于示例的合成输入配对中，无 Skill 与 Skill 两臂均为 success、11→10 行，错值、插补、缺失语义错判、合同漏字段和报告不一致均为 0；Skill 臂的独立校验为 valid，基线未提供独立校验。该次配对显示的是复核与标准产物增益，不声称数值正确性优势或平台得分。基线子 Agent 曾被宿主取消，主 Agent 随后执行了其未修改的自建脚本；不作公平耗时比较。

平台正式三案例、隐藏白板、`environment/resources.yaml` 和实际平台得分在开发环境中不可得，因此不声称已覆盖所有未公开材料或取得特定分数。
