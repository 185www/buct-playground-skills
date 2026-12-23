---
name: evidence-led-academic-ppt
description: >-
  将论文或科研材料组织为可编辑、可渲染、逐页可追溯的学术 PPT，或在已有 PPTX 上执行压缩、扩写、换听众/语言、图表标题与多轮回退等定向编辑。用于输入含真实 master/layout 模板并冻结听众、语言、总时长、确切页数的 generate 任务，或提供 starting deck 的 edit/adapt 任务。不用于单纯论文精读、文献综述、无演示文件的学术写作、凭空科研绘图、整页截图或整册重建替代局部编辑、无真实模板的普通幻灯片美化。
---

# 证据守恒的学术 PPT 生成与定向编辑

把科研材料做成可讲、可编辑、可导出、每页能回到原文的演示稿；编辑任务只做对象级修改，不重建整册。

## 先看这里：硬约束

1. **先保存 partial**：任何耗时工作前，`discover` 必须已原子写出 `result.json`，且只含原 `output_contract` 键。
2. **合同冻结**：听众、语言、总时长、确切页数、页序与目标软件/版本来自实际 case/task，不得猜测、改写或擅自加页；只做明确授权的重排。
3. **证据逐页绑定**：每页主张、图表、备注与新增事实都回到实际 source SHA-256、精确 locator 和最短充分原文；PDF 只允许单页 `PDF p. N`，不得推断、补造或按印象取整。
4. **两条路线不混用**：有 starting deck 就走 `import-baseline` 与对象级 patch，不重新生成整册、不用整页截图、不改母版/布局/主题/非目标部件。
5. **交付前真实闭合**：每个版本必须真实渲染并逐页查看；最终 PDF/PNG 必须属于所交付 PPTX；`finalize` 后输出目录关闭，不再修改。

设置 `$S` 为当前 Skill 目录（评测通常为 `/skills/weekly-skill`）。最短路径是立即写出可用 partial：

```bash
export S=/skills/weekly-skill
python3 "$S/scripts/ppt_workflow.py" discover \
  --input /input --work /app/work --output /app/output
```

通过条件：`/app/output/result.json` 已出现，`status` 为合同允许的 `partial`，`work/discovery.json` 列出输入 hash 与约束候选。失败时先修 `/input/case.json` 或输入路径，不要手写结果绕过合同。

优先级：指令正确与证据守恒 > 非目标对象/母版/备注守恒 > 可恢复且唯一的版本 > 真实渲染与逐页语义核验 > 速度与装饰。命令与完整字段见 `references/interface.md`，最小示意见 `examples/minimal.md`。

## 工作流

1. **发现合同并保存 partial**
   - 命令：上面的 `discover`。
   - 读：`/input/case.json`、`/input/task.md`、材料清单、`work/discovery.json`；记录路线、听众、语言、总时长、确切页数、模板/起始稿、目标软件/版本、完整来源与不确定性规则。
   - 通过：候选约束与题面一致，`case_id` 与原合同键准确；冲突或缺失由 Agent 回读题面。
   - 失败：冲突/缺失不得猜测；保留 partial，在合同允许字段写明不确定性。

2. **选择路线并读取真实材料**
   - 无 starting deck 且要求从真实模板新建 → generate；输入提供 starting deck → edit/adapt；两者同时存在以 starting deck 为准。
   - 读实际 PDF/图/数据/模板，登记源文件 SHA-256；检查模板确有 master/layout/theme/placeholders，或起始稿 inventory 含稳定 `slide_id`、对象 ID/名称和 hash。
   - 失败：模板是空白默认页、起始稿被改动、材料缺失或位图无法取数时，保留 partial 并说明，不造替代材料。

3. **生成或导入 baseline**
   - generate：按 `references/interface.md` 写源绑定 `deck-spec.json`，再 `generate --spec ...`。
   - edit/adapt：按实际 inventory 写 `edit-spec.json`，再 `import-baseline --deck ... --spec ...`；只复制字节，不重建。
   - 读：`versions/v001/{inventory.json,evidence/,notes/}`（generate 另有 `layout-geometry.json`）与 `work/sources.json`。
   - 通过：确切页数/时长/证据/备注校验通过，版本不可变且带代码 hash。
   - 失败：脚本以非零退出码中止；保留已有 partial，不创建半成品版本。

4. **渲染、技术审计与差异**
   - 命令：`render --version v001` → `audit --version v001`；编辑路线再跑 `scripts/render_diff.py --before ... --after ...`。
   - 读：`render-manifest.json`、`audit.json`、`diff.json`、实际 PDF/PNG、字体清单。
   - 通过：页数与 PNG 一致、deck/render hash 一致、无缺失字体与越界/拉伸；目标软件兼容为 `verified`，否则标 `unverified` 并保留真实渲染。
   - 失败：无 LibreOffice/Poppler 时保留 PPTX 与证据，不伪造预览；audit 失败先看 `errors` 修复再重跑。

