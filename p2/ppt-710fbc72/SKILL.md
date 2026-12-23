---
name: scientific-slide-template-adapter
description: 当给定既有学术源稿（PPTX）、指定目标 PPTX/POTX 模板（master/layout/theme）以及论文、图表或数据材料，需要全册模板适配并保留可编辑对象、备注、原生图表和页级证据时使用；也适用于模板迁移、字体/颜色/版式适配与导出渲染核验。不要用于单纯论文写作、PDF 信息抽取、无指定模板关系的装饰性美化，或只需单页/封面改色的任务。
---

# 学术 PPT 全册模板适配

## 先看这里

交付真实继承指定 `slide → slideLayout → slideMaster → theme` 的可编辑全册，而非外观相似的新默认 PPT。科学主张、数字、单位、图号、图表性质、备注、限制及未报告项优先于装饰和速度。

硬约束：

1. 终稿从目标模板包创建，每页目标 layout/master/theme 必须与所给模板字节一致；不得用默认新模板替代。
2. 全册所有页都适配，不得只修封面/前几页；禁止整页栅格化、拉伸图片、自动缩字掩盖溢出或删除内容。
3. 唯一终稿为 `/app/output/final.pptx`；`final.pdf` 与全页 PNG 必须由当前终稿重新导出。
4. 页级证据和 `page_time_seconds` 由脚本重新打开来源/页记录回读；错误定位、漏页、总和错误阻止 `complete`。
5. 先保存可编辑 partial，再按实测缺陷增强；没有实际演练时逐页时间只能标为估算。

最短路径（立即保存 partial，再增强）：

```bash
mkdir -p /app/work /app/output
S=/skills/weekly-skill
python3 "$S/scripts/ppt_adapt.py" run \
  --case /input/case.json --task /input/task.md \
  --work /app/work --output /app/output --skip-render
```

通过条件：读取 `/app/output/result.json`，`status` 为 `partial` 且已含合同字段；随后检查 `/app/work/page-records.json`。若源/模板发现歧义或报错，按第 1 步 `inspect` 后用 `--source`、`--template` 显式重跑。

先读 `/input/case.json`、`/input/task.md` 和全部实际材料，冻结并复核听众、总时长、确切页数、特殊页、隐藏页、来源和不确定性规则。平台预算为 64 请求、900 秒和单次 16384 tokens：先保存可编辑全册及 early partial，再针对实测缺陷精修。

详细方法见 `references/method.md`；完整命令、计划字段和合同规则见 `references/interface.md`。

## 执行流程

### 1. 盘点真实输入并保护源文件

列出 `/input` 实际文件，识别 starting deck、目标 PPTX/POTX、论文/图表材料，不依据领域标签猜内容。记录哈希、页面尺寸、页数、slide/object、layout/master/theme、占位符 `type/idx` 和依赖。输入始终只读，工作副本放 `/app/work`，唯一终稿为 `/app/output/final.pptx`。

```bash
mkdir -p /app/work /app/output
S=/skills/weekly-skill
python3 "$S/scripts/ppt_adapt.py" inspect \
  --source /input/ACTUAL_SOURCE.pptx --template /input/ACTUAL_TARGET.pptx \
  --output /app/work/initial-inspect
```

通过条件：`source-inventory.json` 与 `target-inventory.json` 存在，页面尺寸、页数和 layout/master/theme 与实际文件一致。
失败则：若文件名歧义，根据 case 与实际 OOXML 内容确认两者，不按词法顺序猜；目标没有 layout 时报告阻塞或 partial，不切换默认模板。

### 2. 立即建立动态结果并形成全册初版

将命令中的占位路径替换为实际路径：

```bash
python3 "$S/scripts/ppt_adapt.py" run \
  --case /input/case.json --task /input/task.md \
  --source /input/ACTUAL_SOURCE.pptx --template /input/ACTUAL_TARGET.pptx \
  --work /app/work --output /app/output --skip-render
```

