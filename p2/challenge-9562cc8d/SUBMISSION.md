# 科研数据可视化 Skill R3 提交说明

## 好任务

科研绘图的风险不仅是图型或排版错误，还包括估计目标、重复测量结构和任务分母被静默改变：Spearman 被通用“相关系数”规则替成 Pearson，未声明独立设计却执行独立样本检验，`aggregation="none"` 的重复时间点被平均，或用户要求散点图与分布图时只交付第一张图。图件仍可能美观、验证器仍可能返回成功，但科学含义和任务覆盖已经不成立。

本作品聚焦可执行、可复跑的“数据发现—质量审计—任务要求—统计—视觉编码—图注—导出—复核”链路。R2 增加统计语义保护和独立任务分母，不依据数据集名称猜列名，不提交预制案例答案。R3 保持这些已冻结的科学行为，只做最小可验证修订与结构优化：补齐成对/独立设计同义声明与冲突失败闭合，首屏硬约束与最短路径、失败恢复表、收尾清单和负面清单，并移除未发布版本对应的旧 GitHub 链接。

## 好作品

### 调用

在评测环境中读取 `/input/case.json`、`/input/task.md` 和实际数据，再执行：

```bash
python3 /skills/weekly-skill/scripts/visualize.py inspect --input /input --work /app/work
python3 /skills/weekly-skill/scripts/visualize.py run --input /input --work /app/work --output /app/output
python3 /skills/weekly-skill/scripts/visualize.py verify --output /app/output
```

`run` 在渲染前和每张图后写入诚实的 partial `result.json` 检查点，run/verify 仅在 `complete` 时返回退出码 0，否则返回 2。若自动规范未覆盖全部任务要求，可从 `plot-spec.auto.json` 创建 `plot-spec.json`，保留 `requirement_id`，只修改必要映射后通过 `--spec` 运行。不另行誊写统计值或图注。

### 统计语义保护

- Spearman 识别先于通用 `correlation coefficient`；Pearson 图注使用 `r`，Spearman 使用 `ρ`。仅要求 correlation/scatter 而未要求系数时，仍不额外计算系数。
- 显著性检验不再默认独立设计。实际 case/spec 必须给出观测单位和 independent/paired 设计；配对检验还需有效 `pair_id`、两个条件和一对一完整配对。语义缺失或冲突时保留描述图，但 `inference.status="needs_review"`，结果为 `partial`。
- R3 补齐设计同义声明：paired / within-subject(s) / within-participant(s) / repeated-measures / matched 识别为 paired；independent / between-subject(s) / between-participant(s) / unpaired 识别为 independent。同一或多处声明同时出现配对与独立语义时按冲突失败闭合，不再默认选中其一。
- 重复时间键在 `aggregation="none"` 下保留原始点、不连线、不平均，并诚实降级。只有显式 `aggregation="mean"`、独立重复观测单位和重复结构均明确时才计算均值与 SD/SE/CI。缺失的中间时间键会断线，不作隐式插值。
- `.xlsx` 显式使用 openpyxl，旧式 `.xls` 显式使用 xlrd；缺依赖报告真实格式错误，不把文件标为空数据。`font_path` 或自动 CJK 字体回退用于中文字形；PDF 经 `pdffonts` 检查嵌入（可用时）。

### 独立任务分母与图件覆盖

`inspect` 直接从 task.md 的子句建立 requirement registry，记录图型、证据、源表、变量映射和 unresolved 原因。散点+分布、趋势+组比较以及跨输入表的要求分别计数；单图任务不额外产图。图型、源表或变量角色不唯一时保留 unresolved，不选择首个数值列补齐。

`quality/task-requirements.json` 保存独立分母，`quality/task-coverage.json` 保存每个 requirement 与最终 figure registry 的对应关系。只有全部要求均有完整图件、推断/导出/视觉检查完成且没有截断时才为 `complete`。六图上限和递归闭合动态合同保持有效。

### 可复核产物与失败处理

每张图保存源文件或 SQL 查询、哈希、清洗和筛选、聚合、统计量、源行、轴/颜色/形状/图例、误差定义及图注。默认导出真实 PNG（300 dpi）和 SVG，并按合同导出 PDF；PDF 需实际渲染检查。缺失、非有限值、重复、异常值和过滤行分别记录，严格 JSON 不输出非有限数值常量。闭合合同只包含声明字段；内部任务覆盖侧车不会向合同结果扩键。

SKILL.md 首屏列出硬约束与一条可立即保存 partial 的 `run` 命令；正文按“做什么/命令/读什么/通过条件/失败怎么办”组织，并附“常见失败与恢复”“收尾检查”“不要做”。已知限制（删失值未建模、仅五类图型、固定色板与无自动灰度模拟、字体族不由任务文本自动解析、配对不完整对未单列、verify 不重渲染）写入 `references/method.md`。

## 好效果

以下均为本地开发证据，不是平台固定三案例成绩，也不预测平台得分。

### R2 继承证据

- R2 专项 10 个测试函数覆盖 Spearman 与人工规范一致性、SciPy 独立重算、Pearson/generic correlation 对照、配对 t 检验与手工差值/源行、缺 pair_id 降级、同受试者和混合个体时间序列、显式独立重复均值、中间缺失断线、多表多图、变量歧义、零值/缺失/显式排除及删失标记不当作零。
- 原 21 项回归、13 项非有限/嵌套闭合合同/长标签/反向篡改探针通过；独立评审从任务文本而非 auto spec 建立多图 oracle。
- 实际运行公开 Concrete XLS 1030 行、明确 `bezdekIris.data` 变体 150 行，以及由公开 Wine 178 行本地派生的 SQLite；三案均 2/2 要求完成并实际生成 PNG/SVG/PDF。缺 xlrd 的 Concrete 对照明确报告依赖错误并返回 `no_data`。
- R2 已有 12 次有效 fresh-context baseline/R2 配对；本说明不把该结果外推到 R3 或平台得分。

### R3 本地复核

- 既有套件复制到 `p3-tests/` 并仅替换候选/产物路径后在 R3 实际重跑：科学语义与独立分母 10/10，原回归 21/21，非有限/合同/长标签 13/13；真实输入 3/3 `complete` 且缺 xlrd 对照为 `no_data`。
- 新增 R3 探针 7/7：within-participant 与 between-participant 同义声明分别正确执行配对/独立检验并与 SciPy 一致；冲突设计、缺 pair_id、缺失 spec 列均如实 partial/失败；`font_path` 与合同 PDF/尺寸导出实际生成；最小合成示例 run/verify 均退出 0。
- 静态检查核对 UTF-8、无绝对开发路径、无凭据、无 `__pycache__`/二进制、SKILL 165 行、description 507 字符、相对引用存在、SKILL 命令与脚本 argparse 接口一致。

### 发布状态

R3 为本地优化候选，未发布 GitHub、未提交平台。`GITHUB_URL.txt` 已从 R3 移除，避免继续指向 R2 公开目录；在另行授权发布 R3 之前，不应把本候选作为含公开链接的正式提交包。R2 冻结版本未修改。