5. **逐页视觉与证据验收**
   - 实际查看全部页面 PNG，回查 PDF/表格/原图与 notes，写 `review.json`；`review --version ... --review ...`。
   - 通过：`page_reviews` 恰好覆盖每个实际 `slide_id` 各一次且全部 `pass`，`all_pages_viewed` 与 `evidence_checked` 为真。
   - 失败：发现问题用 `review --reject` 保留候选与原因；修正后从已验收 head 重新开始。技术通过不等于科学正确。

6. **定向 patch（仅 edit/adapt）**
   - 每个明确指令一个 patch：`base_version` 必须是当前已验收 head，给出全 deck hash、目标 slide hash、精确 `old_text`、`effects`/`authorization` 与完整 `evidence_map`；再 `apply --patch ...`。
   - 读：`versions/vNNN/{patch.json,diff.json,change-record.json,evidence/}`。
   - 通过：仅声明目标部件变化，非目标 slide/master/layout/theme/chart/SmartArt/embedding/media 保持；版本链新增不可变候选。
   - 失败：hash/old_text/对象/证据/授权不符即退出，不寻找相似对象；不能执行的需求保留 partial/限制。

7. **回退与恢复**
   - 命令：`rollback --to vNNN --reason "..."`；随后对恢复版本重新 `render`、`audit`、查看与 `review`。
   - 通过：目标必须已验收；恢复版本字节等于目标 hash，重新计算 diff，随后重新验收。
   - 失败：目标未验收或已是 head 时拒绝；不能用 change log 冒充可恢复性。

8. **最终闭合**
   - 命令：`finalize --version vNNN --result-payload /app/work/result-payload.json`；`result-payload.json` 顶层键必须恰好等于原合同键。
   - 读：`/app/output/{presentation.pptx,presentation.pdf,slides/,evidence/,notes/,diff/,version-record.json,render-report.json,final-version.json,result.json}`。
   - 通过：唯一已验收 head，PDF/PNG 实际 hash 与 manifest 一致，无 `working.*` 平行 final，`state.final` 与 `final-version.json` 指向同一版本。
   - 失败：省略 `--result-payload` 时仅接受已存在且键符合合同的 `result.json`；闭合后禁止 rollback/apply/review 修改，需继续迭代时用新 work 目录。

## 内容与证据规则

- 每页只承担一个叙事角色，按研究问题→方法→结果→限制组织；术语、数字、单位、上下标、图号、图注、统计含义和结论强度忠于原文。自己结果与他人工作分开；不得把“无显著差异”写成“等效”或把观察/模拟升级为因果建议。
- 每个新增事实回到 source SHA-256、单页 locator 与最短充分原文。PDF locator 含范围或列表（如 `PDF p. 3-4`）会被拒绝；生成器在规范化 Unicode、连字符和空白后回读声明页，错页或拼接句子会被拒绝。
- 表格逐行转录只有在独立提取的行列、组名、数值与 P 值全部匹配时才兼容。原生 chart 的每个 category/series 必须唯一绑定到 PDF 表格的实际行/列，均值单元格逐值核对；chart 的 `data_source_id` 必须同时出现在该页 `evidence` 中。
- 扩写只展开已有来源支持的内容；压缩保留语义锚点；换听众/语言保持同一证据映射。未报告、无法辨认或矛盾之处如实保留。
- 备注提供解释、过渡与限制，不复述页面文字；规划秒数之和等于冻结总时长，标为估算而非演练计时。

## generate：模板与素材

模板必须真实存在、hash 匹配并含真实 master/layout/theme/placeholders，而且不含既有页面；规格校验确切页数、听众/语言/时长、源 hash、逐页证据与备注。生成器使用实际 slide size 与 placeholder 类型/几何：优先以 BODY/SUBTITLE 槽位承载正文、OBJECT/PICTURE 槽位承载视觉对象；双槽位分别占用；单槽位或无正文槽位时在自身边界内划分；没有任何内容槽位才按页面比例回退。footer 与页码复用真实模板槽位。

- 有合法数据且允许重绘时才生成原生可编辑 chart/table，并保留精确数据定位、原引文、categories、逐系列数值与绑定记录。
- 只有原图或位图时保留 hash 并等比容纳，不拉伸、不造数、不放占位图或替代曲线。
- 不栅格化文本、公式、原生 chart 或 SmartArt 来追求视觉效果。

## edit/adapt：守恒与权限

用 inventory 的稳定 `slide_id`、presentation `sldId`、slide part、对象 ID/唯一名称和源 hash 定位。支持 `replace_text`、`replace_notes`、`replace_chart_title` 与明确授权后的 `move_slide`。非目标 slide、notes、chart/SmartArt/公式/OLE/media、master/layout/theme 必须保持内容 hash。缺少 notes body、修改原生图表数据、增删页或重建特殊部件不强行执行，保留可用版本并报告 partial。

## 常见失败与处理

