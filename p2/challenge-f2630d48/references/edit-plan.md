# LabelGuard canonical edit plan 与运行参考

`scripts/labelguard.py` 是科研图片标签修正的确定性执行器。它负责输入盘点、逐字符文本守恒校验、字体 cmap 检查、Pillow 排字、局部背景合成、几何/像素证据、可编辑 SVG，以及独立视觉审查门控。

它**不会**调用 OCR、推断语言、翻译术语、规范化 Unicode、改写科学符号，也不会把几何检查通过声称为视觉检查通过。模型/Agent 必须先从案例原输入建立 plan；目标文字及其语言版本只能来自案例明确给定的信息。

## 1. 路径与命令

标准运行路径：

- 输入：`/input/case.json`、`/input/task.md` 和原图；
- 工作文件：`/app/work`；
- 实际交付：`/app/output`；
- canonical plan：建议 `/app/work/edit-plan.json`。

```bash
python /skills/weekly-skill/scripts/labelguard.py inspect \
  --input-dir /input --work /app/work

python /skills/weekly-skill/scripts/labelguard.py render \
  --plan /app/work/edit-plan.json --input-dir /input \
  --work /app/work --output-dir /app/output

python /skills/weekly-skill/scripts/labelguard.py finalize \
  --plan /app/work/edit-plan.json --input-dir /input \
  --work /app/work --output-dir /app/output \
  --review /app/work/visual-review.json
```

依赖仅为 Python 标准库、Pillow、NumPy、fontTools。使用 family 而不是字体文件路径时需要系统 `fc-match`；无需、也不会尝试安装 OCR 或其他包。

退出码：

- `0`：命令完成。`render` 即使为 `needs_review` 也算完成；`finalize` 的 `pass`、`needs_review`、`fail` 都是正常闭合状态；
- `2`：argparse 命令行用法错误；
- `3`：输入、plan、JSON、路径、字体、合同或必要文件错误；
- `4`：未预期内部错误。

`render` 在解码原图和排版之前就先写 `output/result.json`，状态为 `needs_review`，并写 `work/early-result-errors.json`。因此后续字体或渲染异常不会把结果留空。这个提前结果是临时产物，必须继续渲染并执行 `finalize`。

## 2. `inspect`：只盘点，不猜语言

`inspect` 读取 `case.json`，原样保留其中的 `output_contract`，递归枚举输入目录中常见图片扩展名，并记录：

- 相对路径、字节数、SHA-256；
- Pillow 能读取时的格式、mode、宽高；
- 图片读取错误；
- `case_id`、`task.md` 是否存在及其哈希；
- 缺失或不支持的 output contract 诊断。

输出：

- `work/input-inspection.json`：完整盘点和原合同；`language_inference_performed=false`、`translation_performed=false`；
- `work/result-values.template.json`：`case_id` 和可复制的 `result_values` 模板。已知的标准字段填占位符，其余字段保留 `null`，由 Agent 按案例实际合同补齐。

不会根据 `task.md` 的提问语言猜输出语言，也不会从标签内容推断中文/英文/双语。没有合同或合同形状不支持时明确报错，**不会编造一个 output_contract**。

## 3. Canonical JSON plan

plan 必须是 UTF-8 JSON object。重复键、NaN/Infinity 会被拒绝。当前 `schema_version` 为字符串 `"1.0"`。这里的 canonical 指字段含义、文本和坐标约定唯一；不要求对文件字节做某种特定排序序列化。

### 3.1 顶层字段

