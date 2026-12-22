# 科研数据可视化 Skill R2 提交说明

## 好任务

科研绘图的风险不仅是图型或排版错误，还包括估计目标、重复测量结构和任务分母被静默改变：Spearman 被通用“相关系数”规则替成 Pearson，未声明独立设计却执行独立样本检验，`aggregation="none"` 的重复时间点被平均，或用户要求散点图与分布图时只交付第一张图。图件仍可能美观、验证器仍可能返回成功，但科学含义和任务覆盖已经不成立。

本作品聚焦可执行、可复跑的“数据发现—质量审计—任务要求—统计—视觉编码—图注—导出—复核”链路。R2 针对上述失败增加统计语义保护和独立任务分母，不依据数据集名称猜列名，不提交预制案例答案。

## 好作品

### 调用

在评测环境中读取 `/input/case.json`、`/input/task.md` 和实际数据，再执行：

```bash
python3 /skills/weekly-skill/scripts/visualize.py inspect --input /input --work /app/work
python3 /skills/weekly-skill/scripts/visualize.py run --input /input --work /app/work --output /app/output
python3 /skills/weekly-skill/scripts/visualize.py verify --output /app/output
```

若自动规范未覆盖全部任务要求，可从 `plot-spec.auto.json` 创建 `plot-spec.json`，保留 `requirement_id`，只修改必要映射后通过 `--spec` 运行。不另行誊写统计值或图注。

### R2 统计语义保护

- Spearman 识别先于通用 `correlation coefficient`；Pearson 图注使用 `r`，Spearman 使用 `ρ`。仅要求 correlation/scatter 而未要求系数时，仍不额外计算系数。
- 显著性检验不再默认独立设计。实际 case/spec 必须给出观测单位和 independent/paired 设计；配对检验还需有效 `pair_id`、两个条件和一对一完整配对。语义缺失或冲突时保留描述图，但 `inference.status="needs_review"`，结果为 `partial`。
- 重复时间键在 `aggregation="none"` 下保留原始点、不连线、不平均，并诚实降级。只有显式 `aggregation="mean"`、独立重复观测单位和重复结构均明确时才计算均值与 SD/SE/CI。缺失的中间时间键会断线，不作隐式插值。
- `.xlsx` 显式使用 openpyxl，旧式 `.xls` 显式使用 xlrd；缺依赖报告真实格式错误，不把文件标为空数据。

### 独立任务分母与图件覆盖

`inspect` 直接从 task.md 的子句建立 requirement registry，记录图型、证据、源表、变量映射和 unresolved 原因。散点+分布、趋势+组比较以及跨输入表的要求分别计数；单图任务不额外产图。图型、源表或变量角色不唯一时保留 unresolved，不选择首个数值列补齐。

`quality/task-requirements.json` 保存独立分母，`quality/task-coverage.json` 保存每个 requirement 与最终 figure registry 的对应关系。只有全部要求均有完整图件、推断/导出/视觉检查完成且没有截断时才为 `complete`。六图上限和递归闭合动态合同保持有效。

### 可复核产物与失败处理

每张图保存源文件或 SQL 查询、哈希、清洗和筛选、聚合、统计量、源行、轴/颜色/形状/图例、误差定义及图注。默认导出真实 PNG（300 dpi）和 SVG，并按合同导出 PDF；PDF 需实际渲染检查。缺失、非有限值、重复、异常值和过滤行分别记录，严格 JSON 不输出非有限数值常量。闭合合同只包含声明字段；内部任务覆盖侧车不会向合同结果扩键。

## 好效果

以下均为本地开发证据，不是平台固定三案例成绩，也不预测平台得分。

### 独立统计、异常与合同回归

- R2 专项 10 个测试函数覆盖 Spearman 与人工规范一致性、SciPy 独立重算、Pearson/generic correlation 对照、配对 t 检验与手工差值/源行、缺 pair_id 降级、同受试者和混合个体时间序列、显式独立重复均值、中间缺失断线、多表多图、变量歧义、零值/缺失/显式排除及删失标记不当作零。
- 原 21 项回归在 R2 上通过；其中旧“未说明重复结构仍自动平均”的断言有意改为显式均值和独立重复语义，原失败记录保留。另 13 项非有限值、嵌套闭合合同、长标签和反向篡改探针通过。
- 独立评审从任务文本而非 auto spec 建立多图 oracle；散点+分布、趋势+比较、多表、变量歧义及单图对照均按该分母核查。

### 真实公开输入与实际导出

实际运行 Concrete 原始 XLS 1030 行、明确 `bezdekIris.data` 变体 150 行，以及由公开 Wine 178 行本地派生的 SQLite。三案均完成 `inspect → run → verify`，每案的散点和分布两项要求完整，PNG/SVG/PDF 均实际生成，PDF 经 `pdftoppm` 渲染。公开来源、原始/派生哈希和转换规则单独保存；这些文件不被称为组织方官方字节快照。缺 xlrd 的 Concrete 对照明确报告依赖错误并返回 `no_data`。

独立审查实际查看 16 张开发对照/真实产物图，冷启动另实际查看 18 张最终 PNG；图面可读性与科学语义分别记录。视觉复核曾发现 Concrete 省略单位后缀时 x/y 反转，已保留失败图、修复并加入轴向断言。现存非阻塞限制包括密集散点重叠、浅色原始点对比度和小样本直方图的小数计数刻度。

### 同输入 fresh-context 冷启动 A/B

使用同一继承模型、相同输入与工具、64 请求/900 秒上限和空运行目录，对一个新 Spearman 合成案例及一个新 bezdek Iris 多图案例各做三次独立 baseline/R2 配对，不提供预置 spec。独立评分器不导入候选模块，直接核查 auto spec、最终 mapping、图注、源行、导出和合同状态。

- Spearman 案例：baseline/R2 科学通过分别为 0/3、3/3；错误 complete 为 3、0；auto-spec 科学错误为 3、0。baseline Agent 虽手工改正数值，三次图注仍把 Spearman 写为 `r`。
- Iris 多图案例：baseline/R2 科学通过分别为 0/3、3/3；错误 complete 为 3、0；auto-spec 错误运行各 3、0。baseline 经人工补图后最终漏图为 0，但图注仍有 `r` 错误，且一次运行发生可见 x/y 反转。
- 平均墙钟：Spearman baseline 271.3 秒、R2 220.7 秒；Iris baseline 285.0 秒、R2 254.7 秒。每次均低于 900 秒。一次 baseline 子 Agent 取消单列为基础设施失败，其重试不计新增重复。
- 子 Agent 接口不暴露内部模型请求计数，故请求数记为 unavailable；首个图时间按最终有效 PNG 的 mtime 口径记录。该对照是 fresh-context 子 Agent E2E，不是官方 DeepSeek Harness，也不声称已验证全部平台条件。

本地结果支持 R2 在所测案例中纠正科学错误、提高自动任务覆盖且未出现视觉或耗时回退；不构成所有输入、所有图型或平台得分的普遍保证。
