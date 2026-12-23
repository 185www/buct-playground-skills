---
name: "paper-to-academic-ppt-evidence"
description: "将真实论文或科研材料重写为页级、证据可追溯、受页数/听众/时长约束且继承实际 starting deck 的可编辑学术 PPT，并产出逐项证据映射、讲稿、PDF、全部页面 PNG 与版本记录。用户说“论文转学术汇报/PPT”、要求按指定模板编辑演示、核对图表编号与页级证据，或评测输入含 case.json、论文 PDF/XML 与 starting deck 时使用。不用于没有论文依据的一般 PPT 美化、海报/单图生成、论文写作润色或科研绘图本身。"
---

# 论文到可核验学术 PPT

## 先看这里

把论文的连续论述重写为页级学术叙事，而不是压缩段落。全程优先级：科学主线与页级主张 → 证据定位和结论强度 → 冻结听众/时长/精确页数/模板 → 真实可编辑与可渲染结果。装饰和速度不能取代这些要求。

**硬约束**

1. 每个数值、单位、图表编号、模型/数据变体、否定和条件都要能回到实际 source hash 与最小定位；不得整段搬运、虚构数据或曲线、把示意图当实验结果、混淆本文与他人结果。
2. 使用真实 starting deck 的副本；不得从空白 `Presentation()` 重建，不得用整页截图冒充可编辑页面，不得丢失 master/layout/theme/notes/特殊部件。
3. 目标 **600 秒前**出现首个完整可评分全稿，**900 秒**是全部产物与最终审计的硬上限；首稿前只修阻断构建的确定性错误。
4. 科学校验门禁不因时间压力删减或放宽；时间不足时保存并如实标注 partial。
5. 不得编造渲染、审查、来源、哈希或目标 Office 兼容性；自动检查通过也不等于科学正确。

**最短路径（先保存 partial）**

```bash
python3 scripts/ppt_foundation.py inspect --input /input --work /app/work --output /app/output
```

看到 `inspect complete` 后立即读 `/app/output/result.json` 与 `/app/work/source-index.json`。这一步已建立 contract-safe partial；后续任何阶段失败都不会留下空壳。

## 执行流程

每步都按“做什么 / 命令 / 读什么 / 通过条件 / 失败怎么办”执行。命令中的 `ACTUAL_STARTING_DECK` 等路径按实际输入解析，不假定文件名；预算与依赖见 [runtime-and-validation](references/runtime-and-validation.md)。

### 1. 有界读取真实输入并保存模板结构

做什么：读取 `/input/case.json`、`/input/task.md`、实际论文/PDF/XML、template 和 starting deck；确认文件哈希、页数、是否加密、可用工具及版本。全文阅读以研究问题、方法组件、主要实验、消融、模型变体、限制和图表定位为检查目标；检查模板以实际 layout、placeholder、主题、notes 和可编辑区域为限，不预先反复导出 starting deck。

```bash
python3 scripts/ppt_foundation.py inspect --input /input --work /app/work --output /app/output

python3 scripts/ppt_deck.py inspect-deck --deck ACTUAL_STARTING_DECK \
  --work /app/work --output /app/output

python3 scripts/ppt_deck.py scaffold \
  --case /input/case.json --input /input \
  --work /app/work --output /app/output
```

读什么：`/app/work/source-index.json`、`deck-inspection.json`、`storyboard.scaffold.json`、`source-coverage.scaffold.json`。

通过条件：`inspect complete`、`deck-inspection.json` 记录真实 layout/placeholder/notes、scaffold 只含来源哈希、冻结约束、真实 layout/placeholder、页 ID、均分时长和 `REPLACE_...` 占位。

失败怎么办：加密/扫描 PDF 记录无法提取范围；缺 layout/placeholder 记录具体缺失，选真实可用布局，不回退默认模板；scaffold 失败时按错误修正 case 约束或先补 `inspect-deck`。scaffold 生成物不是可提交答案，不能直接通过 `prepare`。

### 2. 先写独立覆盖分母，再写页序

做什么：先写紧凑的 `/app/work/evidence-ledger.md` 和来源独立的 `/app/work/source-coverage.json`，再按问题 → 方法 → 关键结果 → 限制/结论组织页面，把采用/暂缓决策写入 storyboard。每项只决策一次；`core` 不得为压缩篇幅而暂缓；页面讨论某设计选择且论文有直接消融时优先纳入。

