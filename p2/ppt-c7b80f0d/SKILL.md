---
name: paper-to-academic-ppt-evidence
description: 将真实论文或科研材料重组为证据可追溯、页数/听众/时长受控、继承实际 starting deck 的可编辑学术 PPT，并生成逐项证据映射、讲稿、PDF、全部页面 PNG 和版本记录。用户要求“论文转学术汇报/PPT”、按指定模板编辑演示、核对图表与页级证据，或评测输入含 case.json、论文和 starting deck 时使用。不用于无论文依据的一般 PPT 美化、海报/单图生成、论文写作润色或科研绘图。
---

# 论文到可核验学术 PPT

## 目标与优先级

把论文的连续论述重写为页级学术叙事，而不是压缩段落。优先级依次为：科学主线与页级主张、证据定位和结论强度、冻结听众/时长/精确页数/模板、真实可编辑和可渲染结果；装饰与生成速度不得取代这些要求。

禁止整段搬运、虚构数据或曲线、把示意图当实验结果、混淆本文与他人结果、用整页截图冒充可编辑页面、从空白 `Presentation()` 重建模板，以及编造渲染、审查或目标 Office 兼容性。

## 执行流程

### 1. 读取真实输入并尽早保存结果

读取 `/input/case.json`、`/input/task.md`、实际论文/PDF/XML、template 和 starting deck；确认文件哈希、页数、是否加密、可用工具及版本。正式路径和预算见 [runtime-and-validation](references/runtime-and-validation.md)。

立即运行：

```bash
python3 scripts/ppt_foundation.py inspect --input /input --work /app/work --output /app/output
```

该命令先建立早期 partial `result.json`，再写材料索引和 PDF/XML 提取文本。后续所有中间文件在 `/app/work`，实际交付在 `/app/output`。不要套用示例论文、示例 hash 或预制页序。

### 2. 独立盘点全文，再设计页序

先写 `/app/work/evidence-ledger.md`，覆盖研究问题、方法、本文结果、他人结果、比较条件、图表/公式、示意图、限制和未报告项。每项记录物理 PDF 页或 XML XPath、最小充分引文和适用范围。

随后按问题 → 方法 → 关键结果 → 限制/结论组织页面。每页设置一个可辩护主张，给标题、claim、每条 bullet、视觉、图注、表格行和 note 分配稳定 ID 与证据。保留模型/数据变体、单位、比较对象、否定和不确定性；原文冲突不得静默消解。对 base/big 等不可省略的范围，在 evidence 中设置 `scope_terms` 并让绑定它的可见文本显式包含该范围，而不是只写在 conditions 或讲稿中。

对主要实验、消融和方法子组件，在 ledger 标记采用或暂缓及理由。页面讨论某设计选择且论文有直接消融时优先纳入；暂缓时不得暗示本页已验证该选择。recurrence-free/convolution-free 架构需评估位置/顺序信息是否应解释。讲稿补充条件、过渡和备答，不复制可见文本。

按 [evidence-and-storyboard](references/evidence-and-storyboard.md) 创建 `/app/work/storyboard.json`。冻结听众、总时长、精确页数、目标软件与输入一致，计时使用 `planning_estimate_not_rehearsed`。

### 3. 检查实际模板并验证 storyboard

从 case/task 解析真实 starting deck，不假定路径：

```bash
python3 scripts/ppt_deck.py inspect-deck --deck ACTUAL_STARTING_DECK \
  --output /app/work/deck-inspection.json

python3 scripts/ppt_deck.py prepare \
  --storyboard /app/work/storyboard.json \
  --case /input/case.json --input /input \
  --work /app/work --output /app/output
```

`prepare` 必须先于 PPT 构建成功，并保存 `evidence-map.json`、`speaker-notes.md`、`storyboard.snapshot.json`。layout、placeholder、图表编号、最小引文、完整“数值＋单位”、表格逐行文本/数值/归属或 source hash 不匹配时，修正 storyboard 或报告具体阻塞；不得降低校验来放行。