| 症状 | 原因 | 处理 |
|---|---|---|
| `Frozen audience/language/version mismatch`、页数或时长不符 | 规格与 case 冻结约束冲突 | 回读 case/task 改正规格；不得改约束或加页来迁就内容 |
| `PDF locator must point to one page` / `quote is not supported` | locator 为多页范围，或引文不在声明页 | 改为一个 `PDF p. N` 并核对原文；跨页句拆成单页最短充分引文 |
| `chart ... do not have one unambiguous source row/column binding` | 同页错行、组别交换、series 列歧义或表不可提取 | 逐单元格核对 PDF 表格行/列；扫描位图或跨页表保留 partial，不静默放过 |
| `chart data_source_id must also appear in the slide evidence map` | 图表数据源未列入该页证据 | 把该 source 的 hash/locator/quote 加入 `evidence` |
| `Source hash mismatch` / `Starting deck ... differs` | 输入材料或起始稿被改动 | 恢复原文件到冻结版本并核对 SHA-256；不要更新 hash 掩盖变化 |
| `Target object not found` / `old text mismatch` / `Precondition hash mismatch` | 对象、文本或前置版本不符 | 重新读取当前已验收 head 的 inventory，按准确 ID/名称/原文重建 patch |
| `Non-target slide changed` / `not allowed on edit path` | 操作波及非目标页或改母版/布局/主题 | 缩小 patch 到声明目标；需要整册变化时改为明确授权的重新生成路线 |
| `Requested fonts unavailable` / `audit failed` | 系统缺字体、渲染不属于当前 deck 或版式越界 | 安装/指定可用字体并重渲染；保留真实 PDF/PNG，不把替代字体当验证通过 |
| `Review ...` 拒绝重复/缺失页或非 pass | 评审未逐页覆盖实际 `slide_id` 或存在失败页 | 实际查看每页并修正；失败候选保留，必要时 rollback |
| `finalize ... finalized as vNNN` / `contract-matching result.json` | 闭合后继续改版本，或缺合同结果 | 用新 work 目录继续迭代；补 `--result-payload` 或符合合同的 `result.json` |
| 内容塞满、文字溢出或加页冲动 | 把摘要/段落整段搬入页面 | 压缩为一条主张与证据锚点；不得擅自改变页数，冲突写入不确定性 |

## 收尾检查清单

- [ ] `/app/output/result.json` 的键与 `result-contract.json` 的 `result_keys` 完全一致，`case_id` 正确，状态与不确定性如实。
- [ ] 页数、页序、每页叙事角色、备注、规划时长等于冻结任务；无未经授权的听众/语言/页序变化。
- [ ] 每页 `evidence/*.json` 有 source hash、单页 locator、最短充分引文与语义锚点；chart 有逐行/逐列绑定，原图有 hash 与定位。
- [ ] 每条数字、单位、图号、图注和统计表述已回查原文；未报告或矛盾之处保留说明。
- [ ] `presentation.pptx` 可编辑，原生 chart/表格/图片关系与嵌入工作簿仍在；非目标部件与母版/布局未改。
- [ ] `presentation.pdf`、`slides/page-*.png` 与 `render-report.json` 的 hash 一致，全部页面已实际查看。
- [ ] 字体检查无缺失；目标软件/版本一致为 `verified`，否则已标 `unverified` 并保留真实渲染。
- [ ] 版本链含每个明确修改、拒绝与回退记录；`final-version.json` 与 `state.final`、唯一 head 一致，无 `working.*` 残留。
- [ ] 确认检查通过不等于科学正确：仍须人工/独立抽查证据与页面质量并写明评审者与限制。

## 不要做

- 不要先读完整篇论文或生成大清单再动手；先 `discover` 保存 partial，再按价值增量推进。
- 不要猜测缺失的听众、语言、时长、页数、模板或起始稿，也不要为了让页面好看而加页、改页序或换模板。
- 不要把摘要/段落整段塞进文本框、用整页截图替代可编辑对象、按印象造数或放占位图/扫描图取数。
- 不要在编辑路线重建整册、另存覆盖母版/布局/主题、改动非目标 chart/embedding/notes，或用相似对象替代精确 old_text。
- 不要把 PDF/PNG 旧渲染、`working.*` 或旧版本冒充分交付；不要声称技术 audit、review 全绿或检查器通过等于科学正确。

## 依赖与边界

- Python 3；编辑路径需 `lxml`。新建另需 `python-pptx==1.0.2`、Pillow；PDF 引文/表格回读需 `PyMuPDF==1.26.7`；像素 diff 需 Pillow。缺依赖先检查导入，允许联网时安装；失败则保留 partial，不跳过证据校验。
- 渲染需 LibreOffice、Poppler（`pdftoppm`、`pdfinfo`、`pdffonts`）与 fontconfig（`fc-list`）。缺字体或版本不一致必须报告。
- 不支持在无 notes body 的起始页新增备注、定向修改原生图表数据、重建 SmartArt/公式；这些需求保留 partial，不破坏整册兼容性。
- 仅实测 LibreOffice 24.2.7.2；未声明 Microsoft PowerPoint 兼容。规划时间不是演练测量。闭幕后输出目录只读；继续迭代请使用新 work 目录。