| 字段 | 必需 | 含义 |
|---|---:|---|
| `schema_version` | 是 | 当前为 `"1.0"`。 |
| `case_id` | 是 | 必须与 `/input/case.json` 的 `case_id` 逐字符相同。 |
| `source_image` | 是 | 原图路径；相对 `--input-dir`，不得逃逸输入目录。 |
| `language_version` | 是 | 仅为 `zh`、`en`、`bilingual`。整个输出只制作这一种版本。 |
| `language_version_raw` | 是 | 输入中的原始语言要求字符串，不改写。 |
| `language_version_source` | 是 | 可追踪位置，例如 `case.json:/output/language_version` 或 `task.md:L20-L22`。 |
| `language_order` | 否 | **仅输入明确给出顺序时**写，例如 `["zh","en"]`；否则省略。脚本不按常识补顺序；对双语标签按行/run 的语言标记核对实际顺序。 |
| `source_sha256` | 建议 | 原图实际 SHA-256；若为字符串，不匹配会记技术错误。可为 `null`。 |
| `output_sha256` | 否 | 若需要固定预期产物哈希可填写；渲染后的实际哈希总在 audit 中。通常为 `null`。 |
| `defaults` | 建议 | 字体、颜色、排版、擦除和检查默认值，见下。 |
| `background_plate` | 否 | 可选局部 clean plate 及其来源记录。 |
| `protected_regions` | 建议 | 与 label id 无关的保护区列表。 |
| `labels` | 是 | 非空标签列表，`label_id` 必须唯一；每个给定目标还须绑定 `target_sources`。 |
| `result_values` | 是 | 按原 `output_contract` 构造结果所需值，支持递归占位符。 |
| `output` | 否 | 输出文件名及可选 editable/preview；默认 `{"image":"output.png"}`。 |

实际 source/output 哈希、plate 哈希和 plan 哈希均进入 `label-audit.json`。plan 中的 `output_sha256` 是可选的预期值，不能用其替代真实产物哈希。

### 3.2 `defaults`

支持：

```json
{
  "font": "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
  "family": "DejaVu Sans",
  "font_index": 0,
  "size": 28,
  "min_size": 12,
  "color": "#111111",
  "line_spacing": 4,
  "padding": 0,
  "allow_fallback": true,
  "fallback_fonts": [
    {"path": "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", "index": 0}
  ],
  "strict_font": false,
  "solid_fill": "#ffffff",
  "mask_padding": 2,
  "protected_clearance": 0
}
```

- `font` 可以是字体文件路径，也可以是无法作为文件解析的 family 字符串；也可使用对象 `{"path":...,"index":...}` 或 `{"family":...,"index":...}`。
- `family` 通过 `fc-match` 解析。请求 family、实际 family、路径和 TTC index 都记录；family 替代也会标记。
- TTC/OTC index 必须是非负整数。显式 index 优先；未显式给定时可使用 `fc-match` 返回的 index。
- `size`、`min_size` 为正整数，且 `min_size <= size`。从 `size` 到 `min_size` 逐整数下降搜索，绝不为了塞入文字而低于 `min_size`。
- `line_spacing` 是相邻视觉行之间的额外像素数，可为小数。
- `color`/`solid_fill` 支持 Pillow CSS 颜色或 `[r,g,b]`/`[r,g,b,a]`，通道为 0–255 整数。
- `padding` 是非负数或 `[top,right,bottom,left]`。
- `mask_padding` 是实际渲染行 tile 外扩的 change-mask 余量，不是排版 padding。
- `allow_fallback=true` 时按字符在 `fallback_fonts` 中顺序查找 cmap；没有覆盖字符就记录 missing glyph。缺字始终使技术状态非 pass。
- `strict_font=true` 时，任何 family 替代或字符 fallback 都记技术错误。
- `fallback_fonts` 的字体说明与 `font` 相同。fallback 不会翻译、替换或规范化字符，只选择能覆盖同一码位的实际字体。

标签和 run 可覆盖相应字体字段。每个解析字体、字号、TTC index、fallback 分段和缺字符列表均进入 audit。

### 3.3 坐标、保护区与 clean plate

所有 bbox 都是 **`[x0,y0,x1,y1]`，右/下边界不包含在矩形内**，不是 `[x,y,width,height]`。支持浮点几何；实际位图擦除时下取整起点、上取整终点。零面积/负面积无效。

`protected_regions`：