读什么：格式、字段和示例见 [evidence-and-storyboard](references/evidence-and-storyboard.md)。

通过条件：每页一个可辩护主张；标题、claim、每条 bullet、视觉、图注、表格行和 note 均有稳定 ID 与证据；base/big 等 `scope_terms` 出现在绑定它们的可见文本中；冻结听众、总时长、精确页数、目标软件与输入一致；计时只用 `planning_estimate_not_rehearsed`。

失败怎么办：证据找不到原句、图号/表号不符或独立分母缺项时，先修 ledger/coverage/storyboard；不得补造引用、页码或结论。不能把原文未报告项写成已验证。

### 3. 分页前校验证据，再做完整校验

做什么：先只含 `case_id/sources/evidence_inventory/source_coverage` 运行前置检查；再运行完整 `prepare`。

```bash
python3 scripts/ppt_deck.py check-evidence \
  --storyboard /app/work/storyboard.json \
  --case /input/case.json --input /input \
  --work /app/work --output /app/output

python3 scripts/ppt_deck.py prepare \
  --storyboard /app/work/storyboard.json \
  --case /input/case.json --input /input \
  --work /app/work --output /app/output
```

读什么：`/app/work/evidence-preflight.json`、`deck-audit` 无关的 `prepare` 输出 `evidence-map.json`、`speaker-notes.md`、`storyboard.snapshot.json`、`source-coverage.snapshot.json`。

通过条件：两条命令 exit 0；`evidence preflight complete`；`prepare complete`。独立分母缺决策、core 被暂缓、可见覆盖绑定/限定语、layout、placeholder、图表编号、最小引文、完整“数值＋单位”、表格逐行文本/数值/归属或 source hash 不匹配都会失败。

失败怎么办：只修报错指向的具体字段/清单，不降低校验放行。全稿前最多为阻断项运行一次 `check-evidence`；不要在首个全稿前反复打磨措辞或装饰。证据 gate 未被替代：`check-evidence` 通过不代表 slides、覆盖采用或视觉已通过。

### 4. 只编辑实际 starting deck 的副本

```bash
python3 scripts/ppt_deck.py build \
  --storyboard /app/work/storyboard.json \
  --case /input/case.json --input /input \
  --deck ACTUAL_STARTING_DECK \
  --pptx /app/output/presentation.pptx \
  --work /app/work --output /app/output
```

读什么：`/app/work/deck-build.json`、`/app/work/deck-assets/`。

通过条件：`build complete` exit 0；文本、表格和线性 Unicode 公式仍是可编辑对象；`source_crop` 只截取真实论文局部并等比放置，保留图例、坐标轴、结构和编号。优先保留 scaffold 依据实际标题/正文几何生成的 `slots.claim.box`；不要照抄示例坐标。

失败怎么办：缺 placeholder、layout 名称不符或 claim/body 重叠时，按错误修正 storyboard 或实际 deck 的选择；不得回退默认模板、删除占位符检查或用不可编辑图片替代。POTX/VBA/OLE/SmartArt 只有本次构建与包审计通过才可声明保留。

### 5. 尽早导出完整全稿，再逐页审查

目标是在首次读取输入后 **600 秒前**形成首个完整 PPTX/PDF/全部 PNG。首个全稿后立即记录时间和文件哈希。

```bash
python3 scripts/ppt_deck.py export \
  --pptx /app/output/presentation.pptx --engine soffice \
  --work /app/work --output /app/output

python3 scripts/ppt_deck.py review-template \
  --storyboard /app/work/storyboard.json \
  --work /app/work --output /app/output
```

读什么：`/app/work/deck-export.json`；随后逐页打开 `/app/output/presentation-png/slide-*.png`。

通过条件：真实引擎生成 PDF 与全部页面 PNG；`review-template` 生成 canonical `visual-review.json`（像素变化的页面自动重置为未审）。

失败怎么办：导出失败时不得合成替代 PDF/PNG，记录真实错误与版本。逐页检查溢出、重叠、字号、图例/结构裁切、图片宽高比、字体、母版、页脚、信息分区和页面一致性；公式在 `/`、等号或运算符后难读换行时调整文本框/表述并复查，不靠过度缩小字号掩盖。信息分区优先用简短分组、合理栏宽和可见来源。

