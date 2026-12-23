# 好任务

学术 PPT 模板适配的难点不是换配色，而是在固定页数、听众和讲解时长下，同时保持真实母版继承、科学内容、可编辑对象和逐页证据。默认新 PPT、只修前几页、整页截图或自动缩字都会破坏这一任务。当前 Skill 面向“既有源稿 + 指定 PPTX/POTX 模板 + 科研材料”的全册适配，直接处理 OOXML 关系、缺槽回退、图表比例、特殊部件、动态结果合同和真实渲染验收。

# 好作品

## 调用与输出

安装后由 Agent 读取 `SKILL.md`，按 `references/interface.md` 调用：

1. `inspect` 盘点源稿/目标模板、页面对象、继承链和依赖基线。
2. `run --skip-render` 立即在 `/app/output/result.json` 保存动态合同的 early partial，并形成全部页面的可编辑版本。
3. Agent 阅读实际论文/备注，补齐 `adaptation_plan.json` 的页级证据、layout/槽位映射、冻结页数/听众/非均匀时长和偏差；缺省只生成可回读的源 slide/shape 证据，不编造论文定位。
4. `run --engine libreoffice` 从目标模板包重新生成唯一 `final.pptx`，导出 `final.pdf` 与全页 PNG，并回读实际证据和时间。真实缺陷最多触发 `--repair-round 1` 一轮修复。
5. 实际查看全部 PNG，填写逐页 `visual-review.json`，用 `audit` 重新打开当前 PPTX/PDF/PNG、证据和页级时间并闭合状态；UNO 仅在预算余量做副本专项。

`examples/minimal.md` 与 `minimal-plan.json` 是明确标注的合成接口示例，不是正式案例或预制答案。核心适配只依赖 Python 3.10+ 标准库；渲染依赖 LibreOffice 与 Poppler。

## 方法要点

- 终稿从目标模板 OOXML 包创建；每页重接目标 layout，并核对 layout/master/theme 与目标模板的字节哈希。
- 清理无说明的源文字字体和绝对 RGB 覆盖，保留上下标、粗斜体、公式与主题继承；显式字号作为可审计的版式决定，默认标题/正文/表格不低于 24/16/12 pt。
- 每槽一个对象；自动和显式 layout 均先检查 placeholder 类型、槽位重叠与页面边界。目标缺槽时使用已有兼容 layout 或保留独立可编辑形状，按目标单元格独立等比/重排而非源组共同缩放，并记录偏差。
- 页级证据实际重开 PPTX/PDF/文本来源核对；非均匀 `page_time_seconds` 必须逐页覆盖且与总秒数一致，错误定位和时间不一致阻止 complete。
- 普通图片保持源显示比例和裁切；原生图表、工作簿、SmartArt、OLE、媒体、备注、动画及关系递归复制。
- 普通依赖按字节对账，slide 允许语义重写，`.rels` 按 Id/Type/Target 语义对账；当前包重新检查内容、关系可达性、页数和旧渲染哈希。
- `result.json` 含准确 `case_id` 和原合同字段，不添加闭合合同之外的键；额外诊断放独立过程文件。

# 好效果

## 端到端与反向验证

开发测试使用明确标注的 8 页合成科学源稿和真实目标 master/layout/theme，覆盖封面、长标题、方法、多图并列、原生图表及 XLSX、7×5 表格、单 body 槽回退、结论、上下标、OMML、备注、section 和空 timing 容器。

实测结果：

- 8 页 PPTX、8 页 PDF 和 8 张 PNG 均由同一当前终稿产生；主 Agent 与独立只读 Agent 均逐页检查，无未检查页、结构错误或视觉阻断。
- 8 页真实继承目标 layout/master/theme；源文本、数值、单位、图号、备注、公式、section、图表、表格和 XLSX 均守恒。
- 17/17 项负向/回退测试通过，覆盖母版未继承、源硬编码、漏尾页、越界/过小字、图片拉伸、错误裁切、错图号、整页栅格化、工作簿/公式/动画丢失、错误页数、听众/时长不匹配、源文件覆盖和旧 PDF。
- 仅修改测试目标 theme 的 `accent1` 后，第 5 页原生图表和第 6 页表格的实际 PNG 随之变化；不存在的主题字体能被实际回退检查捕获。
- 干净目录复跑与主运行的 PPTX SHA-256 相同，8 张 PNG 逐张一致。PDF 元数据由导出器控制，每次以新哈希和 manifest 绑定，不要求跨次同哈希。

R2 又通过 17/17 旧回归和 28/28 项 layout/证据/时间/闭合变异测试。两种不同尺寸/槽位模板均用 720 秒非均匀计划完成 8 页 PPTX/PDF/PNG，最终证据、时间和合同审计均为 complete。冻结旧版与 R2 的无预置 layout/storyboard 确定性 CLI 配对采用同一 Python/LibreOffice 和 900 秒外部硬计时；随机顺序匿名页面评审为 R2 10 胜、0 负、6 tie。该评审由同一执行 Agent 完成，不是独立第二模型；模型 fresh-context 和请求数在本 delegated 会话不可得，不能据此宣称完整模型 A/B 或平台增益。

R3 在 R2 上增加重开审计门禁：每页必须保留可行的 `layout_geometry_check`，当前终稿实际使用的 layout 重新检查槽位重叠/边界，PPTX 页级证据定位必须含实际 slide/shape/部件/单元格锚点，`/app/output` 只允许唯一 `final.pptx`。R3 通过 17/17 新正例与错误注入负例、17/17 旧合同回归；R2 原有 28/28 定向回归与 17/17 旧回归也重新实跑通过；R3 全流程重新渲染 8 页 wide 合成稿得到 `errors=[]`、8/8 证据和 720 秒非均匀时间回读，视觉未逐页检查时保持 partial。

## 同输入配对实测

另由两个子 Agent 在相同源稿、模板和 LibreOffice 版本下比较“不读取 Skill”与“读取 Skill”。双方均完成 8 页真实继承和可编辑输出，全部源文本对象均保留。无 Skill 输出有 37 处直接字体、15 处新增页脚/页码的 8.5 pt 小字及新增文本序列差异；读取 Skill 的输出在同一严格审计下为 0 errors/0 warnings。该结果支持格式清理和可核验性差异，不被解释为科学内容丢失或视觉优越性。

两方总耗时约 14 分 44 秒与 15 分 52 秒，附加验证范围不同，不能据此宣称效率增益。该配对不是平台白板，不预测正式得分。

## 边界

- 正式三案例、其源稿/模板和 `environment/resources.yaml` 未提供；本地合成测试不能替代平台结果。
- LibreOffice UNO 已实际修改原生图表并重开/渲染，但其 `storeAsURL` 测试副本丢失内嵌 XLSX；唯一终稿不经该另存且原 XLSX 字节保留。UNO 专项不是 R2 默认闭合步骤，有损副本不能作为唯一终稿。
- 未实测 Microsoft PowerPoint 往返、实际动画播放或不同操作系统的不变版式。合成源稿不含 SmartArt/OLE，只有其通用依赖/关系处理得到测试，实际编辑兼容性未验证。
- 技术结构检查不替代科学内容审查；当前视觉结论仅绑定实际检查的 LibreOffice PDF/PNG。
