---
name: evidence-pdf-layout
description: >-
  Parse scientific PDFs into reading-ordered text blocks, sections, tables,
  figure captions, formula candidates and page/bbox evidence; use when a task
  supplies a paper PDF and asks for document parsing, evidence-grounded QA,
  parameter extraction, verification, translation or structured reading notes.
---

# Evidence PDF Layout

## 目的与触发条件

本 Skill 用于实际科研 PDF 的版面解析与证据定位，尤其适用于双栏、多栏、浮动表格、跨栏图注、上下标及扫描页。输入可以包含一个或多个 PDF，以及解析、问答、提取、翻译或核验要求。不得依据文件名、领域标签或预期答案补造内容。

本 Skill 不提交也不调用预制案例答案。原始 `case.json`、`task.md` 和 PDF 是唯一事实依据；脚本的确定字段只由脚本写入，Agent 负责理解题目、核验相关证据并填写语义字段。

## 正常交付优先（必须遵守）

1. **先交付真实结果，再处理校验报告。** `/app/output/result.json` 必须承载完整解析结构、当前任务答案、证据、状态和不确定性；`/app/output/validation.json` 只是辅助诊断。不得只交索引、日志、校验台账、问题清单或“检查通过”的说明来替代 `result.json` 中的实际内容。
2. 正常可读 PDF 必须走 `run → 检索/复核 → 写入实际语义字段 → finalize` 的完整路径。即使仍有可定位的 OCR、表格或证据警告，也保留已经完成的正文、章节、表格、公式、图注和答案，以 `partial` 正常最终化；不要因少量警告删除主体结果或停在骨架。
3. 先保存可用版本，再做高价值修补。300 秒是共享解析上限而非必须耗尽的目标；总流程还应为语义回答和最终化留出充足时间。最后阶段优先补齐实际必需字段，不重复运行无新信息的审阅。
4. 校验通过不等于任务完成，校验有警告也不等于没有可交付结果。Agent 必须逐题检查答案和结构本身，而不是只追求 `validation.json` 全绿。

## 环境与路径

- 评测安装根目录：`/skills/weekly-skill`。
- 默认输入：`/input/case.json`、`/input/task.md`；PDF 路径由 `case.json` 和 `/input` 实际发现。
- 中间文件：`/app/work`；交付文件：`/app/output`。
- Python 3.10+ 与 Poppler `pdftotext` 可执行基本文字层降级解析。
- 推荐 PyMuPDF 1.26.7，用于字体/坐标、字符级表格、图像区域和渲染。未安装时自动使用 Poppler，但表格与图区能力下降，结果保持 `partial`。
- Tesseract 为可选 OCR 引擎；默认语言 `eng`，可用 `PDF_PARSE_OCR_LANG` 或 `--ocr-lang` 指定已安装语言。语言包缺失时记录失败，不猜测文字。
- 基线曾测试 PyMuPDF 1.26.7、Poppler 24.02.0、Tesseract 5.3.4；本轮在当前环境重新测试 PyMuPDF 1.26.7 与 Poppler 24.02.0。运行时不访问网络，不自动安装包。PyMuPDF 采用 AGPL-3.0，另有商业许可；本 Skill 不复制其二进制或源码，部署者须确认自身使用方式的许可条件。

## 执行流程

### 1. 先读任务与输出契约

完整读取 `/input/case.json` 和 `/input/task.md`，记录 `case_id`、材料范围、问题列表、限制及 `output_contract` 的全部字段。支持对象、`fields` 列表/映射及 JSON Schema `allOf` 的占位展开；`oneOf`/`anyOf` 的语义分支由 Agent 按任务决定，不能随意复制示例。必须先明确哪些问题需要回答、哪些页/表/公式属于范围，再开始检索。不得把示例字段名当作当前案例的真实契约。

在解析前建立一个仅用于核对的**运行时字段投影表**：`契约原字段名与路径 → 类型/必需性 → 实际数据来源 → 语义补丁或自动投影`。逐项遵守以下规则：

