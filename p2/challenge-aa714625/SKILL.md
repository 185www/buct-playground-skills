---
name: artwork-export-preflight
description: 当案例提供技术要求 JSON 和含 make_figure() 的 Matplotlib 作图脚本，要求导出指定 TIFF、PDF 或 EPS 并生成真实 preflight.json 与 result.json 时使用。适用于固定画布、DPI、颜色模式、压缩、字体、透明度、线宽和文件大小检查；不用于重新分析科学数据、从头重绘科研内容，或以预置图稿替代调用用户 make_figure()。
---

# 科研图规范导出与文件预检

## 调用契约

正式执行只使用安装后的绝对路径和三个位置参数，名称、顺序与语义固定：

```bash
python3 /skills/weekly-skill/scripts/export_artwork.py <要求.json> <作图脚本.py> <输出目录>
```

正常平台案例中输出目录通常为 `/app/output`。脚本返回 0 表示所有自动必需检查通过；返回 2 表示配置、导入、导出、渲染或任一预检项失败。正式运行不需要手工补写作品或预检文件。

可用 `--help` 核对同一接口，用 `--self-check` 查看实际 Python 包和外部工具路径；两者都不是正式导出步骤。

## 输入发现与输出边界

1. 从实际 `/input`、`/app` 和当前 task/case 查找技术 JSON 与 Python 作图脚本。按文件内容确认 JSON 含技术要求、Python 含可调用 `make_figure()`；不得依赖固定输入文件名，也不得混用其他案例。
2. 运行前读取实际 `case_id`、`output_contract` 和要求键。输入文件只读；记录其 SHA-256，不改写用户脚本。
3. 第三个参数是唯一正式输出目录。只生成 `file_name` 指定的一份 TIFF/PDF/EPS、`preflight.json` 和合同要求的 `result.json`。预览、工作日志和旧产物隔离区位于 `/app/work`（本地测试可由 `ARTWORK_WORK_ROOT` 指定），不作为第二套正式图稿。
4. 扩展名与显式格式冲突、无法支持的格式或不安全文件名直接失败。EPS 失败时不得改交 PDF。

## 依赖与诚实降级

- Python 3、Matplotlib、Pillow 为导出与 TIFF 回读依赖；NumPy 通常由作图脚本使用；pypdf 用于 PDF 严格解析与内容流检查。
- Poppler `pdftoppm` 用于 PDF 实际渲染，`pdffonts` 用于字体类型和嵌入标志；Ghostscript `gs` 用于 EPS 解析渲染。
- 工具或测量参数不可用时，相应 `measured` 为 `null` 或明确 unknown，单项 `pass=false`，原因写入该项和 `uncertainty`；不得由扩展名推断可读、未栅格化或已嵌入字体。
- 未运行 Acrobat、Illustrator 等软件时，不得写入相应兼容验证结论。Ghostscript/Poppler 的实际命令和返回码只代表其实际覆盖范围。

## 导出流程

1. 父进程解析要求并建立唯一 `run_id`；旧目标作品和旧报告先移入本轮工作目录，防止重复执行读取旧成功结果。
2. 子进程以 Agg 创建 Figure，按真实路径导入用户模块并调用 `make_figure()`；验证返回 `matplotlib.figure.Figure`。默认子进程超时 180 s，可由配置 `timeout_seconds` 调整；导入异常、非 Figure 返回和超时均失败。
3. 显式换算 `in`、`mm`、`cm`、`pt`，在导出前设置 Figure 物理尺寸。TIFF 以目标 DPI 将尺寸量化到最近像素，最终物理尺寸由像素和 TIFF 分辨率标签复算，允许每轴 0.51 输出像素的量化误差。不得用 `bbox_inches='tight'` 改变画布。
4. 尺寸改变时，先在源尺寸实现一次用户布局并冻结 Axes 相对几何，再缩放画布。未规定固定字号时，仅对仍越界的文字迭代缩小，下限 6 pt；不能容纳则失败，不裁切、不删除标签。
5. 按配置设置字体、字号和线宽。线宽支持精确值或最小/最大 pt；最小值不为零宽无描边对象新增边线。颜色转换、布局、字号、线宽和透明度处理均写入 `change_records`。
6. TIFF 先真实渲染，再按 RGB/RGBA/CMYK/L/1 执行像素转换，以要求的压缩和 DPI 保存。透明背景保留 RGBA；不透明输出进行真实 alpha 合成，而非修改 DPI 标头。
7. PDF 使用相应 Matplotlib 字体类型和内容流压缩设置。EPS 请求保留 alpha 直接失败；opaque/flatten 时把 artist RGBA 与声明背景合成并保留矢量路径。复杂重叠透明层仍需视觉核对，不能把单对象背景合成宣称为完整出版级透明拼合。
8. 父进程只依据最终落盘文件和与本轮文件 SHA-256 绑定的 Figure 诊断生成报告。保存参数本身不是实测证据。

