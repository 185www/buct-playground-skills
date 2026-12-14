---
name: scientific-label-layout
description: 当输入提供科研原图、待改标签位置/对象、准确替换文字或中英对照、目标语言版本和字体要求时，用于局部修正标签、短改长、多行与中英双语排版，并生成实图、标签核对和合同闭合的 result.json。不适用于没有给定对照的自由翻译、科学内容推断或全图自由重绘。
---

# 科研图标签修正与中英双语排版

按以下优先级执行：给定文字逐字符准确、严格满足案例语言版本、非目标图形及指示关系守恒、标签清楚可读。生成数量、速度或视觉风格不得覆盖这些要求。

## 1. 锁定输入与合同

完整读取 `/input/case.json`、`/input/task.md` 和原图；不要根据用户提示所用语言推断输出语言。以案例中 `case_id`、`output_contract`、目标标签表、术语对照、语言与字体要求为准。

先运行：

```bash
S=/skills/weekly-skill
python "$S/scripts/labelguard.py" inspect --input-dir /input --work /app/work
```

读取 `/app/work/input-inspection.json` 和 `result-values.template.json`。确认实际原图路径、宽高、格式、`case_id` 和原 `output_contract`。合同形状不支持、必填字段含义不明或输入互相冲突时，保留诊断，不能编造字段、术语或目标文字。

依赖为 Pillow、NumPy、fontTools；family 字体解析还需 `fc-match`。缺依赖或缺字不能标记通过。完整字段定义见 [references/edit-plan.md](references/edit-plan.md)。

## 2. 建立两个独立清单

### 2.1 逐标签清单

每个目标标签使用唯一 `label_id`，在 `/app/work/edit-plan.json` 记录：

- 对应对象、原位置 `old_bbox`、允许排版的 `layout_box`、原文字；
- 输入实际提供的 `targets.zh`/`targets.en`，不得补写另一语言；
- 本案例选择的 `target_text`、标签级 `language_version`、显式行 `lines` 和 `layout_joiner`；
- 给定字体、字号/最小字号、颜色、对齐、上下标和数学斜体要求；
- 每个给定目标的 `target_sources`，以及顶层 `language_version_source`。

机器可读文本优先使用 JSON Pointer，例如 `case.json:/labels/0/target_text`。文本位于任务表格时，用 `task.md:L12-L14`，确保目标字符串逐字符出现在这些原行中。缺指针、指针失效、冲突或实际值不同均需 `needs_review`，不得让计划内部自证正确。

逐字符保留数字、小数点、单位、负号/数学减号、上下标、希腊字母、±/×/−、℃、μm、化学式和同位素。不做 NFC/NFKC、拼写“优化”、术语改写或空白折叠。不得删除程度、条件、统计、重复次数或否定限定。

`runs` 只表达排版样式，不改变逻辑字符串：

```json
{
  "text":"k = −0.25 s−1",
  "runs":[
    {"text":"k","italic":true},
    {"text":" = −0.25 s"},
    {"text":"−1","script":"super"}
  ]
}
```

脚本强制检查 run 拼接等于行文字、全部行按 `layout_joiner` 连接等于 `target_text`。上下标形式变化不能被误写成字符替换；布局换行也不得暗中删空格或改语义。

### 2.2 不可变图元清单

把全部未指定文字、数据曲线/标记、颜色、图例、背景、坐标框/刻度、箭头及端点、节点和连接关系纳入 `protected_regions`，每项有独立 `id`、`kind`、`bbox` 和必要的 `min_clearance`。清单的分母来自原图与案例范围，不是渲染后剩下的对象。

擦除区与保护区相交时，不得直接填色盖住关键图形。优先使用原矢量文本层或更精确局部 mask；无法安全分离则保留部分产物并标记 `needs_review`。箭头端点、方向和曲线绑定关系不能因重排改变。

## 3. 严格选择语言版本

`language_version` 只能是 `zh`、`en`、`bilingual`，并与输入证据一致：

- 中文案例只产出中文版本；英文案例只产出英文版本；双语案例只产出要求的一套双语图。
- 不因中文提问把英文任务翻译成中文，也不生成额外语言图“供选择”。
- 非目标的既有文字必须保留，不能为满足目标版本而翻译未指定标签。
- 双语行/run 明确标记 `zh` 或 `en`。输入给定顺序时，`language_order` 逐项核对实际可见顺序。
- 输入未规定上下顺序或分隔符时，不得声称存在该规定，也不套用“中文在上、英文在下”或统一分隔符。保持给定对照表/原标签的先后关系，把布局选择记录为排版决定；缺少可依据关系时保留审查说明。

## 4. 真实局部图片编辑

当前环境提供图片编辑/生图工具时，必须实际调用，而不是只写提示词。推荐让工具生成 **clean background plate**：参考原图，只去除指定旧标签或修复其局部背景，不要求它书写最终目标文字。若工具支持局部 mask，提供目标旧字蒙版；不支持时用位置、对象和旧字描述限制编辑范围。

每次调用在 `/app/work/image-edit-record.json` 记录真实工具名/模式、输入参考图及哈希、完整提示、参数、返回路径、尺寸和可见问题。将返回图保存到 `/app/work`，并在 plan 的 `background_plate` 中关联记录。实际查看返回图，不得假定其保留了所有内容。

渲染器只把 plate 合成进 erase mask，绝不整图替换原图。若返回尺寸不同，脚本记录 LANCZOS 重采样；若有水印、残影、背景色变或非目标改变，不采用受影响的区域。明确、均匀背景可用输入确认的 `solid_fill` 降级。原图为矢量且有可编辑文本层时，优先仅编辑对应文本节点，并用真实渲染器检查；不要把位图封装冒充全矢量编辑。