`run` 在读取合同后立即把 `partial` 写入 `/app/output/result.json`，再复制输入、盘点并适配所有源页。不得只把 early partial 留在 work。通过条件：`result.json` 为 `partial`，`page-records.json` 覆盖全部页且每页有目标 layout/master/theme。失败则：读取 `result.json.uncertainty` 与 `adaptation-warnings.json`，不跳过后续页或改写状态。未提供计划时，脚本只生成可实际回读的源 slide/shape 证据和按内容加权的页级估算时间；不会编造论文页码或实际演练时长。

### 3. 复核科学主线、证据和槽位计划

阅读实际论文/材料、源页文字与备注，建立研究问题—方法—结果—限制的页级关系。模板迁移不得改变论断强度、将他人工作写成自有结果、将示意图改成数据图，或删去未报告项。

编辑 `/app/work/adaptation_plan.json`：

- 固定 `audience`、`total_minutes`、`exact_slide_count`，使其与 case 一致。
- 用 `slide_layout_map` 明确每页目标 layout；必要时用 `shape_placeholder_map` 按源 shape ID/name 指定槽位。自动选择会先检查 placeholder `type/idx`、语义容量、解析后几何、页面边界和槽位重叠；显式指定不可行 layout 也会告警并降级到可行 layout。
- 一个目标槽只接收一个对象。缺槽时先选目标已有兼容 layout；仍不足则保留独立可编辑形状，并在 `deviations` 写明理由。普通对象按目标单元格独立等比放置或文字重排，禁止重接 layout 后仍对源对象组使用同一缩放。
- 为每页补 `page_evidence`：使用最小充分的论文页/图/表、源 slide/shape、chart cache、XLSX 单元格、媒体或 notesSlide 定位。不要只给不含该主张的标签或整篇论文；PPTX 定位必须含实际 slide part、shape ID、可达部件或工作簿单元格，不能只有抽象标签。`run` 与 `audit` 会重新打开声明来源；错误来源、错误页/shape、不可达部件、漏页及 quote 不在定位范围均阻止 complete。
- 用 `page_time_seconds` 分配非均匀讲解估算，例如 8 页共 720 秒但各页不同。页键必须恰好覆盖全稿，每页为正数且合计等于冻结总时长；缺失、额外页或总时长不一致会报错并保持 partial。未提供时只使用内容加权估算，不冒称排练结果。
- 保留项目符号、数学符号、上下标、图注和来源备注。调整信息密度不能删除题目要求的内容。

通过条件：计划字段与 case 一致，`page_evidence` 覆盖 1..N，`page_time_seconds` 覆盖 1..N 且逐页正、总和精确等于 `total_minutes × 60`。失败则：按控制台/后续验证的具体页号修正，不补造来源。

### 4. 全册适配、真实导出并重新打开

```bash
python3 "$S/scripts/ppt_adapt.py" run \
  --case /input/case.json --task /input/task.md \
  --source /input/ACTUAL_SOURCE.pptx --template /input/ACTUAL_TARGET.pptx \
  --work /app/work --output /app/output --engine libreoffice
```

脚本从目标模板包创建终稿，递归保留图表、工作簿、SmartArt、OLE、媒体、公式、备注、动画及关系。普通依赖须字节守恒；`.rels` 做 ID/Type/Target 语义对账。不要让高层 PPT 库或 LibreOffice 整册另存唯一终稿。

文本先重排、换行、归一间距，再在不越过 case 下限的范围内设置可审计字号；字体族和绝对文字颜色不得无说明残留源硬编码。图注/坐标标签不能误占正文槽。图片保持源宽高比与裁切，图例、坐标轴、panel 和数值必须可读。

通过条件：`render-manifest.json` 记录真实命令、退出码、LibreOffice/Poppler 版本、PDF 页数、全部 PNG、字体匹配和文件哈希；`audit.json` 无结构错误，页数与 PNG 数一致。
失败则：旧 PDF/PNG 与当前 PPTX 哈希不一致时重导出；字体回退只记录实测，不能承诺换机版式不变。

### 5. 仅在预算余量做特殊对象专项

完整可评分稿、全部 PNG 和证据/时间回读已经闭合后，若距 900 秒硬上限仍有充足余量且任务特别要求编辑兼容性，才在测试副本上做 UNO/Office 小改、重开检查；它不是默认收尾流程。不能用“part 仍存在”代替编辑兼容性，工具不可用或往返丢失部件时写明 uncertainty。UNO 另存副本绝不得覆盖或成为唯一终稿。

