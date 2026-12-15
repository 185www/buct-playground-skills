# 好任务

本 Skill 面向已有 Matplotlib `make_figure()` 图稿的规范交付：输入为技术要求 JSON 和作图脚本，输出为配置 `file_name` 指定的一份 TIFF/PDF/EPS、基于最终文件的 `preflight.json`，以及遵循实际案例合同的 `result.json`。适用检查包括物理尺寸、像素与 DPI、RGB/RGBA/CMYK 等模式、压缩、字体嵌入、矢量保留、透明度、线宽和文件大小。

任务处理的是“内存中预览正常”与“最终文件真实合规”之间的差异。扩展名、保存参数或文件存在均不能证明交付有效；内嵌位图的有效分辨率也不能由输出 DPI 标签替代。本 Skill 不重新分析科学数据、不改变科研结论、不从零设计图稿，也不以预制作品代替调用输入脚本。

# 好作品

入口 `SKILL.md` 规定输入发现、固定三参数调用、依赖降级和视觉审查；`scripts/export_artwork.py` 承担确定性导出和测量。最小合成示例位于 `examples/`，不含任何预生成图稿。

正式调用为：

```bash
python3 /skills/weekly-skill/scripts/export_artwork.py <要求.json> <作图脚本.py> <输出目录>
```

父进程建立运行标识、隔离旧文件并汇总预检；子进程导入用户脚本、调用 `make_figure()` 并按格式导出。TIFF 由 Pillow 独立回读像素、模式、DPI 和压缩标签；PDF 由 pypdf、Poppler 与 `pdffonts` 检查页面、内容流、字体、矢量/位图和透明度；EPS 直接检查边界框、字体和图像资源，并由 Ghostscript 实际渲染。线宽诊断与本轮最终文件 SHA-256 绑定，文件大小读取最终字节数。

每项检查均含 `required`、`measured`、`pass`，`all_pass` 由全部当前单项重新计算。工具缺失、未知配置、格式冲突、导入失败、超时、损坏文件和渲染失败均不会被排除或改报成功。闭合 output contract 不增加未声明键，非全通过不标记 `complete`。自动渲染与 Agent 视觉审查分别记录。

# 好效果

公开资源 `wenyon://dataset/paper2arm-task-challenge-aa714625-3216da71@1` 因环境缺少 SDK Vouch session 而未能下载；本轮效果只来自明确标注的自备合成图，不声称运行过公开案例。合成图包含 ASCII、中文实际字体、希腊字母、上下标、透明对象、0.30/1.80 pt 线宽和一个已知 32×24 RGB 位图。

最终完整回归实际执行 31 次：11 次预期成功、20 次预期失败，测试断言无失败，输入配置和作图脚本哈希在回归前后不变。核心正向结果包括：

- RGB TIFF：180×120 mm、300 DPI、2126×1417 px、LZW，独立 Pillow 回读一致。
- CMYK TIFF：160×110 mm、200 DPI、1260×866 px、PackBits；RGBA TIFF 的 alpha 极值为 0–255。
- PDF：单页 510.236220×340.157480 pt，独立读取有 790 个路径操作和 81 个文本操作，三个 CID TrueType 字体均嵌入，Poppler 渲染成功。
- EPS：HiResBoundingBox 为 0 0 510.236220 340.157480 pt，三个 Type 3 字体资源、303 个 `glyphshow`，Ghostscript 解析和实际渲染成功。

真实故障注入覆盖错误 DPI/尺寸/模式/压缩、文件名缺失、PDF 内容伪装为 EPS、损坏/空文件、缺字/裁切、意外栅格化、PDF 字体未嵌入、低分辨率位图放大、未知配置、导入失败、超时、外部工具缺失、不可写目录、不同 cwd、带空格及非 ASCII 路径和重复执行。反例均产生 `all_pass=false` 或明确进程失败；正常路径用例未被粗暴拒绝。

主 Agent 和独立只读子 Agent 均查看了最终 TIFF/PDF/EPS 预览。审查曾实际发现 Type 42 EPS 中文不显示、EPS alpha 被后端忽略、CMYK 轻微裁切及未知测量单项误通过；均在修复后重跑。最终只读复核确认 CMYK 左缘无裁切、EPS 303 个 `glyphshow` 与报告一致、未知证据反例为失败。

本轮实际使用 Matplotlib 3.10.9、Pillow 12.2.0、pypdf 6.10.2、Ghostscript 10.02.1 和 Poppler 24.02.0；未运行 Acrobat 或 Illustrator，不声称 Adobe 兼容验证，也未获得平台分数。EPS 复杂透明层、脱离源 Figure 的插值识别和隐藏案例中的未知合同字段仍是限制，必须保持失败或视觉复核结论，不能自动推定通过。
