# 接口与数据结构

以下命令中的 `$S` 是 Skill 安装目录，评测环境通常为 `/skills/weekly-skill`。所有命令均可在执行前用 `--help` 核对。

## 1. 发现输入并尽早保存 partial

```bash
python3 "$S/scripts/ppt_workflow.py" discover \
  --input /input --work /app/work --output /app/output
```

输入必须包含 `/input/case.json` 与 `/input/task.md`。`discover` 先原子写出 `/app/output/result.json`，再扫描材料。结果包含准确 `case_id` 和原 `output_contract` 的全部字段；支持对象 schema（`properties`）、`fields` 列表、字段映射或字段名列表。若字段枚举包含 `partial`，状态选择 `partial`。已有 `sources`/`uncertainty` 字段会被填充；不得新增合同外键。

`work/discovery.json` 保存输入文件 SHA-256、template/starting-deck 候选、约束字段原始 JSON 路径和题面相关行。约束候选不是推测缺失值的许可；冲突必须由 Agent 回读题面解决。交付 `sources` 中的相对路径默认以 case 输入目录为基准，并用合同允许的嵌套 `path_base` 等说明；不要让他人误按 `/app/output` 解析输入材料。

## 2. 新建规格

`deck-spec.json` 的主要结构如下。所有字段均以实际案例为准，不能用示例替代原文阅读。

```json
{
  "case_id": "actual-case-id",
  "title": "Presentation title",
  "template": "/input/template.pptx",
  "template_sha256": "actual-template-sha256",
  "constraints": {
    "audience": "frozen audience",
    "language": "en",
    "slide_count": 6,
    "total_seconds": 480,
    "target_software": "LibreOffice",
    "target_version": "actual required version"
  },
  "sources": [
    {"source_id": "paper1", "path": "/input/materials/paper.pdf", "sha256": "actual-source-sha256"}
  ],
  "slides": [
    {
      "slide_id": "s01",
      "layout": 0,
      "title": "One evidence-bounded page claim",
      "body": "Editable text\nSecond paragraph",
      "notes": "Explanation or transition not duplicating page text",
      "time_seconds": 45,
      "footer": "Source and precise location",
      "semantic_anchors": ["source-bound concept"],
      "evidence": [
        {"source_id": "paper1", "sha256": "actual-source-sha256", "locator": "PDF p. 2; Results", "quote": "Shortest sufficient original evidence"}
      ]
    }
  ]
}
```

`layout` 可以是实际模板中的唯一布局名或从 0 开始的索引。生成器要求模板含真实 master/layout/theme/placeholders 且不含既有页面；若已有页面，应走 `import-baseline`。它校验确切页数、总时长、源文件 hash、每页证据和备注。各页 `time_seconds` 之和必须等于 `total_seconds`，并始终标为规划估算。正文、chart、图片、表格、footer 和页码优先使用实际 slide size 与 placeholder 类型/几何：BODY/SUBTITLE 槽位优先承载正文，OBJECT/PICTURE 槽位承载视觉对象；双槽位分别占用；单槽位或只有图片槽位而无正文槽位时在自身边界内划分；没有任何内容槽位才按页面比例回退。

PDF 证据 locator 必须含且仅含一个 `PDF p. N`；`PDF p. 3-4`、`PDF p. 3/4` 等范围或列表会被拒绝。生成器回读该页并规范化 Unicode、连字符与空白后核对引文；分号式表格转录必须逐行匹配独立提取的单元格，错页或拼接的无源句子会被拒绝。

### 原生图表

在页对象中加入 `chart` 时，只允许已经由来源支持且任务允许重绘的数据：

```json
{
  "title": "Editable chart title",
  "categories": ["category A", "category B"],
  "series": [{"name": "series name", "values": [1.0, 2.0]}],
  "value_axis_title": "Source unit",
  "data_source_id": "paper1",
  "data_locator": "PDF p. 8; Table 3; named rows",
  "data_quote": "Original row/column values and units"
}
```