```json
[
  {"id":"arrow-main","kind":"arrow","bbox":[300,145,520,190],"min_clearance":4},
  {"id":"curve-A","kind":"key_graphic","bbox":[80,220,300,300]}
]
```

`id` 与任何 `label_id` 无关且必须唯一，`kind` 可描述 arrow、curve、key_graphic 等。默认对每个 erase box 与所有保护区求交，相交即记 `erase_protected_intersection`。另外检查文字 ink 与保护区重叠、layout box 与保护区距离；`min_clearance` 或默认 `protected_clearance` 给出最小像素间距。

可选 plate：

```json
{
  "background_plate": {
    "path": "plates/cleaned.png",
    "tool_record": "plates/tool-record.json",
    "provenance": {
      "tool": "explicit image editor name/version",
      "operation": "local old-label removal",
      "operator": "agent/session reference"
    }
  }
}
```

- 相对 plate 路径依次在 work、input、plan 所在目录中查找；`tool_record` 可以是实际 JSON 文件路径，也可以是内联对象。
- plate 尺寸不同会记录原尺寸、目标尺寸和 `LANCZOS` 重采样。
- **plate 只通过 erase mask 局部合成，绝不整图覆盖 source。**
- 每个 erase box 可设 `use_plate`；无 plate 或不使用 plate 时，必须给出明确的 solid fill。没有可靠背景来源时脚本不擅自猜测底色。
- 重采样、生成式修复都不证明视觉无痕；旧字残影仍需独立视觉审查。

### 3.4 `labels` 与逐字符守恒

示例（示意值必须替换为案例明确给定值）：

```json
{
  "label_id": "energy",
  "object": "左上方能量标签",
  "original_text": "E=mc2",
  "targets": {"en": "E=mc2"},
  "target_sources": {"en": "case.json:/labels/0/target_text"},
  "target_text": "E=mc2",
  "language_version": "en",
  "layout_joiner": "",
  "lines": [
    {
      "text": "E=mc2",
      "language": "en",
      "runs": [
        {"text":"E=mc", "script":"normal"},
        {"text":"2", "script":"super", "scale":0.7}
      ]
    }
  ],
  "old_bbox": [25,90,160,140],
  "erase_boxes": [
    {"bbox":[25,90,160,140], "fill":"#ffffff"}
  ],
  "layout_box": [25,88,220,145],
  "align": "left",
  "valign": "center",
  "padding": 2,
  "font": "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
  "size": 28,
  "min_size": 12,
  "color": "#101010"
}
```

字段规则：

- `label_id` 唯一；`object`、`original_text`、`target_text` 都是字符串。
- `targets` 只放输入实际提供的 `zh`/`en` 字符串，不补另一语言。单语情况下，如果存在相应 `targets[language_version]`，它必须与 `target_text` 完全一致。
- `target_sources` 是逐语言独立证据指针，例如 `{"en":"case.json:/labels/0/target_text"}`；双语需分别指向给定的 zh/en 字段。也支持 `task.md:L12-L14`，此时目标文本必须逐字符出现在这些原行中。缺指针、指针失效或值不一致均记技术错误，不能 pass；`target_text_source` 可作为单语单值的简写。
- 顶层 `language_version_source` 同样必须可解析。`case.json` 指针要求原始值逐字符一致；若输入值本身是 `zh/en/bilingual`，还与 canonical 版本交叉检查。任务行号证据要求 `language_version_raw` 是原行逐字符子串。不会从提问所用语言猜版本。
- 标签的 `language_version` 可省略并继承顶层值，但不得与顶层不同，防止同图额外交出另一语言版本。
- `lines` 非空，每行有 `text`，可选 `language: zh|en` 和 `runs`；run 也可标记 `language`，用于同一行内的双语顺序。`line.text` 本身不能包含 CR/LF；视觉换行用多个 line 表达。单语版本出现显式异语行/run 会被拒绝；双语版本必须实际含中文和英文，给定了两种 target 的标签还必须保留两者及输入明确给出的顺序。
- `layout_joiner` 默认空字符串。校验严格为：

  ```text
  concat(run.text for run in line.runs) == line.text        # 提供 runs 时
  layout_joiner.join(line.text for line in lines) == target_text
  ```

  比较使用 Python 字符串原码位，不 strip、不折叠空白、不 NFKC/NFC、不改上下标字符、不将 `²` 与 `2` 互换。
