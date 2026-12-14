---
name: evidence-led-academic-ppt
description: >-
  将论文或科研材料组织为可编辑、可渲染、逐页可追溯的学术 PPT，或在已有 PPTX 上执行压缩、扩写、换听众/语言、图表标题与多轮回退等定向编辑。适用于存在真实 master/layout 模板，以及 edit/adapt 任务提供 starting deck 的场景；必须遵守冻结的听众、总时长和确切页数。不用于单纯论文精读、文献综述、无演示文件的学术写作、凭空科研绘图或整页截图替代编辑。
---

# 证据守恒的学术 PPT 生成与定向编辑

## 核心判断

先判断任务路线，再写页面：

- **generate**：没有 starting deck，且任务要求从材料和真实模板新建。使用实际 master/layout/placeholder、主题字体和色板。
- **edit/adapt**：题面或输入提供 starting deck。原稿是事实与版式基线；只能在副本上做对象级 OOXML patch，不得重新生成整册、用整页截图替代页面或覆盖母版。
- 同时存在时，以 starting deck 为准。模板不是重建既有稿的许可。

优先级依次是：指令正确执行与证据守恒；非目标页和母版/备注/特殊 Office 部件守恒；可比较、可恢复且唯一的最终版本；真实渲染和逐页语义核验；最后才是速度与视觉装饰。

## 立即执行：发现合同并保存可用 partial

设置 `$S` 为当前 Skill 目录（评测通常为 `/skills/weekly-skill`），先读 `/input/case.json`、`/input/task.md`、材料清单和实际模板/起始稿，再运行：

```bash
python3 "$S/scripts/ppt_workflow.py" discover \
  --input /input --work /app/work --output /app/output
```

该命令立即原子写出 `/app/output/result.json`：准确 `case_id`、原 `output_contract` 全部字段及合同允许的 `partial`。已有 `sources`/`uncertainty` 字段同步填入。之后原子更新；不得只把 partial 留在 work，也不得在闭合时增加合同外键。补充证据、diff 和版本记录使用独立文件。

从题面和 case 明确记录：任务路线、听众、语言、总时长、确切页数、模板、starting deck、目标软件/版本、完整来源及不确定性规则。脚本在 `discovery.json` 中给出原始字段路径；它标出的候选不代替 Agent 回读。冲突或缺失不得猜测，通用“任选一个方向”不能覆盖具体冻结任务。

## 先形成可用成稿，再做小步增强

运行预算为 64 请求、900 秒和有限响应上下文。按以下价值顺序工作：

1. 发现合同并保存 partial。
2. 阅读实际论文/数据，确定研究问题、方法、主要结果和限制，登记源文件 SHA-256。
3. 为每页写一个证据约束下的主张、语义锚点、来源定位、最短充分引文、备注和规划秒数；生成或导入可用 baseline。
4. 同步写出 working PPTX，再渲染、审查、验收。
5. 每个明确编辑指令只做一个可恢复 patch；先交付可用版本，再做有依据的小步修订。

不要在最后才生成 PPTX，不要展开整篇论文或重复制作大型中间清单。脚本命令与完整字段见 `references/interface.md`；最小示意见 `examples/minimal.md`。

## 内容与证据规则

- 每页只承担一个明确叙事角色，形成研究问题→方法→结果→限制的可讲顺序。按冻结听众调整详略，但不得自行改变听众、语言、页数或页序。
- 术语、数字、单位、上下标、图号、图注、统计含义与结论强度必须忠于原材料。自己结果与他人工作分开；不能把“无显著差异”改写为“等效”，也不能把观察/模拟结果升级为临床或现实因果建议。
- 每页主张、图表和备注新增事实都链接到实际 source SHA-256、PDF 页/XML 路径、图表号和最短充分原文。一个引文不能仅因包含某个数字就支持它；数字必须绑定正确行、列、组别和单位。
- 扩写只能展开已有来源支持的内容，不得增加新机理、新结果或参考文献。压缩保留原语义锚点；换听众/语言保留相同证据映射。原文未报告、无法辨认或相互矛盾时如实保留，不能静默选择或补齐。
- 备注提供解释、过渡和限制，不重复页面文字。重排被明确授权时，同步更新讲述顺序、上/下页过渡和内部引用。
- 每页时间必须合计到冻结总时长，并标为规划估算；无实际演练不得声称精确计时。内容量明显超出页面时长时，应压缩或报告冲突，不得擅自加页。

## generate：真实模板与素材性质

依据 `references/interface.md` 创建源绑定的 `deck-spec.json`，然后：

```bash
python3 "$S/scripts/ppt_workflow.py" generate \
  --spec /app/work/deck-spec.json --work /app/work --output /app/output
```

模板必须实际存在、hash 匹配并含真实 master/layout/theme/placeholders；生成器会检查确切页数、听众/语言/时长与 case 的一致性。不要从空白默认页冒充指定模板，也不要把预制正式答案当作生成。

图表按素材性质处理：

- 有合法数据且任务允许重绘时，才从同一份数据生成原生可编辑 chart/table；保留精确数据定位、原引文、categories、逐系列数值和生成规格/脚本。
- 只有原图或位图时，保留原图 hash 并等比缩放/裁切；不得按印象造数、插入占位图或生成替代曲线。
- 不为追求视觉效果栅格化文本、公式、原生 chart 或 SmartArt。