数值必须是有限数值，不能是字符串、占位曲线或凭印象补值。`data_source_id` 必须同时出现在该页 `evidence` 中（否则生成器直接拒绝，不留下半成品版本）。`data_locator` 的 PDF 页必须能独立提取出表格；每个 category 必须唯一匹配源行，每个 series 名必须唯一匹配源列，逐值核对均值单元格，同页错行、组别交换或 series 互换均拒绝。最终证据文件保留 source hash、定位、原引文、categories、逐系列数值以及实际源行列绑定。保存生成规格和脚本即保留重绘依据。

### 原图与原生表格

`image` 需要 `path`、`sha256`、`source_id`、`locator` 和 `caption`；生成器按原宽高比容纳，不拉伸。`table.rows` 可生成原生可编辑表格，但每个单元格仍须来自证据。只有位图时不得恢复成虚构矢量数据。

## 3. 新建或导入 starting deck

新建：

```bash
python3 "$S/scripts/ppt_workflow.py" generate \
  --spec /app/work/deck-spec.json --work /app/work --output /app/output
```

编辑/适配已有演示稿：

```bash
python3 "$S/scripts/ppt_workflow.py" import-baseline \
  --deck /input/starting-deck.pptx --spec /app/work/edit-spec.json \
  --work /app/work --output /app/output
```

`edit-spec.json` 使用相同 constraints/sources/slides 证据结构，并以 `starting_deck_sha256` 替代生成模板校验。每页 `slide_id` 和备注必须与起始稿实际 inventory 一致。导入只复制字节，不重建 PPTX；原 starting deck 必须保持不变。

## 4. 渲染、审计与验收

```bash
python3 "$S/scripts/ppt_workflow.py" render \
  --version v001 --work /app/work --output /app/output
python3 "$S/scripts/ppt_workflow.py" audit --version v001 --work /app/work
```

`render` 调用真实 LibreOffice 和 Poppler，生成 PDF、逐页 PNG、实际命令/exit code/耗时、实际引擎版本、PDF 字体与缺失字体清单。只有要求与实际的软件和版本一致时，`target_software_compatibility` 才为 `verified`；否则保留真实渲染但标为 `unverified`。

`audit` 检查页数、备注、证据文件、原生 graphic/chart 类型、特殊部件缺失、图片裁切后比例、渲染 hash 和字体。它不证明语义质量。Agent 必须查看全部页面 PNG，并回查证据。`review.json` 至少包含：

```json
{
  "reviewer": "actual reviewer",
  "all_pages_viewed": true,
  "evidence_checked": true,
  "page_reviews": [
    {"slide_id": "s01", "status": "pass", "checks": "Actual visual and evidence findings"}
  ]
}
```

页数必须与 deck 一致且每页均 pass，才可接受：

```bash
python3 "$S/scripts/ppt_workflow.py" review \
  --version v001 --review /app/work/review-v001.json --work /app/work
```

拒绝候选：

```bash
python3 "$S/scripts/ppt_workflow.py" review \
  --version v003 --reject --review /app/work/review-v003.json --work /app/work
```

## 5. 定向 patch

每个明确编辑指令创建一个 patch。`base_version` 必须是当前已验收 head；全 deck 和目标页 SHA-256 不一致时立即退出。示意结构：

```json
{
  "patch_id": "p001",
  "base_version": "v001",
  "base_sha256": "actual-full-deck-hash",
  "instruction": "Exact user instruction",
  "instruction_source": "user/case instruction path",
  "reason": "Scoped reason",
  "target_slide_ids": ["s04"],
  "expected_slide_hashes": {"s04": "actual-slide-xml-hash"},
  "effects": {"audience_change": false, "language_change": false, "reorder": false, "slide_count_change": false},
  "authorization": {"audience_change": false, "language_change": false, "reorder": false, "slide_count_change": false},
  "new_facts": false,
  "operations": [
    {"op": "replace_text", "slide_id": "s04", "object_name": "page-body", "old_text": "Exact original text", "new_text": "Source-conserving replacement", "evidence": []}
  ],
  "evidence_map": [
    {"slide_id": "s04", "semantic_anchors": ["preserved anchor"], "evidence": [], "speaker_notes": "Actual updated notes"}
  ]
}
```