- 仅为版面而增加的换行通常应使用默认空 joiner，使逻辑 `target_text` 不含额外换行。若原目标字符串本身明确含换行，才使用相应显式 joiner。
- runs 的 `script` 为 `normal`、`super`、`sub`；上下标只改变绘制位置/字号，不改变逻辑字符串。
- run 可设 `scale`（正数）、`italic`、`font`、`family`、TTC `index`/`ttc_index`。上下标未给 scale 时默认 `0.7`，normal 默认 `1.0`。
- `align` 为 `left/center/right`，`valign` 为 `top/center/bottom`。
- `old_bbox` 是旧字区域；`erase_boxes` 存在时优先使用。每个 erase box 可直接是 bbox，或对象 `{bbox,fill,use_plate}`。
- 标签可覆盖 `font/family/size/min_size/color/line_spacing/padding/allow_fallback/strict_font/solid_fill`。

文本守恒在渲染前验证，违反时 exit 3；不会“为了通过检查”静默改字符。

## 4. 确定性排版与技术检查

Pillow 使用实际 TrueType/OpenType 字体绘制，fontTools 读取 best cmap 并逐码位检查。普通 run 保持同一字体分段内的 Pillow shaping/kerning；fallback 以连续同字体字符分段。上下标共享逻辑行但使用不同 baseline；斜体在位图中由确定性的仿射倾斜合成。

每个标签记录：

- 请求字号与实际字号、是否 fit；
- 每行实际 advance、layout bbox、渲染 alpha ink bbox、行 bbox 和 baseline；
- 每个 run/字体分段的实际字体、位置、advance；
- 段落 bbox、布局盒、内容盒；
- layout box/padding 溢出和画布溢出；
- 同一标签的视觉行 ink 重叠，以及标签之间的 ink 重叠和 layout box 重叠；
- 文字与 protected region 的重叠、距离及最小间距；
- missing glyph、family substitution、逐字符 fallback。

从大到小做整数字号搜索。若最小字号仍溢出，仍保存可读的局部产物、diff、crop 和 debug，但 `layout_overflow` 使状态保持 `needs_review`。缺字和重叠同样保留诊断产物而不是伪装成功。

注意：逐段绘制不承诺复杂文字跨 fallback 段的完整 shaping；组合字符、特殊变体选择符、复杂科学排版仍须人工/独立视觉审查。脚本不规范化这些字符。

## 5. `render` 的产物与像素证据

默认或请求的 `output.image` 必须是 `.png`、`.jpg`、`.jpeg`，且只能位于 output-dir 内。渲染顺序是：

1. 提前写临时 `needs_review` result；
2. 校验 plan、case id、文本和 source hash；
3. 对全部 erase boxes 局部合成 plate 或 solid fill；
4. 先计算全部新标签布局，再绘制文字，避免后一个擦除操作删掉另一个新标签；
5. 保存并重开实际输出图，以 decoded RGBA 做数值比较；
6. 写证据、audit，再重写仍为 `needs_review` 的 result。

固定产物：

- 实际更新图；
- `result.json`；
- `label-audit.json`；
- `/app/work/change-mask.png`；
- `/app/work/diff.png`（最大通道差、放大显示；精确数值在 audit）；
- `/app/work/before-after-labels.png`；
- `/app/work/layout-debug.png`；
- `/app/work/label-crops/NNN-id-before.png` 和对应的 `after.png`，每标签各一张。