- 脚本总会给出基础主结果 `documents`、`pages`、`blocks`、`full_text`、`normalized_full_text`；`sections`、`tables`、`figures`、`formulas`、`references`、`headers_footers`、`footnotes`、`cross_page_links`、`document` 和 `metadata` 等常用结构键在当前契约声明时投影。不得把本列表当成固定输出契约，也不得依赖额外基础字段代替契约要求的字段。
- 契约使用自定义名称、嵌套路径或不同粒度时，把真实解析内容映射到**它指定的字段和类型**，不能只交一个通用 `documents` 字段。长全文、页面或结构数组应由本地 JSON 处理从 `/app/work/parsed.json` 序列化投影，避免在模型上下文中手抄、截断或改写；语义答案则由 Agent 阅读后填写。
- `fields` 列表、`fields` 映射和顶层契约列表可生成字段占位，但不能据此假定脚本会替代 Agent 完成所有嵌套必填项和类型检查。Agent 必须按原声明递归核对。JSON Schema 的 `examples` 不是答案；`oneOf`/`anyOf` 只选择符合任务与材料的分支并满足该分支全部要求；本地可解析的 `$ref` 要读取实际定义，无法解析时明确记录。
- `case_id` 必须等于当前输入；自动结构字段不得用语义补丁重写。证据放在契约指定位置，不用新增一个泛化字段来逃避原定结构。

### 2. 立即建立完整解析与部分结果

```bash
set -o pipefail
S=/skills/weekly-skill
mkdir -p /app/work /app/output
PYTHONDONTWRITEBYTECODE=1 python3 "$S/scripts/paperparse.py" run \
  --case /input/case.json --task /input/task.md --input-root /input \
  --work /app/work --output /app/output --budget-seconds 300 \
  2>&1 | tee /app/output/run.log
```

脚本在解析前写出包含契约字段的 `result.json`，此后每页保存原始文本检查点，每篇保存结构化结果。默认共享解析时限为 300 秒，为 900 秒总预算中的阅读、问答和修复保留时间。材料很多时可降低该值，不得为追求完整解析而牺牲最终答案。

**正式任务不得使用 `--max-pages` 截断，除非当前任务明确规定页范围。** 解析目标是整篇可用文档，不是几个查询命中。正文、标题、图注、表题、脚注和参考文献均须保留在相应原始块/结构记录中；与当前问题无关的正文也不能删除。遇到时限或失败时保留已完成页，并明确未处理页，不把前缀冒充全文。

随后先读取小型索引，再按需查看页面：

```bash
python3 "$S/scripts/paperparse.py" inspect --work /app/work --source d01 --page 1 --max-chars 10000
```

`/app/work/index.json` 给出各文档已处理页数与结构计数；`/app/output/validation.json` 列出契约缺字段、空语义字段和证据绑定问题。不得把 `parsed.json` 或整篇结果无选择地读入上下文。完成一次独立的覆盖核对：

- 对每篇 PDF，将 `page_count` 与 `pages` 的物理页序列对齐；检查每页 `raw_text`、`lines` 和页级 `blocks` 是否保留。若任务限定范围，同时记录“完整源文档范围”和“本次作答范围”，不能混同。
- 从解析记录生成独立的标题、正文、表格、图注、公式、脚注和参考文献清单，再与最终契约字段逐项对照。分母来自源文档页/角色记录，而不是最终答案里碰巧出现的条目。
- `full_text` 是带 `[source_id p.page block_id]` 定位头的阅读顺序正文层，页眉页脚与单独保存的图内文字不混入；页级 `raw_text` 和 `pages[].lines` 仍是审计底稿。不得把检索规范化后的 `search_text` 或 `normalized_full_text` 当作逐字原文。
- 逐条保留 `sections[].title/level/path` 与正文的 `section_path`。编号标题按原编号恢复层级；无编号标题的 `level/path` 是候选，须结合相邻标题、字号和页面复核，不能为凑树形结构编造父节或重编号。

### 3. 完整结构定位与按问题检索最小证据

优先用问题中的独特术语、数值、图号或表号查询：

```bash
python3 "$S/scripts/paperparse.py" inspect --work /app/work \
  --source d01 --query 'confidence interval|supplementary' --max-chars 10000
python3 "$S/scripts/paperparse.py" inspect --work /app/work \
  --source d01 --block b00020022 --max-chars 8000
python3 "$S/scripts/paperparse.py" inspect --work /app/work \
  --source d01 --table t0001 --max-chars 10000
```

`--query` 是正则会到阅读顺序块中检索；命中过多时增加限定词或改用 `--page`。`--block` 返回一个块，`--table` 返回一张表。单次输出应保持约 12,000 字符以内，截断结果不能用于声称完整覆盖。检索用于找到最小证据，不得反向删去未命中的完整解析内容。