LibreOffice 24.2.7.2 的本 Skill 开发实测中，原生图表可编辑，但 UNO `storeAsURL` 会丢失内嵌 XLSX；因此 LibreOffice 仅作为本流程导出器，不能声称其往返保留工作簿。

### 6. 实际查看全部终稿页

逐页打开 `/app/output/png/slide-NN.png`，对照源稿、目标 layout 和可用模板示例，覆盖封面、中间、尾部、长标题、多图、表格和缺槽页。检查：

- 每页目标继承、页数、隐藏状态、备注和科学关系；
- 文本/元素重叠、裁切、溢出、字号和对比度；
- 图片比例、图例/坐标轴/panel、图号与正文引用；
- 页脚页码、模板缓存日期、PDF/PNG 同步及字体替换。

将全部未检查页明确列出。为每页写 `checked`、`source_compared`、`target_compared`、`issues`，保存 `/app/work/visual-review.json`；格式见 `references/interface.md`。目标没有某类示例截图时，可对照其 layout/master/theme XML，并在 notes 限定比较依据。

通过条件：`visual-review.json` 覆盖 1..N 且每页三项布尔为 true。失败则：补看实际 PNG 后记录；真实缺陷只保留在 `issues`，不得省略。

全稿形成后只允许真实结构/渲染缺陷触发的一轮修复：用 `--repair-round 1` 重跑相关全流程；没有缺陷不重复美化，第二轮修复请求由接口拒绝。修复后立即做最终合同复核，不再启动可选专项或循环审阅。

### 7. 重开审计并诚实闭合

```bash
python3 "$S/scripts/ppt_adapt.py" audit \
  --case /input/case.json \
  --source /input/ACTUAL_SOURCE.pptx --template /input/ACTUAL_TARGET.pptx \
  --work /app/work --output /app/output \
  --visual-review /app/work/visual-review.json
```

审计重新计算当前包、实际证据来源和页级时间，不信任早先自报结果。每页必须有可行的 `layout_geometry_check`，当前终稿实际使用的 layout 也会重开检查槽位几何；`/app/output` 中除 `final.pptx` 外出现其他 pptx/potx 会报错。结构、locator、时间或唯一终稿错误返回非零；适配告警、未解决视觉问题、缺证据或未检查页均使状态保持 `partial`。修复真实缺陷后重跑相关全流程，而不是直接改状态。`closure.json` 分别记录首个完整可编辑稿、首个完整 PPTX/PDF/PNG 可评分稿、最终闭合和合同复核时间。

`result.json` 必须含准确 `case_id` 和原 `output_contract` 全部字段。除 Harbor 强制的 `case_id` 外，不向闭合合同增加键；PPT/PDF/PNG、页级继承/偏差/证据、status/sources/uncertainty/change_records 只写合同允许位置，其他诊断放独立过程文件。若上游合同与强制 `case_id` 冲突，记录冲突并保留 partial，不伪造合规。

通过条件：`audit` 退出码 0、`result.json.status=complete`、`audit.json` 的 `errors/warnings` 为空、`unchecked_slides` 为空。失败则：按 `audit.json` 与 `common failures` 表逐条修复真实缺陷；无法闭合时保留 partial 并写明原因。

最终至少保留 `final.pptx`、`final.pdf`、全页 PNG、`page-records.json`、`dependency-reconciliation.json`、`render-manifest.json`、`audit.json`、`visual-review.json`、`version.json` 和 `result.json`。技术检查通过不替代科学内容与视觉质量验收。

## 常见失败与处理