只有合同请求的终图、可选 editable/SVG 背景与 preview 可以是 `/app/output` 中的图片。finalize 会扫描 output；任何其他图片（包括额外语言版本）都记 `unrequested_image_artifact`，不能 pass。

change mask 只来自 **erase boxes + 实际渲染行 tile 外扩 mask_padding**，不是从观察到的 diff 反推，因此 mask 外检查不是循环论证。PNG 管线会：

- 比较 source 与重开 output 的 decoded RGBA；
- 报告 mask 外变化像素数、最大通道差、平均绝对通道差；
- 在 `work/non-target-blocks.json` 中按 128×128 分块记录非目标区域 SHA-256；被 mask 的像素归零，同时哈希 mask 和坐标；
- PNG 出现 mask 外变化时记技术错误。

JPG 是有损编码，plate 重采样也不能被描述为全图同一性证明。此时 audit 明确 `pixel_identity_provable=false` 和原因，并仍给出实际数值与分块哈希，**不会谎称非目标区域像素相同**。JPG 的预期压缩差异记 warning；其视觉完整性必须由 review 判断。

自动检查不检测并宣称“无旧字残影”“箭头完全未遮挡”“所有图形视觉不变”。render 的 `visual_review.status` 始终为 `pending`。

## 6. 可编辑 SVG 与 preview

`output` 示例：

```json
{
  "output": {
    "image": "edited.png",
    "editable_svg": "edited.svg",
    "preview": "preview.png"
  }
}
```

`editable_svg` 和 `preview` 都是 output-dir 内的相对路径；preview 支持 PNG/JPG。

请求 SVG 时：

- 先保存仅擦除旧标签、尚未画新文字的 `edited.background.png`；
- SVG 以该 cleaned raster 为 `<image>` 底图；
- 每个逻辑 run 是一个真实 `<text>` 元素，内部 `<tspan>` 保留字符、位置和解析字体；不是路径轮廓，也不是把最终位图包进 SVG；
- audit 写入 `editable_scope="labels/background raster"`。

SVG 字体可用性和渲染器可能与 Pillow 不同，不承诺逐像素一致。preview 为 PNG 时优先用 `rsvg-convert`；否则使用可用的 ImageMagick `convert`（支持 PNG/JPG），并从 SVG 所在目录解析相对背景。即使未请求 preview，也会在 `/app/work` 生成实际 SVG 渲染检查图。检查记录包含真实 renderer、输出路径和哈希；成功只证明可渲染，不证明与最终位图视觉等价。两者都不可用或渲染失败时明确记录技术错误，最终不能标记 pass。

无论是否有 SVG 渲染器，只要请求 preview 就会生成真实图片：无法渲染 SVG 时保存实际确定性输出位图的 preview，并标明 `source=deterministic_bitmap`，不会把未执行的 SVG 检查写成通过。

## 7. `result.json` 合同与递归占位符

结果只从案例原 `output_contract` 构造，支持：

1. JSON Schema object：`properties`、`required`、`additionalProperties`，并递归检查 object/array、type、enum、const；
2. `fields` dict；
3. `fields` list，元素可为字段名或带 `name`/`key` 的 field spec；
4. 简单 field mapping，例如 `{"case_id":"string","output_image":"path"}`。

fields/简单 mapping 中，字段默认 required，除非 spec 明确 `required:false`。`path/file/image` 视为字符串类型。无法理解的合同会记录错误；提前写出的应急 `{case_id,status}` 不被声称为合同合规结果。

`result_values` 的字符串、list、dict 可递归使用以下**完整字符串占位符**：

| 占位符 | 值 |
|---|---|
| `@case_id` | 原 case id；声明的 case_id 字段始终以 case.json 为准。 |
| `@output_image` | 实际输出图绝对路径。 |
| `@label_audit` | `label-audit.json` 绝对路径。 |
| `@status` | 当前 `needs_review`、`pass` 或 `fail`。 |
| `@sources` | source/plate/plan 来源与哈希 list。 |
| `@uncertainty` | 当前错误、警告和待审事项组成的字符串 list。 |
| `@change_records` | 每标签原/目标字符串、对象、擦除和实际布局的 list。 |
| `@editable_svg` | SVG 路径或 `null`。 |
| `@preview_image` | preview 路径或 `null`。 |