### 4. 只编辑实际 starting deck 的副本

```bash
python3 scripts/ppt_deck.py build \
  --storyboard /app/work/storyboard.json \
  --case /input/case.json --input /input \
  --deck ACTUAL_STARTING_DECK \
  --pptx /app/output/presentation.pptx \
  --work /app/work --output /app/output
```

保留 master/layout/theme、原占位符、notes 和特殊部件。文本、表格和线性 Unicode 公式必须可编辑；`source_crop` 只截取真实论文局部并等比放置，保留图例、坐标轴、结构和编号。复杂 POTX/VBA/OLE/SmartArt 等只有本次实际构建与包审计通过才可声明保留。

### 5. 真实导出并逐页审查

```bash
python3 scripts/ppt_deck.py export \
  --pptx /app/output/presentation.pptx --engine soffice \
  --work /app/work --output /app/output
```

使用实际引擎生成 PDF 和全部页面 PNG；失败时不得合成替代文件。逐页打开所有 PNG，检查溢出、重叠、字号、图例/结构裁切、图片宽高比、字体、母版、页脚和页面一致性。公式在 `/`、等号或运算符后发生难读换行时，调整文本框/表述并复查，不靠过度缩小字号掩盖。自动几何检查通过不能代替内容视觉审查。

把真实审查写入 `/app/work/visual-review.json`，每页记录当前 PNG SHA-256 及 overflow、overlap、crop、legend、fonts、master、notes。Agent 审查使用 `review_type=agent_visual`；只有真实具名人类审查才使用 `human`。然后运行：

```bash
python3 scripts/ppt_deck.py audit \
  --storyboard /app/work/storyboard.json \
  --case /input/case.json --input /input \
  --deck ACTUAL_STARTING_DECK \
  --pptx /app/output/presentation.pptx \
  --pdf /app/output/presentation.pdf \
  --png-dir /app/output/presentation-png \
  --visual-review /app/work/visual-review.json \
  --work /app/work --output /app/output
```

阅读 `deck-audit.json` 和 `deck-package.json` 的实际 errors/warnings。可修复问题先保存失败证据，做最小修复并重跑受影响的全流程；不可消除的目标版本、人工审查或字体限制保留 partial。完整检查项见 [review-checklist](references/review-checklist.md)。

### 6. 同步版本记录并最终化

将实际 `deck-export.json`、`deck-audit.json`、`deck-package.json` 和必要审查记录复制到 output。构造 `/app/work/final-result-payload.json`，引用真实 output 文件、全部 PNG、输入来源、修改记录和具体不确定性，再运行：

```bash
python3 scripts/ppt_foundation.py finalize \
  --input /input --work /app/work --output /app/output \
  --payload /app/work/final-result-payload.json

python3 scripts/ppt_foundation.py validate-result \
  --input /input --work /app/work --output /app/output --final
```

`result.json` 只能包含当前 output_contract 声明字段。目录外路径、不存在文件、空 change records、partial 无不确定性、预览不全、哈希陈旧或无依据 complete 都必须失败并修正，不能删除检查来通过。

## 异常处理

- 加密/扫描 PDF：记录无法提取的范围；无可靠证据时不生成对应科学主张。
- 图表不可辨认或 bitmap-only：不重建、不补造，说明缺失或改用有证据的可编辑文本。
- 缺 layout/placeholder/字体：选择真实可用布局、调整内容或 partial；不得回退默认模板或隐瞒替代。
- 时间或页数超限：按独立证据清单重新分配优先级，不堆砌文字或突破冻结约束。
- 渲染或目标软件未验证：保留实际版本记录与限制，不声称兼容。

最小接口示例见 [EXAMPLE](assets/EXAMPLE.md) 和 [storyboard.example.json](assets/storyboard.example.json)；其占位内容不是正式案例答案，必须全部替换。