实际审查后，只修改模板中的 `reviewer/reviewed_at`、每页 `viewed=true` 和嵌套 `checks`（字段见 [review-checklist](references/review-checklist.md)）；不得改成扁平检查字段。每页记录当前 PNG SHA-256 及 overflow、overlap、crop、legend、fonts、master、notes、formula_wrap，值为 `pass` 或真正适用的 `not_applicable`。Agent 审查使用 `review_type=agent_visual`；只有真实具名人类审查才使用 `human`。

写 `visual-review.json` 后、任何修复前先运行一次完整 `audit`，把边界框、公式 PDF 断行、crop 越界/裁切、review schema 与科学问题合并到同一个修复清单：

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

读 `deck-audit.json` 与 `deck-package.json` 的实际 errors/warnings。`audit` 独立读取 `pdftotext -layout` 的实际 PDF 行检查公式断行（自报 `formula_wrap=pass` 不能覆盖 `formula.wrap`），并测量每个 source_crop 边缘 1% 带内的墨迹：`geometry.crop_edge_content`（≥5%，很可能裁掉结构/表格/文字）和 `geometry.crop_edge_near`（≥1%，需人工确认）。这些是确定性启发式，不是完整性证明。

针对真实缺陷做**最多一轮**修复，重新导出受影响的全稿，再次运行 `review-template`、重开变化页面、完成最终 audit 和 package audit。不得为了附加审计、装饰或措辞偏好重复整册导出。没有真实缺陷时不返工。完整检查项和反向测试范围见 [review-checklist](references/review-checklist.md)。

失败怎么办：可修复的几何、公式、crop、review schema 或证据错误先保存失败证据再最小修复；不可消除的目标版本、人工审查或字体限制保留 partial，不删除检查来通过。

### 6. 一次阶段化收尾并闭合合同

当前 `deck-audit.json` 无 errors 后，用 `stage-output` 确定性地把已审计的 export/audit/package/visual-review 清单复制到 output，并生成只含真实路径与哈希来源的 payload 骨架：

```bash
python3 scripts/ppt_foundation.py stage-output \
  --input /input --work /app/work --output /app/output
```

读什么：`stage-output` 输出与 `/app/work/final-result-payload.staged.json`。

通过条件：exit 0，`missing_fields=none`；它已核对 PPTX/PDF/证据映射/讲稿/全部 PNG 的 hash 与当前 audit 一致，并复制 `render-version-record.json`、`deck-audit.json`、`deck-package.json`、`deck-export.json`。

失败怎么办：`audit` failed、manifest 缺失或 hash 与当前文件不一致时它 exit 2 并拒绝覆盖；先重跑 export/audit，不手改哈希。`uncertainty`/`change_records` 为空时 exit 2：在 staged payload 中补入真实的具体不确定性与修改记录（也可用同名 `/app/work/final-result-payload.json`），再运行：

```bash
python3 scripts/ppt_foundation.py finalize \
  --input /input --work /app/work --output /app/output \
  --payload /app/work/final-result-payload.staged.json

python3 scripts/ppt_foundation.py validate-result \
  --input /input --work /app/work --output /app/output --final
```

通过条件：`finalized result=...` 与 `valid result=...` 均 exit 0。`result.json` 只能包含当前 output_contract 声明字段；目录外路径、不存在文件、空 change records、partial 无不确定性、预览不全、哈希陈旧或无依据 complete 都必须失败并修正。最终只复核当前合同、审计、首个完整全稿时间、返工轮次和完成状态；不新增整册导出。超过 600 秒才出现全稿或超过 900 秒仍未完成，应如实记录，不能把 early partial 当作完成。

## 常见失败与处理