占位符不嵌入普通字符串做模板替换；未知的独立 `@name` 会记录错误。若合同要求与上述值不同的结构，应在 plan 中提供明确值，类型错误不会被静默转换。

闭合合同（`additionalProperties:false`，fields/简单 mapping 默认闭合）：

- 未声明的根键和嵌套键会被剔除并记录错误；
- 额外状态、来源、变更说明只能写 work/audit，不能塞入 result；
- 缺 required、值为 `null` 代替 required、类型/enum/const 错误均使结果非 pass；
- Harbor 已统一声明 `case_id` 为必需字段；即使案例闭合 schema 未重复列出，也会加入并校验准确的 `case_id`，不将其误报为额外键。

## 8. 独立视觉 review 与 `finalize`

render 后必须让真实人工或独立视觉审查者查看**实际输出、before/after crops、debug 和必要时的原图**。不要用渲染器自己的几何结论代替审查。建议格式：

```json
{
  "case_id": "CASE-ID",
  "reviewer": "human-or-independent-reviewer-identifier",
  "independent": true,
  "method": "direct_visual_image_review",
  "status": "pass",
  "checks": {
    "target_text_and_language": "pass",
    "no_old_text_ghosting": "pass",
    "no_arrow_or_graphic_occlusion": "pass",
    "layout_readability": "pass",
    "non_target_visual_integrity": "pass"
  },
  "labels": [
    {"label_id":"energy", "status":"pass", "notes":"checked actual output crop"}
  ],
  "notes": "scope, reviewer evidence, remaining limitations"
}
```

- 五个 check 和每个 label 的状态必须显式为 `pass`、`fail` 或 `needs_review`。
- `status=pass` 只是审查声明的一部分；只有 reviewer 非空、`independent:true`、`method:"direct_visual_image_review"`、五个 check 全 pass、每个 label 全 pass，才算明确视觉通过。OCR-only、仅核对清单或其他非直接图像审查不能通过。
- 脚本只能验证这些字段是否存在和一致，不能独立证明审查者身份；调用者不得伪造人工/独立审查。
- 未给 `--review`、审查不完整、审查为 needs_review，都不会 pass。
- 任一显式视觉 fail 使最终状态为 `fail`。技术错误、缺字、溢出、重叠、hash/contract 错误即使附有“pass”review，也只能得到 `needs_review`，不能覆盖技术失败。
- `finalize` 还核对实际 output hash 与 render audit，防止审查后图片被替换而未重审；关键证据缺失会记录。

只有 **技术/合同检查无错误且 review 明确完整通过** 时，`result.json` 和 audit 才闭合为 `status=pass`。否则为 `needs_review` 或 `fail`。最终 `@uncertainty` 会从闭合 audit 重新生成。

## 9. 能力边界与预算建议

- 不识别科学术语、不判断目标译文是否正确；这些必须由输入给定。
- 不使用 OCR，所以 `original_text` 与图像实际旧字是否一致仍需视觉核对。
- solid fill 只适合明确、均匀的背景；复杂纹理需要带来源记录的局部 plate。
- 自动重叠/间距检查只覆盖 plan 声明的 labels 和 protected regions。未声明的箭头或关键图形不能被自动保护，建立 plan 时必须完整盘点。
- 分块像素哈希证明的是所计算区域/格式的数值关系，不等于科学关系、箭头指向和视觉质量证明。
- 可编辑 SVG 的背景仍是 raster；只有 labels 是可编辑文字。
- 在 64 请求/900 秒预算内，先 inspect 并写 plan，优先 render 产生完整产物，再做一次有针对性的独立 review/finalize；不要为多个未要求语言版本浪费预算。