结构元素与证据位置按下列方式一一对应：

| 元素 | 必留内容 | 最小定位 |
|---|---|---|
| 正文/脚注/参考文献 | 原始块 `text`、角色、`line_ids`、`section_path` | `source_id`、物理 `page`、`block_id`、连续短 `quote`，可选块 `bbox` |
| 标题与层级 | `sections[].title`、原编号、`level/path`，标题块仍在 `blocks` | 标题 `id` 即 `block_id`，并保留 `page/bbox`；正文用 `section_path` 交叉定位 |
| 表格 | `caption`、视觉表头、`rows`、独立 `marked_rows`、`source_geometry`、复核标记 | `table_id/page/bbox` + 从 0 开始的 `row_index` 与 `column_name` 或 `column_index` + 单元格原文 |
| 图与图注 | `label/caption`、`caption_block_ids`、`text_block_ids`、`image_bboxes` | 图注块的 `source_id/page/block_id/quote/bbox`；图记录另有 `evidence` |
| 公式候选 | `raw_text`、独立 `marked_text`、可选 `equation_number` | `source_id/page/block_id/line_id/bbox`、原行引文；只有原行明确含编号时才填公式号 |

每个关键答案至少绑定一个最小充分证据：

```json
{
  "source_id": "d01",
  "page": 2,
  "block_id": "b00020022",
  "quote": "与该块原始文字层连续一致的短引文"
}
```

表格答案另附 `table_id`、从 0 开始的 `row_index` 与 `column_name`（表头不明确时用同样从 0 开始的 `column_index`），`quote` 取该单元格原文；不得只证明“数值在表中出现”，必须核对值与行、列的绑定。公式答案附 `line_id`，原行明确含公式号时才附 `equation_number`；图注答案引用实际 `caption_block_ids` 中的块。所有证据须带物理页码 `page`（不是仅给印刷页标签）；可选 `bbox` 为 `[x0,y0,x1,y1]` PDF 点坐标。最终化检查页码、引文归属和页面边界，并对块证据检查 bbox 相交；表格/公式 bbox 与所引对象的相交关系仍须 Agent 自行复核。跨页或需要限定条件时使用多个证据块，不把整页或整表当作最小引文。

### 4. 对影响答案的位置渲染复核

当文字层出现乱码、上下标关系影响数值、表头合并、OCR 或阅读顺序存疑时，渲染相关页：

```bash
python3 "$S/scripts/paperparse.py" render --work /app/work \
  --output /app/output --source d01 --page 2 --dpi 140
```

命令在 `/app/output/previews/` 同时生成原页 PNG 和带块序号、块 ID、角色的 PNG。使用图像查看工具对照两者。`raw_text` 是原文字层；`marked_text`/`marked_rows` 中的 `^{...}`、`_{...}` 是几何推断，必须看原页确认后才能用于科学结论。OCR 块标为 `extraction: "ocr"`，不得当作原文字层逐字真值。

### 5. 写入语义补丁并最终化

按当前 `output_contract` 创建 `/app/work/answers.json`。顶层 `fields` 的键是当前契约字段名，值遵循原字段类型；`status` 只能是 `success`、`partial`、`failed`、`unable_to_judge` 或 `refused`。连续补丁采用深合并，未提及的旧语义字段会保留。

```json
{
  "status": "partial",
  "fields": {
    "task_response": {
      "answer": "示例性文字；实际运行时替换为当前契约字段与答案",
      "evidence": [
        {"source_id": "d01", "page": 1, "block_id": "b00010001", "quote": "实际原文引文"}
      ]
    }
  },
  "uncertainty": [
    {"type": "example", "message": "仅说明补丁接口，不是任何案例的结果"}
  ]
}
```

若契约把答案定义为字符串，应保持字符串类型，并把证据记录放入契约指定的证据字段；若契约未指定，可增加顶层 `evidence` 列表。不要为通过检查而填入无依据的字段。

