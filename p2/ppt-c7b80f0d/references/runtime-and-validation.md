# 运行契约、依赖与验证

## 1. 正式运行路径与预算

评测时读取真实 `/input/case.json`、`/input/task.md`、论文/PDF/XML、实际模板和 starting deck。所有中间文件写入 `/app/work`，交付文件写入 `/app/output`。不得根据文件名、领域标签或本 Skill 的示例猜测论文内容。

在 64 次模型请求、900 秒、每次响应 16384 tokens 的预算内，按以下顺序保存成果：

1. 有界阅读原文与实际模板；建立材料索引、早期 contract-safe `/app/output/result.json` 和 deck inspection，不预先重复导出 starting deck。
2. 独立阅读原文，运行 `scaffold` 保留确定字段，写紧凑的 `/app/work/evidence-ledger.md` 和独立的 `/app/work/source-coverage.json`；先运行 `check-evidence` 修正来源与覆盖，再把逐项采用/暂缓决策写入 storyboard。
3. 运行 `prepare`，保存证据映射、讲稿、storyboard 与独立清单快照；它不能被前置检查替代。
4. 编辑实际 starting deck 的副本，立即导出完整 PPTX/PDF/全部页面 PNG；目标是 600 秒前出现首个完整可评分全稿。
5. 完成内容、结构、科学、OOXML、可编辑对象、渲染和逐页视觉检查，只对真实缺陷执行最多一轮修复及受影响全稿重导出，最后 finalize 和闭合合同复核。不得为了附加审计再重复整册导出。

记录首次读取输入、首个完整全稿和最终 `result.json` 的实际时间、返工轮次和完成状态。不要等最终 PPT 完成后才第一次写结果，也不要为了装饰牺牲证据绑定、准确页数或渲染复核；超过 600/900 秒或 early partial 必须如实标记。

## 2. 依赖与实际检查

脚本不自动安装依赖，也不伪造软件状态。开始前检查实际命令和版本：

- Python 3；`pypdf`、`lxml`、Pillow。
- 构建 PPTX 时：`python-pptx==1.0.2`。
- 实际渲染与回读：LibreOffice `soffice`；Poppler `pdftoppm`、`pdfinfo`、`pdffonts`、`pdftotext`。
- 字体解析：`fc-match` 可用时检查安装/替代；不可用时记录限制。

`ppt_foundation.py` 的 PDF/XML 索引不依赖 `python-pptx`。缺少 PPT 编辑或渲染依赖时，仍保留材料索引、证据工作和 partial 结果，但不得声称已经生成或验证 PPT/PDF/PNG。

## 3. 命令序列

```bash
python3 scripts/ppt_foundation.py inspect \
  --input /input --work /app/work --output /app/output

python3 scripts/ppt_deck.py inspect-deck \
  --deck /input/deck/starting.pptx \
  --work /app/work --output /app/output

python3 scripts/ppt_deck.py scaffold \
  --case /input/case.json --input /input \
  --work /app/work --output /app/output

# 在完整分页前，对实际填写的 evidence_inventory/source_coverage 运行：
python3 scripts/ppt_deck.py check-evidence \
  --storyboard /app/work/storyboard.json \
  --case /input/case.json --input /input \
  --work /app/work --output /app/output

python3 scripts/ppt_deck.py prepare \
  --storyboard /app/work/storyboard.json \
  --case /input/case.json --input /input \
  --work /app/work --output /app/output

python3 scripts/ppt_deck.py build \
  --storyboard /app/work/storyboard.json \
  --case /input/case.json --input /input \
  --deck /input/deck/starting.pptx \
  --pptx /app/output/presentation.pptx \
  --work /app/work --output /app/output

python3 scripts/ppt_deck.py export \
  --pptx /app/output/presentation.pptx --engine soffice \
  --work /app/work --output /app/output

python3 scripts/ppt_deck.py review-template \
  --storyboard /app/work/storyboard.json \
  --work /app/work --output /app/output

# 实际打开全部 PNG 后，填写该模板的 reviewer/reviewed_at、viewed 和嵌套 checks。
# 首轮先 audit 再修复；修复导出后重跑 review-template 并重审变化页面。
python3 scripts/ppt_deck.py audit \
  --storyboard /app/work/storyboard.json \
  --case /input/case.json --input /input \
  --deck /input/deck/starting.pptx \
  --pptx /app/output/presentation.pptx \
  --pdf /app/output/presentation.pdf \
  --png-dir /app/output/presentation-png \
  --visual-review /app/work/visual-review.json \
  --work /app/work --output /app/output

# 当前 audit 无 errors 后，一次完成清单复制与 payload 路径骨架：
python3 scripts/ppt_foundation.py stage-output \
  --input /input --work /app/work --output /app/output

# 补入真实 uncertainty/change_records 后（staged payload 未覆盖时可用自己的 payload）：
python3 scripts/ppt_foundation.py finalize \
  --input /input --work /app/work --output /app/output \
  --payload /app/work/final-result-payload.staged.json

python3 scripts/ppt_foundation.py validate-result \
  --input /input --work /app/work --output /app/output --final
```