实际提交 patch 前，`operations[*].evidence` 与 `evidence_map[*].evidence` 必须填入完整 source/hash/locator/quote 对象；上面空数组仅展示字段位置，不是可接受证据。支持：

- `replace_text`：保留文本形状、几何和样式，要求 `old_text` 完全匹配；用 `object_id` 或唯一 `object_name` 定位。
- `replace_notes`：修改该页现有 notes body；不重建其他页。
- `replace_chart_title`：修改原生 chart XML 标题，保留图表类型、cache 和嵌入工作簿。
- `move_slide`：仅当任务明确授权重排；同时由 Agent 更新讲述顺序、备注和内部引用。

```bash
python3 "$S/scripts/ppt_workflow.py" apply \
  --patch /app/work/p001.json --work /app/work --output /app/output
python3 "$S/scripts/ppt_workflow.py" render \
  --version v002 --work /app/work --output /app/output
python3 "$S/scripts/ppt_workflow.py" audit --version v002 --work /app/work
python3 "$S/scripts/render_diff.py" \
  --before /app/work/versions/v001/render/pages \
  --after /app/work/versions/v002/render/pages \
  --targets 4 --out /app/work/versions/v002/render-diff.json
```

编辑路径只改目标 OOXML 部件；非目标 slide、master/layout/theme、非目标 notes 和无关 chart/SmartArt/embedding/media 必须保持内容 hash 不变。像素 diff 使用任一 RGB 通道变化，非目标差异会被报告。它仍不能替代视觉与科学核验。

## 6. 回退与最终交付

```bash
python3 "$S/scripts/ppt_workflow.py" rollback \
  --to v002 --reason "Documented rejection reason" --work /app/work --output /app/output
python3 "$S/scripts/ppt_workflow.py" render \
  --version v004 --work /app/work --output /app/output
python3 "$S/scripts/ppt_workflow.py" audit --version v004 --work /app/work
```

回退目标必须已验收；恢复生成新的不可变版本、重算 diff，随后必须另执行 `render`/`audit`/`review` 重新验收，不能仅修改 change log。修正后 patch 应基于恢复 head。

最终 head 必须已验收，且 PDF/PNG 的 deck hash 必须一致：

```bash
python3 "$S/scripts/ppt_workflow.py" finalize \
  --version v005 --result-payload /app/work/result-payload.json \
  --work /app/work --output /app/output
```

`result-payload.json` 的顶层键必须与 `work/result-contract.json` 的 `result_keys` 完全一致。省略 `--result-payload` 时，仅接受 `/app/output/result.json` 已存在且键仍与合同完全一致。最终输出只保留一套 `presentation.pptx`、`presentation.pdf`、`slides/`、`evidence/`、`notes/`、`diff/`、版本/渲染/时间记录和 `result.json`；不会留下平行的 working final。`finalize` 后输出目录关闭，`apply`、`rollback`、`review` 会被拒绝；继续迭代须使用新的 work 目录。

## 7. 明确边界

- 目标 slide/object 不存在、old text 或 hash 不符：退出，不寻找相似对象。
- starting deck 缺少可写 notes body、需要新增/删除页、修改原生图表数值、替换共享媒体或重建 SmartArt/公式：当前定向编辑器不强行执行；保留可用产物并在合同允许字段中报告 `partial`/不确定性。
- 无 LibreOffice/Poppler 时保留 PPTX 和证据，但不声称 PDF/PNG 或目标软件验证通过。
- 技术检查不证明科学内容；无法查看最终 PNG 或无法回查证据时不得标记 accepted/complete。
- `finalize` 后 `state.final` 已固定，输出目录视为只读交付；任何新的修改都应在新 work 目录重新走合同与版本链。