**不可辨识与缺失必须保留。** 分别标记 `not_reported`（检索范围内确实未报告）、`unreadable`（字形/图像无法辨认）、`material_missing`（材料不存在或不可读）、`source_conflict`（不同位置相互矛盾）与 `out_of_scope`（任务明确排除）；它们不能统一写成“无”“0”或确定事实。按原契约类型保留必需字段，并在规定的不确定性字段说明已检索的页、节、表或图及人工接管位置。若原文冲突，并列保留各方原句与位置；若字符无法确认，保留原始提取/图像预览和不确定区间，不猜字、不用常识补值，也不删除对应行列或候选块。

```bash
PYTHONDONTWRITEBYTECODE=1 python3 "$S/scripts/paperparse.py" finalize \
  --case /input/case.json --work /app/work --output /app/output \
  --answers /app/work/answers.json
```

`finalize` 会拒绝覆盖已有非空自动字段，核对 `quote` 是否属于所引块/表单元格/公式行，并保留增量修改记录。对 JSON Schema `properties`/`allOf` 声明，脚本会递归检查嵌套必填字段和补丁类型；对 `fields` 列表/映射、顶层契约列表、未覆盖的分支或 `$ref`，Agent 必须自行递归核对，不得把占位存在误当成完整验证。损坏或缺失的输入、`fields` 非对象及脚本已识别的不匹配类型会在写入前报错，不覆盖最后一份有效结果。无论验证是否通过，Agent 都须判断语义正确性、结构完整性和题目覆盖；检查器不能代替这些判断。

### 6. 最后检查

先直接打开并检查 `/app/output/result.json` 的实际内容，再看辅助报告：它必须可解析，含正确 `case_id`、原始 `output_contract` 全部字段、非空且与任务相符的解析/答案、来源、状态和不确定性。逐题勾销任务问题，并核对完整正文、章节层级、表格、公式、图注及各自证据位置已经投影到契约字段；不能因 `valid_structure=true` 就跳过内容审阅。

若验证报告含 `missing_contract_field`、`empty_semantic_field`、`page_mismatch`、`bbox_outside_*`、`table_*`、`formula_*`、`block_not_found`、`quote_missing` 或 `quote_not_in_block`，应修复对应实际字段或证据并再次最终化。无法修复时仍保留可用的完整/部分解析与答案，以 `partial` 写明具体人工接管位置，不删除警告，更不把结果替换成校验台账。结束前确认最终修改已经写回 `/app/output/result.json`，而不是只留在对话或 `/app/work`。

## 输出说明

- `/app/output/result.json`：唯一主结果，不是诊断旁路。`documents` 含逐页行、阅读顺序块、标题层级、表格、图注、公式候选、参考文献和元数据候选；契约已有同名字段时同步填充，自定义字段按运行时投影表填写。`cross_page_links` 只列跨页续接候选，不合并或改写原始块；`reference_detection=numbered_run` 表示由连续编号与书目特征识别，仍须抽查。
- `/app/output/validation.json`：字段存在性、空语义字段和引文绑定检查的辅助报告；不代表语义证明，也不能替代主结果。
- `/app/output/run.log`：真实脚本运行输出。
- `/app/output/previews/`：按需生成的真实原页与阅读顺序标注图。
- `/app/work/index.json`：小型处理索引。
- `/app/work/parsed.json`：完整中间结构，仅供脚本按需检索，避免整份读入模型上下文。

## 异常与限制

加密 PDF 在空密码不可用时返回 `failed`；损坏 PDF、缺失材料、OCR 不可用、页面失败和时限耗尽分别记录。无文字层或大面积低文字覆盖扫描页会尝试 OCR，并保留已有文字层。几何重叠且文本相似的 OCR 行不重复加入；差异较大的 OCR 行可用于阅读顺序，被替代的原文行标记 `ocr_superseded` 并保留在 `raw_text`/页行审计中。非重叠的相同短句不会因“全文去重”被误删。OCR 不擅长复杂公式与合并表格，相关科学结论必须视觉复核。

表格保存 `header.visual_rows`、字符级 `rows`、独立 `marked_rows` 和 `source_geometry`。多层表头或合并数据单元格的跨度未可靠确定时，`requires_review` 为真；不得把扁平化表头冒充已确认结构。图内文字按不相交/连通图像区域分别保存为 `figure_text`，优先关联阅读顺序中连续的前置图带，几何信息不足时才用最近且水平对齐的图注关联，避免把同页左右两图混成一个块；页级 `raw_text` 始终保留原始提取内容。

详细方法、字段语义和最小调用示例见 `references/method.md` 与 `examples/minimal.md`。