| 症状 | 原因 | 处理 |
|---|---|---|
| `target template contains no slide layouts` | 目标文件不是可用模板 | 保留 partial，在 `uncertainty` 写明阻塞；不要改用默认模板。 |
| `overlapping content placeholders` / `outside slide` / `lacks layout geometry feasibility record` | 目标槽位重叠、越界，或页记录缺几何可行性 | 让自动/显式回退选择可行 layout；仍不足时用独立形状并在 `deviations` 说明；不要手改 `audit.json`。 |
| `PPTX evidence locator must name a slide part...` | 定位只有标签，没有实际 slide/shape/部件/单元格锚点 | 改为 `ppt/slides/slideN.xml shapes id` 或可达部件、XLSX 范围；补 quote 时仍须有锚点。 |
| `declared source does not resolve` / `instead of declared page` / `quote is not present` / `missing cells` | 来源路径错、页/shape/单元格/引用不符 | 回原文核对并修正定位；无法确认时保持 partial，不补造论文页码。 |
| `page times total ... differs` / `missing from page_time_seconds` / `non-existent page` | 非均匀计划漏页、多页、非正值或总和不等于冻结时长 | 按页重算并保持总和等于 `total_minutes × 60`；不要只改 `total_minutes` 或把估算称排练。 |
| `stale render hash` / `PPTX/PDF/PNG page counts differ` | PDF/PNG 来自旧稿，或导出页数不一致 | 用当前 `final.pptx` 重新 `render` 或重跑全流程，再 `audit`。 |
| `uses geometrically infeasible layout` / `selected layout failed...` | 当前终稿接回了重叠或越界的 layout | 重新适配选择可行 layout，重开当前包确认；不要只更新页记录。 |
| `output directory contains additional presentation files besides final.pptx` | `/app/output` 残留其他 pptx/potx 副本 | 把未声明的测试/旧副本移出 output，只保留唯一 `final.pptx` 后重跑审计。 |
| `visual/source/target review incomplete` / 有 `issues` | 未逐页查看 PNG 或真实缺陷未修 | 打开全部页 PNG 补全三项布尔；真实问题保留在 `issues` 并修复后复核。 |
| `UNO storeAsURL` 后内嵌 XLSX 丢失 | LibreOffice 另存会移除图表工作簿 | 保留未经 UNO 另存的 `final.pptx`；UNO 只在副本测试并写入 `uncertainty`。 |

## 收尾检查清单

- [ ] `result.json` 含准确 `case_id` 与原合同全部字段，无合同外键；`status` 与 `uncertainty`、`audit.json` 一致。
- [ ] `/app/output/final.pptx` 是唯一终稿，output 内无其他 pptx/potx；`final.pdf` 与全页 PNG 由当前 `final.pptx` 导出且页数一致。
- [ ] 每页 `slide → layout → master → theme` 指向目标模板且字节哈希一致；`page-records.json` 每页 `layout_geometry_check.feasible=true`。
- [ ] 每页 `page_evidence` 经 `evidence-validation.json` 回读 `verified=true`，覆盖 1..N，无错页、错 shape、错单元格或漏页。
- [ ] `page_time_seconds` 覆盖 1..N、逐页为正、合计等于冻结总秒数；`mode` 如实标 `reviewed` 或 `content_weighted_default`，无演练不称精确计时。
- [ ] `visual-review.json` 覆盖 1..N，`checked/source_compared/target_compared` 均为 true；`issues` 已清空或如实保留。
- [ ] notes、公式、图表/XLSX、媒体、`p:timing`、section 和隐藏状态守恒；图片比例与裁切未变。
- [ ] `audit` 退出码 0，`errors=[]`、`warnings=[]`、`unchecked_slides=[]`；仍有缺陷时保持 `partial`，未把技术通过当科学正确。
- [ ] 已对照原文核对主张、数字、单位、图号、限制与未报告项；未报告或无法辨认处没有被猜测补齐。

## 不要做

- 不要用默认新 PPT、新 theme 或同名源 layout 冒充指定模板，也不要只修封面/前几页而跳过中间页和尾页。
- 不要整页栅格化、拉伸图片、把字号压到不可读下限、自动缩字或删除内容来掩盖溢出。
- 不要编造论文页码、quote、XLSX 单元格或把示意图改成数据图、把他人工作写成自有结果。
- 不要未回读来源、未实际查看全部 PNG 就把状态写成 `complete`，也不要手改 `audit.json` 或重复循环修复。
- 不要在 `/app/output` 保留多个演示文稿，或让 LibreOffice/UNO 整册另存覆盖唯一终稿；源文件只读，不覆盖输入。