| 症状 | 原因 | 处理 |
|---|---|---|
| 公式在 `/`、`=` 等运算符后断行（`prepare` 或 `audit` 报 `formula.wrap`） | 文本框过窄或公式过长；显式换行或 PDF 自动折行 | 调整文本框/表述并复查；以 `audit` 的 PDF 实际行为准，不靠缩小字号或自报 `formula_wrap=pass` 掩盖 |
| Figure/表格被裁切（如架构图左侧缺块、表格底部切行） | crop 过紧或选错区域；自动几何检查曾漏检 | 读 `geometry.crop_edge_content`/`crop_edge_near` 和实际图片；扩大 crop 留白或重选区域，重新 `build`→`export`→`audit`；通过检查仍须打开 PNG 确认 |
| 封面残留 `Replace with evidence-bound presenter content` 等模板提示 | scaffold 占位未全部替换，或误以为示例文字可保留 | 把它视为真实缺陷，在唯一修复轮中替换并重新导出；不得将示例/占位当正式内容 |
| 标题/claim/正文框重叠、越界或正文高度不足 | 照抄示例坐标或缩短标题后未复查 | 保留 scaffold 依据实际几何生成的安全 box，按 audit 的 `geometry.overlap`/`geometry.out_of_bounds` 调整后重跑 |
| 首个全稿超过 600 秒或 900 秒时尚未 finalize | 全稿前反复运行 `prepare`/打磨证据或反复整册导出 | 全稿前只修阻断项、只导出一次；全稿后合并为最多一轮修复；收尾用 `stage-output` 一次完成复制与 payload 路径 |
| `audit` 报 `export.stale_manifest`、`review.stale_png` 或 `hash differs` | 导出/PNG 更新后未重跑 audit 或未重审变化页 | 重跑 `review-template`、重开变化页、重跑 `audit`；不手改 manifest 或哈希 |
| 缺 layout/placeholder/字体，或 PDF 加密、图表 bitmap-only | 模板或来源材料限制 | 选择真实可用布局、调整内容或保留 partial 并记录限制；不回退默认模板、不重画/补造数据 |
| `build`/`export`/`audit` 缺 `python-pptx` 或 `soffice` | 运行环境缺依赖 | 保留已取得的索引、证据与 partial；不安装未授权依赖、不伪造已生成的 PPT/PDF/PNG |

## 收尾检查清单

- [ ] `result.json` 只含 output_contract 声明字段，`case_id` 正确，所有路径均在 output 内且实际存在。
- [ ] `stage-output` exit 0 且 `validate-result --final` exit 0；PPTX/PDF/证据映射/讲稿/全部 PNG 哈希与当前 `deck-audit.json` 一致，PNG 覆盖全部 PDF 页。
- [ ] 每页有 notes，讲稿补充条件/过渡/备答而不复制可见文本；`duration_seconds` 与计划一致，未写成排练计时。
- [ ] 当前 `deck-audit.json` 无 errors；所有 partial 警告与 uncertainty 已如实记录，`complete` 有真正 complete 审计支撑。
- [ ] `visual-review.json` 每页 `viewed=true`、`png_sha256` 为当前页且来自实际打开 PNG；`formula_wrap`、`crop` 是实际查看结论，不是批量填 pass。
- [ ] 无公式运算符后断行；Figure/表格边缘无截断；表格 ≥9pt 且全页可读；无模板提示文字残留。
- [ ] starting deck 的 master/layout/theme/占位符/notes/特殊部件保留，文本与表格可编辑，论文图片仅为局部等比裁剪。
- [ ] 首个完整全稿时间、修复轮次与最终状态已记录；超 600/900 秒或 early partial 已如实标注。
- [ ] 仍未完成：回读源文抽查关键页的数值、单位、图号、表号、比较对象、否定与限制——检查全部通过不等于科学正确。

## 不要做

- 不要在首个完整全稿前反复重写全部页面、反复整册导出或做装饰性迭代。
- 不要用整页截图、默认新模板或补造数据/曲线替代真实来源与可编辑对象。
- 不要删除、跳过或放宽 `prepare`/`audit` 校验，也不要手改 manifest、PNG 哈希或把失败审计改写成通过。
- 不要把 `agent_visual` 写成人类审查，不要把 early partial 或超时写成完成，也不要编造兼容性、来源或版本记录。
- 不要用示例论文、示例 hash、固定页数/页码或预制页序套用到正式案例。

## 参考

- 输入、输出、字段、schema 与命令细节：[evidence-and-storyboard](references/evidence-and-storyboard.md)、[runtime-and-validation](references/runtime-and-validation.md)。
- 完整检查项、review 字段与反向测试范围：[review-checklist](references/review-checklist.md)。
- 最小接口示例（占位内容，必须替换）：[EXAMPLE](assets/EXAMPLE.md)、[storyboard.example.json](assets/storyboard.example.json)、[source-coverage.example.json](assets/source-coverage.example.json)。
