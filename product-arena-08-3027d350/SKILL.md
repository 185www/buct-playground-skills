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

### 2. 立即建立部分结果并解析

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

随后只读取小型索引和验证摘要：

```bash
python3 "$S/scripts/paperparse.py" inspect --work /app/work --source d01 --page 1 --max-chars 10000
```

`/app/work/index.json` 给出各文档页数与结构计数；`/app/output/validation.json` 列出契约缺字段、空语义字段和证据绑定问题。不得把 `parsed.json` 或整篇结果无选择地读入上下文。

### 3. 按问题检索最小证据

优先用问题中的独特术语、数值、图号或表号查询：

```bash
python3 "$S/scripts/paperparse.py" inspect --work /app/work \
  --source d01 --query 'confidence interval|supplementary' --max-chars 10000
python3 "$S/scripts/paperparse.py" inspect --work /app/work \
  --source d01 --block b00020022 --max-chars 8000
python3 "$S/scripts/paperparse.py" inspect --work /app/work \
  --source d01 --table t0001 --max-chars 10000
```

`--query` 是正则会到阅读顺序块中检索；命中过多时增加限定词或改用 `--page`。`--block` 返回一个块，`--table` 返回一张表。单次输出应保持约 12,000 字符以内，截断结果不能用于声称完整覆盖。

每个关键答案至少绑定一个最小充分证据：

```json
{
  "source_id": "d01",
  "page": 2,
  "block_id": "b00020022",
  "quote": "与该块原始文字层连续一致的短引文"
}
```

表格答案另附 `table_id`、从 0 开始的 `row_index` 与 `column_name`（表头不明确时用同样从 0 开始的 `column_index`），`quote` 取该单元格原文；不得只证明“数值在表中出现”，必须核对值与行、列的绑定。公式答案可另附 `line_id` 和 `equation_number`。所有证据须带物理页码 `page`；可选 `bbox` 为 `[x0,y0,x1,y1]` PDF 点坐标，最终化会检查页码、页面边界及其与块/单元格/行的绑定。跨页或需要限定条件时使用多个证据块，不把整页或整表当作最小引文。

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

若契约把答案定义为字符串，应保持字符串类型，并把证据记录放入契约指定的证据字段；若契约未指定，可增加顶层 `evidence` 列表。不要为通过检查而填入无依据的字段。未报告、无法判断、材料缺失和原文冲突应分别写明，不能统一写成“无”。

```bash
PYTHONDONTWRITEBYTECODE=1 python3 "$S/scripts/paperparse.py" finalize \
  --case /input/case.json --work /app/work --output /app/output \
  --answers /app/work/answers.json
```

`finalize` 会保护自动字段（包括空表、空页等空值）、检查嵌套契约字段、核对 `quote` 是否属于所引块/表单元格/公式行，并保留增量修改记录。可选 bbox 除了检查物理页边界，还必须与所引块、表格或公式行相交。损坏、缺失、`fields` 非对象或值违反当前契约类型的补丁会在写入前报错，不覆盖最后一份有效结果。验证通过后仍须由 Agent 判断语义正确性；检查器不能证明答案覆盖了全部问题。

### 6. 最后检查

确认 `/app/output/result.json` 可解析，含正确 `case_id`、原始 `output_contract` 全部字段、实际答案、来源、状态和不确定性。若验证报告含 `missing_contract_field`、`empty_semantic_field`、`page_mismatch`、`bbox_outside_*`、`table_*`、`formula_*`、`block_not_found`、`quote_missing` 或 `quote_not_in_block`，应修复对应问题并再次最终化。无法修复时保留 `partial` 和具体人工接管位置，不删除警告。

## 输出说明

- `/app/output/result.json`：最终结果。`documents` 含逐页行、阅读顺序块、表格、图注、公式候选、参考文献和元数据候选；契约已有同名字段时同步填充。`cross_page_links` 只列跨页续接候选，不合并或改写原始块；`reference_detection=numbered_run` 表示由连续编号与书目特征识别，仍须抽查。
- `/app/output/validation.json`：字段存在性、空语义字段和引文到块绑定检查；不代表语义证明。
- `/app/output/run.log`：真实脚本运行输出。
- `/app/output/previews/`：按需生成的真实原页与阅读顺序标注图。
- `/app/work/index.json`：小型处理索引。
- `/app/work/parsed.json`：完整中间结构，仅供脚本按需检索，避免整份读入模型上下文。

## 独立复用与上下文预算

上述命令中的安装、输入、工作和输出路径都可替换为其他本地路径，不依赖平台目录名；`case.json` 至少提供 `case_id`、实际 PDF 材料路径和当前 `output_contract`，最小结构见 `examples/minimal.md`。复用时优先保留 `result.json`、`validation.json` 和按需预览；`index.json` 用于快速判断规模，`parsed.json` 由 `inspect` 检索，不要把整篇中间 JSON 复制进提示词。

正常 PyMuPDF 路径会在同页多个表格候选间复用同一份字符级 `rawdict`，减少重复提取而不改变原始文字层。页眉页脚必须跨至少两页重复出现才被自动排除；单页文档的独特页边文字不会因“单页即重复”而丢失。图内文字与图注的自动关联也限定在同一物理页。

## 异常与限制

加密 PDF 在空密码不可用时返回 `failed`；损坏 PDF、缺失材料、OCR 不可用、页面失败和时限耗尽分别记录。无文字层或大面积低文字覆盖扫描页会尝试 OCR，并保留已有文字层。几何重叠且文本相似的 OCR 行不重复加入；差异较大的 OCR 行可用于阅读顺序，被替代的原文行标记 `ocr_superseded` 并保留在 `raw_text`/页行审计中。非重叠的相同短句不会因“全文去重”被误删。OCR 不擅长复杂公式与合并表格，相关科学结论必须视觉复核。

表格保存 `header.visual_rows`、字符级 `rows`、独立 `marked_rows` 和 `source_geometry`。多层表头或合并数据单元格的跨度未可靠确定时，`requires_review` 为真；不得把扁平化表头冒充已确认结构。图内文字按不相交/连通图像区域分别保存为 `figure_text`，优先关联阅读顺序中连续的前置图带，几何信息不足时才用最近且水平对齐的图注关联，避免把同页左右两图混成一个块；页级 `raw_text` 始终保留原始提取内容。

详细方法、字段语义和最小调用示例见 `references/method.md` 与 `examples/minimal.md`。