## 逐项实测

`preflight.json` 的 `checks` 中每项均含 `required`、`measured`、`pass`，并尽可能记录 `tool` 和失败 `reason`。

- **文件名与格式**：核对 basename、文件签名及 TIFF/PDF/EPS 解析器；存在文件不等于通过。
- **完整性与渲染**：TIFF 执行 `verify()` 和完整像素解码；PDF 用 pypdf 严格解析并由 `pdftoppm` 渲染；EPS 解析资源并由 Ghostscript 渲染。空白或无法解码的预览失败。
- **尺寸与 DPI**：TIFF 读取像素、XResolution/YResolution、ResolutionUnit；PDF 读取 MediaBox；EPS 读取 HiResBoundingBox/BoundingBox。矢量画布 DPI 与内嵌位图有效 DPI 分开报告。
- **颜色与压缩**：TIFF 读取实际 mode、ICC profile 是否存在及标签 259；PDF 检查内容颜色操作和页面内容流 Filter；EPS 检查颜色操作。PDF 的 Flate 方法可实测，数值压缩等级不保留在文件中，不虚称已独立测得等级。没有 ICC 证据时不保证色彩管理一致性。
- **字体与图元**：PDF 用 `pdffonts` 检查类型和嵌入标志，并统计路径/文本操作及图像 XObject；EPS 检查 FontType、字体程序、`show`/`glyphshow`、路径和 `colorimage`。要求矢量时允许已声明原生位图，但额外栅格图像或矢量路径缺失失败。
- **原生位图细节**：由源像素和 Figure 中实际放置尺寸计算有效 DPI；配置最低位图 DPI 时逐图比较。插值、输出像素增多或 DPI 标签提高均不称为恢复原生细节。对脱离源 Figure 的扁平 TIFF，不能仅凭文件头判断是否曾插值。
- **透明度**：TIFF 读取 alpha 通道和极值；PDF 检查 ExtGState/SMask；EPS 不声称支持 live alpha。
- **线宽与文件大小**：线宽来自当前 Figure artists，诊断与最终作品哈希绑定；文件字节来自最终 `os.stat`，上下限均为包含边界的比较。KB/MB 按十进制，KiB/MiB 按二进制。
- **未知要求**：任何未识别键、冲突别名或不支持规格均具体披露并失败，不静默忽略。

`all_pass` 始终由当前 `checks` 全部单项 `pass is true` 重新计算；测量缺失、渲染失败、文件损坏、未知要求和合同错误均使其为 false。不得预置 true、删除失败项或把未检查项排除在汇总外。

## result.json 与视觉审查

- `result.json` 使用输入的精确 `case_id`。若 `output_contract` 为闭合 JSON Schema，只写声明字段；作品/preflight 路径、`status`、`sources`、`uncertainty`、`change_records` 仅在合同允许时写入。无法映射的必需字段使合同检查失败，不编造内容或附加键。
- 只有导出完成且 `all_pass=true` 时自动状态才为 `complete`；否则为 `failed`，进程返回非零。
- 自动预检不冒充人工视觉审查。运行后必须打开 `preflight.json` 中 `rendering.preview_path` 的最终文件预览，核查边缘文字、中文或声明替代字体、希腊字母/上下标、透明度、裁切、比例和图元错位，并在 `/app/work` 单独记录视觉结果。
- 若视觉检查发现问题，保留诊断并采用合同允许的字体/布局策略重跑；仍未解决时不得交付 `complete`。自动 `all_pass=true` 不能推翻实际视觉缺陷。

## 最小合成示例

`examples/minimal_figure.py` 和 `examples/minimal_requirements.json` 仅为合成调用示例，不是真实科研数据或正式答案：

```bash
python3 /skills/weekly-skill/scripts/export_artwork.py /skills/weekly-skill/examples/minimal_requirements.json /skills/weekly-skill/examples/minimal_figure.py /app/output
```

示例包含矢量线、透明填充、数学标签和一个 16×16 原生位图；输出仍须按上述规则回读、渲染和视觉检查。