路径按实际材料替换。`build` 会再次执行 `prepare`，因此 storyboard、证据映射和讲稿来自同一次验证。任何命令非零退出都先读真实错误，不跳过失败阶段。

`stage-output` 只做确定性收尾：要求当前 work 中存在 export/audit/package 清单，要求 audit 为 partial/complete 且无 errors，逐项核对 PPTX/PDF/evidence-map/speaker-notes 与全部页面 PNG 的哈希等于当前 audit，再原子复制 `render-version-record.json`、`deck-export.json`、`deck-audit.json`、`deck-package.json`（及存在的 `visual-review.json`），并写 `work/final-result-payload.staged.json`。它不生成科学内容；`uncertainty`/`change_records` 为空时 exit 2 并列出缺项，审计失败或哈希陈旧时 exit 2 且不覆盖 output。

## 4. 输出与状态

`result.json` 的字段由当前 `case.json#/output_contract` 决定。投影是闭合的：未声明字段不会写入结果，运行诊断保留在 `/app/work/run-status.json` 和各阶段报告中。常见字段为：

- `presentation`、`pdf`、`png_previews`：实际可编辑 PPTX、真实导出 PDF 和每页 PNG。
- `evidence_map`、`speaker_notes`：逐项/逐表行证据映射、独立覆盖分母、逐页采用/暂缓与来源资产，以及与页面不重复的讲稿；`source-coverage.snapshot.json` 保留独立清单快照。
- `render_version_record`：实际导出命令、版本、退出码、哈希和预览记录。
- `sources`、`uncertainty`、`change_records`：输入哈希、限制和真实修改记录。

最终化不是只检查 JSON 类型。核心路径必须非空、位于 output 内且为实际文件；PPT/PDF/证据/讲稿和 PNG 哈希必须与当前 `deck-audit.json` 一致，预览数量必须覆盖 PDF 页数。partial 必须列出不确定性，change records 不得为空。complete 仅在当前完整审计也是 complete 时允许。

以下情况保持 partial：目标 Office 版本未由实际目标程序验证、只有 Agent 视觉审查、存在字体替代、部分原文无法提取、POTX/复杂特殊部件未通过实际兼容检查，或仍有其他明确 warning。Agent 不得把 `review_type=agent_visual` 写成人类审查。

## 5. 能力边界

- 已在实际 PPTX starting deck 上验证；POTX、VBA、OLE、SmartArt、复杂动画或其他特殊部件只有在本次构建和包审计均通过时才可声明保留，否则停止或 partial。
- 公式以可编辑线性 Unicode 文本交付，不声称生成原生 OMML 公式对象；显式操作符后断行在 `prepare` 失败，实际 PDF 自动断行由 `pdftotext -layout` 审计。
- 不生成虚构曲线、数据图表或整页截图。`source_crop` 只用于真实论文区域，禁止 `[0,0,1,1]` 整页裁剪。
- `audit` 对每个 freshly rendered source_crop 计算最外 1% 边带内的深色墨迹占比：`geometry.crop_edge_content`（任一边 ≥5%）视为可能裁掉内容，`geometry.crop_edge_near`（≥1%）要求人工确认。这是确定性启发式，只能提示裁切风险，不能证明图片完整；白底空白较多或裁到纯色边框可能产生误报，需打开实际 crop/PNG 判断。
- 扫描件、加密 PDF、无法定位的图号/表号或 bitmap-only 表格不猜测；记录缺失、失败与无法判断的区别。
- LibreOffice 的成功导出只证明该引擎和版本的实际结果，不证明 Microsoft PowerPoint 的兼容性。
