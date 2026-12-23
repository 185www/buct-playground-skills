# 证据清单与 storyboard 规范

## 1. 先独立盘点，再决定页序

`evidence-ledger.md` 必须来自对实际全文、图表、公式和限制的独立阅读，而不是从已有幻灯片反推。记录研究问题、方法、本文结果、他人结果、比较条件、示意图、局限、未报告项和原文内部冲突。每项给出物理 PDF 页码或明确 XML XPath。覆盖分母来自这份原文清单。

对每项主要实验、消融和方法子组件，在 ledger 中标记“采用 / 暂缓及理由”。页面讨论某个超参数或设计选择时，若论文提供直接消融，应优先纳入该证据；若因时长暂缓，不得把设计选择讲成已被本页验证。讨论 recurrence-free/convolution-free 序列建模时，必须评估位置/顺序信息是否需要解释，不能因篇幅直接漏掉。

随后创建 `/app/work/storyboard.json`。脚本验证科学内容和确定性约束，但不替 Agent 生成论文结论。

## 2. 独立覆盖清单与分页决策

`/app/work/source-coverage.json` 必须在 slides 之前从原文独立编写，不能由 evidence map 或页序反向生成。根对象包含 `schema_version=1.0`、准确 `case_id`、`search_scope`、`items` 和 `absent_category_rationale`。`search_scope` 记录实际阅读范围和来源；若主要实验、消融、模型变体、关键方法组件任一类在全文中不存在，必须在 `absent_category_rationale` 对该类给出有检索范围的理由。

每个 item 同时是可直接绑定的 source evidence，结构为：

```json
{
  "coverage_id": "C_DIRECT_COMPONENT_TEST",
  "evidence_id": "CE_DIRECT_COMPONENT_TEST",
  "kind": "primary_experiment|ablation|model_variant|method_component（四选一）",
  "requirement": "core|selective",
  "evidence_form": "仅 ablation 必填：quantitative|qualitative",
  "direct_comparison": {
    "comment": "仅 core quantitative ablation 必填；selective 或 qualitative 不需要",
    "metric": "source-reported metric",
    "reference_value": "direct reference-row value",
    "treatment_value": "direct treatment-row value",
    "condition_terms": ["actual data split", "actual comparison condition"]
  },
  "label": "source-derived item name",
  "source_id": "paper",
  "classification": "paper_result",
  "topic": "result",
  "pdf_page": 1,
  "section": "actual section",
  "table": "actual table if applicable",
  "quote": "minimal exact contiguous source quote",
  "scope_terms": ["visible variant, negation or condition required for this item"],
  "source_asset": {
    "kind": "original_table_row",
    "source_id": "paper",
    "pdf_page": 1,
    "table": "same actual table",
    "locator": "human-readable row/figure/section asset locator"
  }
}
```

`core` 表示支撑本题主线所必需的独立项，必须上页；`selective` 表示可因听众、时长或叙事相关性暂缓的项。不得在 storyboard 中把 core 改写成 selective 来规避覆盖。独立 `evidence_id` 不得与常规 `evidence_inventory` 重复，可被标题、claim、item、visual 或表格行直接绑定；其引文、数值、单位、物理页和图表标签接受与常规证据相同的源文复核。

所有 ablation 必须声明 `evidence_form`。core 定量消融另需 `direct_comparison`：采用时，其 `metric/reference_value/treatment_value/condition_terms` 必须在 `content_ids` 的合并可见文本中出现，数据划分、参照/处理直接行值和实验条件不能只写“优于/降低若干”而缺失。相应内容仍须绑定能支持各数值和条件的实际证据；若使用可编辑表格，继续提供逐行 `row_evidence_ids`。定性 core 消融不伪造数值；selective 暂缓合法，但不得借暂缓删除主线所需 core 证据。

storyboard 根级以实际文件路径和 SHA-256 绑定清单，并记录全部选择性暂缓：

```json
{
  "source_coverage": {"path": "source-coverage.json", "sha256": "actual-64-hex"},
  "coverage_deferrals": [{
    "coverage_id": "C_SELECTIVE_ITEM",
    "reason_code": "time_budget|audience_relevance|redundant_with_adopted|not_central_to_research_question|source_unreadable|other",
    "reason": "Specific reason of at least 20 normalized characters",
    "impact": "Claim scope that remains unsupported because of this omission"
  }]
}
```

每页必须有 `coverage_adoptions`（可为空数组）：