## edit/adapt：导入真实 starting deck，不重建

先准备与实际 inventory 相符的 `edit-spec.json`，再逐字节导入：

```bash
python3 "$S/scripts/ppt_workflow.py" import-baseline \
  --deck /input/starting-deck.pptx --spec /app/work/edit-spec.json \
  --work /app/work --output /app/output
```

用 inventory 中的稳定 `slide_id`、presentation `sldId`、slide part、对象 `object_id`/唯一名称和源文件 hash 定位。目标页不存在、全 deck/目标页前置 hash 不符、原文字不符或对象不唯一时必须中止，不能寻找“看起来相似”的页面。

每个 patch 记录指令原文与来源、原因、目标、修改前后内容、前置/后置 deck hash、实际变更部件和验证状态。声明 `effects` 与 `authorization`；未明确授权的听众、语言、重排和页数变化会被拒绝。每个目标页必须同时给出保留的 `semantic_anchors` 与完整 `evidence_map`。

支持 `replace_text`、`replace_notes`、`replace_chart_title`，以及明确授权后的 `move_slide`。例如：

```bash
python3 "$S/scripts/ppt_workflow.py" apply \
  --patch /app/work/p001.json --work /app/work --output /app/output
```

编辑器直接改目标 slide/notes/chart XML，其余 ZIP 部件按内容保留。原生 chart 标题编辑不得替换 chart 类型或嵌入数据；非目标 chart/SmartArt/公式/OLE/media/notes 和 master/layout/theme 不得改变。缺少 notes body、要求修改原生图表数据、增删页或重建特殊部件时，不强行用整册另存实现；保留可用版本并报告 partial/限制。

## 每个版本都必须真实渲染和审查

```bash
python3 "$S/scripts/ppt_workflow.py" render \
  --version v002 --work /app/work --output /app/output
python3 "$S/scripts/ppt_workflow.py" audit --version v002 --work /app/work
python3 "$S/scripts/render_diff.py" \
  --before /app/work/versions/v001/render/pages \
  --after /app/work/versions/v002/render/pages \
  --targets 4 --out /app/work/versions/v002/render-diff.json
```

记录 case 要求版本和实际 Office/LibreOffice 版本。只有一致时才声明目标版本验证通过；不一致时保留真实 PDF/PNG，但在合同允许字段标为 unverified/partial。没有真实引擎时不得伪造预览。

逐页检查最终所有 PNG；修改页做前后渲染 diff，非修改页检查 OOXML 和像素变化。检查页数、对象可编辑性、文本/备注、图例与数字、图号/图注、字体/符号、模板槽位、页脚页码、裁切/拉伸和导出引擎。技术可打开不等于科学正确，audit 通过也不等于视觉或语义验收。

实际查看和回查后写 `review.json`；只有全部页 pass 才能接受：

```bash
python3 "$S/scripts/ppt_workflow.py" review \
  --version v002 --review /app/work/review-v002.json --work /app/work
```

发现问题则 `--reject`，保留失败版本和原因，不得伪称通过。后续 patch 只能从已验收 head 出发。

## 不可变版本、回退和唯一 final

版本链为 baseline→每个明确 patch 的候选→验收后的 final。每个版本保存 PPTX、inventory、证据、备注和适用时的 patch/diff/review/render/audit；deck 不可变且带代码 hash。

```bash
python3 "$S/scripts/ppt_workflow.py" rollback \
  --to v002 --reason "actual rejection reason" --work /app/work --output /app/output
```

回退只能到已验收版本，会创建新的恢复版本并重新渲染；必须重算前后 diff、确认恢复 hash 和 final 指针，不能用 change log 冒充可恢复性。修正版基于恢复 head 新建 patch。

最终闭合：

```bash
python3 "$S/scripts/ppt_workflow.py" finalize \
  --version v005 --result-payload /app/work/result-payload.json \
  --work /app/work --output /app/output
```

`result-payload.json` 必须恰好包含原合同键。finalize 只接受当前已验收 head，验证 PDF/PNG 属于同一 deck hash，并移除平行 working final。交付 `/app/output/presentation.pptx`、`presentation.pdf`、`slides/`、`evidence/`、`notes/`、`diff/`、版本/渲染/时间记录和最终 `result.json`。

## 依赖与失败处置

- Python 3；编辑路径需要 `lxml`。新建另需 `python-pptx==1.0.2`、Pillow；像素 diff 需要 Pillow。缺失时先检查导入，允许联网再用 `python3 -m pip install python-pptx==1.0.2 lxml Pillow`，失败则保留 partial。
- 渲染需要 LibreOffice、Poppler（`pdftoppm`、`pdfinfo`、`pdffonts`）和 fontconfig（`fc-list`）。缺字体或目标版本不一致必须报告，不能把替代字体当作原字体验证。
- 缺材料、缺图、位图无法取数、模板槽位不足、目标对象缺失、hash 变化、导出失败、内容溢出和无法完成视觉/证据核验分别记录；保留实际可用文件，不编造完成状态。
- 当前边界：不支持在无 notes body 的起始页安全新增备注，不支持定向修改原生图表数据或重建 SmartArt/公式。这些需求应明确标为 partial，而不是破坏整册兼容性。
