# 学术 PPT 生成与编辑（ppt-6ad93034）

- 竞赛版本：`ARMI:2611.000074v3`
- Skill：`evidence-led-academic-ppt`
- 公开目录：`https://github.com/185www/buct-playground-skills/tree/p2/ppt-6ad93034/p2/ppt-6ad93034/`
- 交付范围：`SKILL.md`、2 个脚本、1 个渲染 diff 脚本、接口参考和最小示例；不含测试答案、二进制、日志、轨迹、凭据或缓存。

## 好任务

本任务同时覆盖两条真实路线：依据科研材料和真实 master/layout 新建学术演示稿，以及对实际 starting deck 做局部编辑/适配。共同约束是固定听众、语言、总时长和确切页数；编辑路线还必须保持非目标页、母版、布局、备注、原生图表、SmartArt/公式/OLE 关系和嵌入对象。

任务的关键不是“能生成一个 PPTX”，而是让每次修改都能回答：指令是否被准确执行，页面主张能否回到最小充分原文，非目标对象是否保持，失败版本能否恢复，最终 PDF/PNG 是否确属所交付 PPTX。Skill 因而把逐页证据、稳定 slide/object ID、前置 hash、不可变 patch 版本和真实渲染作为同一闭环，而不是彼此分离的装饰性记录。

## 好作品

**合同优先。** `discover` 首先读取实际 case/task 并原子写出 partial `result.json`；final payload 的顶层键与原输出合同完全一致，不将附加信息混入合同字段。

**两条执行路径分开。** generate 使用真实模板槽位、主题字体/色板、原生可编辑图表和源图比例；edit/adapt 直接改目标 OOXML ZIP 部件，不通过整册重建或整页截图实现局部修改。编辑前置条件包括当前已验收 head、全 deck hash、目标 slide hash 和精确 old text；不符即退出。

**证据随版本传播。** 每页记录 source ID、源 SHA-256、精确 locator、最短充分 quote、语义锚点和备注。原生图表额外保留源定位、原始行引文、categories 和逐系列数值；原图保留派生文件 hash 与原 PDF 定位。压缩、扩写和回退均保留证据链。

**版本可拒绝、可恢复。** 每个 patch 生成不可变版本并保存前后差异；review 必须唯一覆盖每个实际 slide_id，不能只提交六个重复 pass 对象。回退创建新恢复版本并重新渲染，最终指针只指向当前已验收 head。

**交付防串版。** render 记录真实引擎、命令、退出码、耗时、PDF/PNG hash 和字体；finalize 不只读取 manifest 自述，还重新计算实际 PDF 与每张 PNG 的 SHA-256。技术 audit 与逐页视觉/科学验收保持分离。

## 好效果

最终自建回归 `final3` 使用 Konishi et al. 2018（DOI `10.1371/journal.pone.0202247`），固定英文、同行研究组、6 页、480 秒规划时长。两条路线均实际运行：

- generate→三次定向 patch 候选→拒绝过密 v003→恢复 v002 为 v004→修正 v005→final；
- 外部 starting-deck 导入后仅第 4 页正文、备注和原生图标题变更，原文件 hash 不变，其他页/母版/布局/工作簿保持。

最终 self-test PPTX SHA-256：`070e465e1c8da8dc9eb20fb586bb3bd1b9e574399c3ed87fd6e1ebb977c24ec7`；PDF SHA-256：`fda1305cc5d407966dbb6ef6e5dc1cac891636cddcdc07a0e9826728e638281c`。全部 6 页经 LibreOffice 24.2.7.2 实际渲染并直接查看，图表 cache/嵌入工作簿与证据值一致，原 Fig 1 hash 一致，无字体缺失、裁切或正文/页脚碰撞。

34/34 真实 CLI 负测通过，覆盖错页、hash/old-text 失配、未授权听众/语言/加页/重排、无证据扩写、缺 operation 证据、重复 review ID、合同外键及 PDF/PNG 篡改。另有 3 个隔离的人工伤损测试实际渲染并分别检出原生 chart 丢失、图片拉伸和缺字体。独立复核关闭证据与防误验收问题后，无保留接受该自建 final3；这不是平台得分。

一次同材料、同 starting deck、同编辑指令、同 LibreOffice 的本地配对子 Agent 比较中，无 Skill 与有 Skill 的最终 PPTX 逐字节相同，统一 DPI 后 6 页像素相同；无 Skill 结果多 11 个合同外键，有 Skill 结果为 0。因此仅观察到精确合同闭合优势，未观察到页面质量或运行时间增益。该对照基于前一修复快照；最终代码另行完成上述 full-chain、34 项负测和独立复核，最终配对复测因运行环境取消而未采用。

## 边界

当前定向编辑器不支持在无 notes body 的起始页安全新增备注，不支持定向修改原生图表数据或重建 SmartArt/公式；这些需求应保留 partial 并说明。仅实测 LibreOffice 24.2.7.2，未声明 Microsoft PowerPoint 兼容性；480 秒为规划估算而非排练测量。公开 pinned 资源因缺少 Vouch session 未能下载，未运行或声称验证正式公开案例，也未获得官方白板分。