```json
"coverage_adoptions": [{
  "coverage_id": "C_DIRECT_COMPONENT_TEST",
  "content_ids": ["claim", "Sxx-I01", "Sxx-V01"],
  "visible_scope_terms": ["same terms as the independent evidence"]
}]
```

`content_ids` 只能指向当前页可见 title/claim/item/visual，不得只指 note。绑定内容必须引用该独立 `evidence_id`，并显式显示全部 `scope_terms`。同一 coverage item 可在一个主分页位置采用；其他页仍可引用同一证据提供上下文，但不能重复声明主采用决策。所有独立项必须在采用与暂缓之间恰好决策一次。`prepare` 在 evidence map 的每页写出来源资产、来源定位和可见限定语，并在根级保存独立分母与暂缓理由；另保存 `source-coverage.snapshot.json`。

## 3. 根对象与冻结约束

```json
{
  "schema_version": "1.0",
  "case_id": "actual-case-id",
  "frozen": {
    "audience": "actual audience",
    "total_minutes": 12,
    "slide_count": 8,
    "timing_basis": "planning_estimate_not_rehearsed",
    "target_software": {"name": "Microsoft PowerPoint", "version": "Microsoft 365"},
    "constraint_sources": ["case.json#/audience", "case.json#/total_minutes", "case.json#/slide_count"]
  },
  "sources": {
    "paper": {"path": "paper/article.pdf", "sha256": "actual-64-hex-sha256"}
  },
  "source_coverage": {"path": "source-coverage.json", "sha256": "actual-independent-file-sha256"},
  "coverage_deferrals": [],
  "evidence_inventory": [],
  "slides": [],
  "allow_slide_add_remove": false
}
```

听众、总时长、精确页数和目标软件必须与 case/task 一致。时间按页分配且不得超总时长；它始终是 `planning_estimate_not_rehearsed`，不是排练测量。默认禁止增删原 starting deck 页面，只有 case/task 明确允许时才设置 `allow_slide_add_remove=true`。

## 4. 最小充分证据

每条 evidence 包含：

```json
{
  "evidence_id": "E_RESULT_ROW",
  "source_id": "paper",
  "classification": "paper_result",
  "topic": "result",
  "pdf_page": 8,
  "section": "6.1",
  "table": "Table 2",
  "quote": "exact contiguous text after Unicode/whitespace normalization",
  "conditions": "dataset, comparator, model variant, units or scope"
}
```

- `classification`：`paper_method`、`paper_result`、`other_work`、`schematic`、`limitation`、`metadata`、`unreported`。
- `topic`：`problem`、`method`、`result`、`comparison`、`limitation`，四类都必须在主清单中出现。
- `pdf_page` 是从 1 开始的物理页，不是印刷页码；XML 使用带 namespace 的 XPath。
- 引文必须在该页/该 XPath 内连续出现，并能独立支持所绑定内容。不得用整页碰巧出现的另一行数字代替本行证据。
- 数值和“数值＋单位”按最小引文及图表/章节结构标签检查。比如 `3.5 days` 不会因页面另有 `3.5` 或字母 `m` 而通过。
- 图号、表号与正文引用双向核对；示意图不能标成实验结果，他人结果必须保留归属。
- `unreported` 只能说明在明确检索范围内未找到，不得变成领域或文献全称否定。
- 模型配置、数据集、比较对象、时间和单位都要保持范围。base/big、WSJ-only/semi-supervised 等变体不得混用。
- 原文使用 suspect、may、proposed 等假设或限定措辞时，可见 claim 不得改写成已证实机制；notes 对公式、视觉和证据定位的描述必须与页面实际存在的对象一致。
- 对必须显式显示的范围，在 evidence 中添加 `scope_terms`，例如 `\"scope_terms\":[\"base\"]`。任何绑定该证据的标题、claim、bullet、图注或 note 若省略 `base`，会以 `evidence.scope_mismatch` 失败。不要只在讲稿或 conditions 中隐藏变体。

## 5. 页面与内容项

