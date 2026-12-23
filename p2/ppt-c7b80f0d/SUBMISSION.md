# 论文转学术 PPT：证据约束的可编辑演示生成

## 好任务

论文与学术 PPT 的信息组织方式不同：论文允许读者反复回查，汇报则要求每页在有限时间内承担一个可辩护主张。实际失败常发生在转换环节——段落被直接搬上页面，图表编号、数值、模型变体或比较对象错位；模板看似保留，实际占位符和特殊部件已被替换；PDF 能导出，但图例被裁掉、字体发生变化，源文件也无法继续编辑。

本作品处理这一具体问题：从真实论文和 starting deck 生成可编辑、可讲解、可回溯证据的学术 PPT，同时保留实际 PDF/PNG 渲染和版本记录。它不替代论文精读、学术写作或科研绘图。

> **R4 本地优化状态：未提交。** R4 在 R3.1 之上只做两类可验证改动：`audit` 增加 source_crop 边缘墨迹检查（`geometry.crop_edge_content`/`geometry.crop_edge_near`），补上 R3 bad-crop 自动漏检；`ppt_foundation.py` 增加 `stage-output` 收尾助手，确定性复制已审计清单并生成 closing payload，缩短 R3.1 未跑完的 finalize 路径。科学门禁未删除。R3/R3.1 的 900 秒冷启动与盲审结论仍见候选外 `../R3_RESULTS.md` 和 `../HANDOFF_R3.md`；R4 的本地测试结果与限制见 `../R4_OPTIMIZATION.md`。

## 好作品

### 使用条件与输入

- 真实 `case.json` 和 `task.md`：听众、总时长、精确页数、目标软件、output_contract。
- 实际论文/PDF/XML，以及需要继承的 template/starting deck。
- Python 3、pypdf、lxml、Pillow；构建 PPTX 需要 python-pptx 1.0.2；实际导出需要 LibreOffice 和 Poppler。工具是否存在及其版本必须在运行时检查。

### 方法与输出

1. `inspect` 建立材料索引、全文提取和早期 contract-safe partial 结果；`inspect-deck` 保存实际 layout、placeholder 和归一化几何；`scaffold` 只生成不含科学答案的待填结构、真实来源哈希、页 ID、时长和安全 claim/body 区间。
2. Agent 独立阅读原文，先写紧凑证据清单和独立 `source-coverage.json`；`check-evidence` 在分页前检查引文、物理页/XPath、来源哈希与覆盖分母，但不替代完整 `prepare`。
3. storyboard 逐项记录 core/selective 的采用或有理由暂缓。core 定量消融必须声明指标、参照值、处理值和数据/实验条件，并在绑定内容中可见；定性消融和合法 selective 暂缓不被迫补造数值。
4. `build` 只编辑真实 starting deck 的副本，保留 master/layout/theme/notes/特殊部件；文本、表格和线性 Unicode 公式可编辑，论文区域只作局部等比裁剪，新增正文段落继承模板首段属性。
5. `export` 后由 `review-template` 生成 canonical 逐页审查结构；变化像素的页面必须重审。首轮完整 audit 在修复前执行，把科学、几何、公式、crop 边缘和审查结构问题合并到最多一轮真实修复。
6. `audit` 使用实际 PDF 的 `pdftotext -layout` 独立检查公式换行，并对每个 source_crop 测量最外 1% 边带的墨迹，贴边达到阈值时报告 `geometry.crop_edge_content` 或 `geometry.crop_edge_near`；`stage-output` 确定性复制当前审计清单并生成 closing payload，`finalize` 与 `validate-result --final` 要求当前文件、哈希、全部页面预览、修改记录和不确定性。

入口为 `SKILL.md`。详细 schema、命令、异常处理和最小占位示例分别在 `references/` 与 `assets/`。示例不含正式案例或预制科学答案。

## 已实际完成的开发验证

- 自建 Transformer fixture：8 页 PPTX/PDF/PNG、44 条常规证据、11 项独立覆盖，最终合同通过，audit 0 errors/3 warnings；第 4 页直接显示 newstest2013 dev、base 25.8、single-head 24.9 和 no checkpoint averaging。
- 独立 BERT 第二输入：6 页、26 条常规证据、20 项独立覆盖；三个 core 定量消融补齐直接行值与条件。一次页脚修复、两次导出后，最终 audit 0 errors/9 warnings，`validate-result --final` 通过。该脚本化复跑不作为 Agent 冷启动时间证据。
- R3 记录：六项 R3 oracle、37 条负例和 18 项新输入定向回归通过；真实 PDF 公式 mutation 在自报视觉全 pass 时仍检出两处 `formula.wrap`。R3 的 bad-crop 自动 audit 漏检实际架构裁切；R4 新增边缘墨迹检查在同一个真实 bad-crop crop 上检出 left 边 9.9%，有效 crop 为 0.0%，详见 `../R4_OPTIMIZATION.md`。R4 本环境缺 `python-pptx`，完整 build/export/audit 端到端回归未运行，脚本改动只做了编译与可运行子集测试。
- 本地候选通过匹配名称的结构检查：12 个 UTF-8 文本文件、无缓存或符号链接；未注册个人 Skill。

## 冷启动与盲审结论

第一轮 R3.0 配对中，baseline 首个全稿 598 秒但未在截止前完成最终合同；R3 首个全稿 601 秒、897 秒停止、final validate exit 1。随机独立盲审中双方均无 critical/major，两个既往科学 major 消失，但相对偏好 baseline；该科学结果不能抵消 R3 的合同失败。

第二轮 R3.1 配对中，baseline 首个全稿 472 秒、866 秒最终校验通过；R3.1 首个全稿 844 秒，900 秒截止时未执行 audit/finalize/final validate。随机独立盲审解盲后，baseline 为 0 critical/0 major/3 minor，R3.1 为 0 critical/3 major/2 minor。R3.1 的封面残留提示文字、S05/S06 表格可读性不足以及未完成交付合同构成新 major。

两轮模型请求数均无法由子会话接口核验，保留 `null`。本地测试不预测平台得分；当前 R3.1 不进入提交评审。既有 Attempt `163260` 不属于本轮，未对其状态作新声明。
