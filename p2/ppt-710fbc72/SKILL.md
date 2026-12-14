---
name: scientific-slide-template-adapter
description: 将既有学术源稿全册适配到指定 PPTX/POTX master/layout/theme，并保留论文证据、备注、原生图表和可编辑对象时使用；也适用于论文/材料、starting deck 与目标模板共同给出的格式迁移。不要用于单纯论文写作、PDF 信息抽取或没有指定模板关系的装饰性美化。
---

# 学术 PPT 全册模板适配

## 目标与不可让渡约束

交付真实继承指定 `slide → slideLayout → slideMaster → theme` 的可编辑全册，而非外观相似的新默认 PPT。科学主张、数字、单位、图号、图表性质、备注、限制及未报告项优先于装饰和速度。禁止只处理封面/前几页、整页栅格化、任意拉伸图片或靠不可读小字掩盖溢出。

先读 `/input/case.json`、`/input/task.md` 和全部实际材料。冻结并复核听众、总时长、确切页数、特殊页、隐藏页、来源和不确定性规则。没有实际演练时，逐页时间只能标为估算。平台预算为 64 请求、900 秒和单次 16384 tokens：先保存可编辑全册及 early partial，再针对实测缺陷精修。

详细方法见 `references/method.md`；完整命令、计划和合同规则见 `references/interface.md`。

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

若文件名歧义，根据 case 与实际 OOXML 内容确认两者，不按词法顺序猜。目标没有 layout 时报告阻塞或 partial，不切换默认模板。

### 2. 立即建立动态结果并形成全册初版

将命令中的占位路径替换为实际路径：

```bash
python3 "$S/scripts/ppt_adapt.py" run \
  --case /input/case.json --task /input/task.md \
  --source /input/ACTUAL_SOURCE.pptx --template /input/ACTUAL_TARGET.pptx \
  --work /app/work --output /app/output --skip-render
```

`run` 在读取合同后立即把 `partial` 写入 `/app/output/result.json`，再复制输入、盘点并适配所有源页。不得只把 early partial 留在 work。检查 `page-records.json` 确认所有页都有目标 layout/master/theme，后续页没有遗漏。

### 3. 复核科学主线、证据和槽位计划

阅读实际论文/材料、源页文字与备注，建立研究问题—方法—结果—限制的页级关系。模板迁移不得改变论断强度、将他人工作写成自有结果、将示意图改成数据图，或删去未报告项。

编辑 `/app/work/adaptation_plan.json`：

- 固定 `audience`、`total_minutes`、`exact_slide_count`，使其与 case 一致。
- 用 `slide_layout_map` 明确每页目标 layout；必要时用 `shape_placeholder_map` 按源 shape ID/name 指定槽位。
- 一个目标槽只接收一个对象。缺槽时先选目标已有兼容 layout；仍不足则保留独立可编辑形状，并在 `deviations` 写明理由。
- 为每页补 `page_evidence`：使用最小充分的论文页/图/表、源 slide/shape、chart cache、XLSX 单元格、媒体或 notesSlide 定位。不要只给不含该主张的标签或整篇论文。
- 保留项目符号、数学符号、上下标、图注和来源备注。调整信息密度不能删除题目要求的内容。

### 4. 全册适配、真实导出并重新打开

```bash
python3 "$S/scripts/ppt_adapt.py" run \
  --case /input/case.json --task /input/task.md \
  --source /input/ACTUAL_SOURCE.pptx --template /input/ACTUAL_TARGET.pptx \
  --work /app/work --output /app/output --engine libreoffice
```

脚本从目标模板包创建终稿，递归保留图表、工作簿、SmartArt、OLE、媒体、公式、备注、动画及关系。普通依赖须字节守恒；`.rels` 做 ID/Type/Target 语义对账。不要让高层 PPT 库或 LibreOffice 整册另存唯一终稿。

文本先重排、换行、归一间距，再在不越过 case 下限的范围内设置可审计字号；字体族和绝对文字颜色不得无说明残留源硬编码。图注/坐标标签不能误占正文槽。图片保持源宽高比与裁切，图例、坐标轴、panel 和数值必须可读。

检查 `render-manifest.json` 的真实命令、退出码、LibreOffice/Poppler 版本、PDF 页数、全部 PNG、字体匹配和文件哈希。旧 PDF/PNG 与当前 PPTX 哈希不一致时必须重导出。字体回退只记录实测，不能承诺换机版式不变。

### 5. 对特殊对象作真实编辑验证

若源稿实际含原生图表、SmartArt、公式或 OLE，优先用可用 Office 工具在测试副本上打开、小改、保存、重开并检查类型和嵌入数据。不能用“part 仍存在”代替编辑兼容性。没有相应工具或往返丢失部件时，将具体对象和限制写入 uncertainty，并保持 partial。

LibreOffice 24.2.7.2 的本 Skill 开发实测中，原生图表可编辑，但 UNO `storeAsURL` 会丢失内嵌 XLSX；因此 LibreOffice 仅作为本流程导出器，不能声称其往返保留工作簿。

### 6. 实际查看全部终稿页

逐页打开 `/app/output/png/slide-NN.png`，对照源稿、目标 layout 和可用模板示例，覆盖封面、中间、尾部、长标题、多图、表格和缺槽页。检查：

- 每页目标继承、页数、隐藏状态、备注和科学关系；
- 文本/元素重叠、裁切、溢出、字号和对比度；
- 图片比例、图例/坐标轴/panel、图号与正文引用；
- 页脚页码、模板缓存日期、PDF/PNG 同步及字体替换。

将全部未检查页明确列出。为每页写 `checked`、`source_compared`、`target_compared`、`issues`，保存 `/app/work/visual-review.json`；格式见 `references/interface.md`。目标没有某类示例截图时，可对照其 layout/master/theme XML，并在 notes 限定比较依据。

### 7. 重开审计并诚实闭合

```bash
python3 "$S/scripts/ppt_adapt.py" audit \
  --case /input/case.json \
  --source /input/ACTUAL_SOURCE.pptx --template /input/ACTUAL_TARGET.pptx \
  --work /app/work --output /app/output \
  --visual-review /app/work/visual-review.json
```

审计重新计算当前包内容，不信任早先自报结果。结构错误返回非零；适配告警、未解决视觉问题、缺证据或未检查页均使状态保持 `partial`。修复真实缺陷后重跑相关全流程，而不是直接改状态。

`result.json` 必须含准确 `case_id` 和原 `output_contract` 全部字段。除 Harbor 强制的 `case_id` 外，不向闭合合同增加键；PPT/PDF/PNG、页级继承/偏差/证据、status/sources/uncertainty/change_records 只写合同允许位置，其他诊断放独立过程文件。若上游合同与强制 `case_id` 冲突，记录冲突并保留 partial，不伪造合规。

最终至少保留 `final.pptx`、`final.pdf`、全页 PNG、`page-records.json`、`dependency-reconciliation.json`、`render-manifest.json`、`audit.json`、`visual-review.json`、`version.json` 和 `result.json`。技术检查通过不替代科学内容与视觉质量验收。