```json
{
  "slide_id": "S03",
  "layout": "Evidence Content",
  "narrative_role": "method",
  "title": "One defensible claim",
  "title_evidence_ids": ["E_METHOD"],
  "claim": "A scoped claim, not a paragraph",
  "claim_evidence_ids": ["E_METHOD"],
  "duration_seconds": 100,
  "items": [
    {"item_id": "S03-I01", "role": "configuration", "text": "Base configuration: ...", "evidence_ids": ["E_BASE"], "level": 0}
  ],
  "visuals": [],
  "coverage_adoptions": [
    {"coverage_id": "C_METHOD", "content_ids": ["claim"], "visible_scope_terms": []}
  ],
  "notes": [
    {"note_id": "S03-N01", "text": "Explain conditions, transition and likely questions without transcribing visible text.", "evidence_ids": ["E_METHOD"]}
  ],
  "audience_fit": "Why this depth fits the frozen audience",
  "slots": {
    "title": {"placeholder_idx": 0},
    "claim": {"box": [0.06, 0.18, 0.88, 0.085]},
    "body": {"placeholder_idx": 1, "box": [0.06, 0.32, 0.34, 0.52]}
  }
}
```

页序按问题 → 方法 → 关键结果 → 限制/结论组织，不按 PDF 段落顺序照搬。标题、claim、每条 bullet、视觉、图注和每条 note 都有独立 ID 与 evidence IDs。一页一个可辩护主张；需要多个条件时，把条件留在同页或讲稿中，不能为简化而删掉。

## 6. 真实论文裁剪与可编辑视觉

### source_crop

```json
{
  "visual_id": "S03-V01",
  "kind": "source_crop",
  "source_id": "paper",
  "evidence_ids": ["E_FIG1"],
  "pdf_page": 3,
  "crop": [0.29, 0.075, 0.73, 0.505],
  "caption": "Figure 1: ... Architecture schematic, not experimental output.",
  "box": [0.44, 0.27, 0.50, 0.64]
}
```

裁剪坐标和显示 box 都是归一化 `[left,top,right,bottom]`。先实际查看源页，保留坐标轴、图例、标签和必要上下文；不得整页截图。显示时等比 contain，禁止拉伸。图注是可编辑文本，并保留原图号。

### editable_table

```json
{
  "visual_id": "S05-V01",
  "kind": "editable_table",
  "source_id": "paper",
  "evidence_ids": ["E_TABLE1"],
  "pdf_page": 6,
  "caption": "Table 1: full values reconstructed as editable text; conditions remain attached.",
  "columns": ["Layer type", "Complexity per layer"],
  "rows": [["Self-Attention", "O(n²·d)"]],
  "row_evidence_ids": [["E_T1_SELF"]],
  "data_extraction": "text_table",
  "limitation": "Linear Unicode notation; no native equation claim.",
  "box": [0.06, 0.54, 0.88, 0.36]
}
```

`row_evidence_ids` 与数据行一一对应，每行至少一条、且必须来自相同 source/table。`text_table` 的单元格采用源文可规范化匹配的文本和数值；`Prior work`/`This paper` 仅在行证据分类支持时允许。模型名、训练条件、公式、数值和单位都按本行检查。`manual_verified` 会保留未独立文本复核的 warning；`bitmap_only` 不可重建。

### editable_text

用于真实可编辑说明或线性 Unicode 公式，必须提供 `text`、`evidence_ids`、`caption`（若需要）、`limitation` 和 `box`。不把它伪装成原生公式、图表或 SmartArt。

公式需要分行时，在等号或运算符之前、函数边界或语义分组边界换行；不得让一行以 `/`、等号或其他运算符结束后才在下一行续接。`prepare` 检查显式断行，`audit` 使用实际 PDF 的 `pdftotext -layout` 输出检查自动换行。优先缩短符号表述、调整栏宽或拆分有独立含义的可编辑文本，不以缩小字号掩盖。

信息分区以主张、证据和条件的关系决定：正文只保留讲解必需短语，来源定位在图注/表格附近可见，详细备答进入 notes。不得以增加 shape 数、装饰、图标、过小字体或压缩原图为覆盖手段。

## 7. 模板定位与页面编辑

- `layout` 使用实际 layout 名称或 `Master::Layout`；缺失即失败，不退回默认 master。
- `placeholder_idx` 定位实际 slide placeholder；`shape_id` 定位现有 shape；`box` 只用于允许的文本/视觉位置。
- 原 slide 必须已经使用请求 layout。标题或正文所需 placeholder 缺失时，调整 storyboard/选择真实布局或报告阻塞，不重建空白 PPT。
- 可引用 `slots.items.<item_id>` 和 `slots.visuals.<visual_id>` 精细指定已有对象。
- 只在副本上编辑。构建后必须审计 slide → layout → master → theme、notes、printerSettings、media、charts/SmartArt/OLE/VBA/customXml 等本次实际存在的特殊部件。