若环境没有图片编辑/生图能力，停止该依赖路径，在过程记录和合同允许的 uncertainty 中标记 `blocked/untested`；仍可用安全的矢量/局部位图流程完成能够完成的部分，但不得宣称做过真实生图测试。

## 5. 确定性排字与第一版落盘

按案例要求为每标签设置 `layout_box`、显式换行、字体、`size`、`min_size`、行距、对齐和 padding。短改长或双语扩展时，先按给定约束调整换行和位置，再在不低于最小字号的前提下逐整数缩小字号；不得通过删字解决拥挤。

使用实际字体 cmap 检查所有码位。fallback 只选择能显示同一码位的字体，不替换字符；全部替代写入 audit。输入要求严格字体时设 `strict_font:true`，任何 fallback 都阻止通过。特殊符号、组合字符或复杂 shaping 仍需视觉复核。

运行：

```bash
python "$S/scripts/labelguard.py" render \
  --plan /app/work/edit-plan.json --input-dir /input \
  --work /app/work --output-dir /app/output
```

`render` 会提前写临时 `/app/output/result.json`，再生成全部目标标签的一版真实图。即使缺字、溢出或重叠，也保留可诊断的部分产物；状态不得因此写成 `pass`。

固定结果包括实际终图、`/app/output/label-audit.json` 和 `result.json`。change mask、diff、逐标签前后 crop、contact sheet 和 layout debug 保存在 `/app/work`，不冒充额外交付版本。

## 6. 测量、看图与修正

逐标签检查：

- `target_text` 与输入指针一致，语种和双语顺序正确，无额外语言版本；
- 实际 `ink_bbox`、行 bbox、baseline、字号、行距、字体和 fallback；
- 无漏字、同形字符误用、上下标错位、缺字、溢出、裁切、标签重叠或低于最小字号；
- 与保护区的实际重叠和 `distance_px`/`min_clearance`；
- 旧标签残影、箭头遮挡和非目标视觉变化。

PNG 管线比较预声明 change mask 外的 decoded RGBA，并保存分块哈希。mask 来自 erase 区和实际文字行 tile，不从观察到的 diff 反推。合理重采样或 JPEG 压缩须单独说明，不能宣称全图像素相同；同时不能因“生成工具通常会改图”而放任整图变化。

OCR 只能辅助识别旧字或查残留，不能替代输入目标、渲染 run 与终图的逐项核对。检查器通过不等于旧字残影、科学关系或视觉质量已获证明。

必须实际打开终图，并对照原图、`before-after-labels.png` 和必要 crop 审查。可调用独立只读 Agent 时，让它直接比较原图/终图和输入标签表，不提供开发者通过结论作为依据。将真实审查写为 `/app/work/visual-review.json`：

```json
{
  "case_id":"与实际案例完全一致",
  "reviewer":"真实独立审查者",
  "independent":true,
  "method":"direct_visual_image_review",
  "status":"pass",
  "checks":{
    "target_text_and_language":"pass",
    "no_old_text_ghosting":"pass",
    "no_arrow_or_graphic_occlusion":"pass",
    "layout_readability":"pass",
    "non_target_visual_integrity":"pass"
  },
  "labels":[{"label_id":"L01","status":"pass","notes":"实际查看的位置与结论"}]
}
```

每个标签和五项检查均须明确为 `pass/fail/needs_review`。没有独立直接看图、审查不完整或仍有不确定项时，不得写成 pass。OCR-only 审查会被拒绝。

## 7. 合同闭合与异常收尾

从 `result-values.template.json` 复制 `result_values`，只填原 `output_contract` 声明的字段。支持 `@case_id`、`@output_image`、`@label_audit`、`@status`、`@sources`、`@uncertainty`、`@change_records`、`@editable_svg`、`@preview_image` 占位符。`case_id` 始终以 case.json 为准，且 Harbor 要求其存在。

闭合合同禁止增加未声明键。额外状态、来源、提示记录、变更说明和诊断放在 `/app/work` 或合同已允许的字段中。若合同要求 editable/preview，在 `output` 中请求对应文件；SVG 使用真实 `<text>` 标签并实际渲染检查，preview 必须是真实图片。没有渲染器或渲染失败时不能 pass。

真实审查后运行：

```bash
python "$S/scripts/labelguard.py" finalize \
  --plan /app/work/edit-plan.json --input-dir /input \
  --work /app/work --output-dir /app/output \
  --review /app/work/visual-review.json
```

`finalize` 会核对输出哈希、过程证据、逐标签审查、额外图片和合同类型。技术错误不能被视觉 pass 覆盖；显式视觉失败得到 `fail`，其他未解决项保持 `needs_review`。

## 8. 预算与最小示例

在 64 请求、900 秒、16384 tokens 约束下，按“inspect → 完整 plan → 一次真实局部编辑/完整 render → 有依据的有限修正 → 直接看图 → finalize”执行。不要逐字自由生成全图，不要制作未要求版本，也不要把核心终图留到超时前最后一刻。

开发时可用最小合成示例验证安装：

```bash
python "$S/examples/minimal_synthetic.py" --root /app/work/minimal-synthetic --execute
```

该示例自行生成简单测试输入，不是正式图稿，不会伪造独立视觉 pass。核心脚本面向位图局部编辑；复杂纹理、任意矢量层、未声明保护区和跨字体复杂 shaping 仍需案例级审查。
