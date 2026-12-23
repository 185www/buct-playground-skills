# 最小调用示例（仅为接口示意）

`storyboard.example.json` 与 `source-coverage.example.json` 展示字段结构，不包含真实论文、正式案例或可用科学结论。其中的全零 SHA-256、引文、布局名和 case_id 都是**必须替换的占位符**，因此这些文件不应原样通过验证，也不应被当作预制答案。示例仅演示 core 采用与 selective 暂缓，不指定实际论文应覆盖的项目。

## 示例输入

- 实际 `/input/case.json`：听众、4 分钟、4 页、目标软件、output_contract。
- 实际论文 `paper/example.pdf`。
- 含 `Title and Content` 布局及标题/正文 placeholder 的实际 starting deck。
- 根据该论文独立填写的 evidence ledger、`source-coverage.json` 和带逐页采用/暂缓决策的 storyboard；storyboard 以实际 SHA-256 绑定独立清单。

## 调用方式

先按 `references/runtime-and-validation.md` 执行 `inspect` 与 `inspect-deck`，再运行：

```bash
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
  --pptx /app/output/presentation.pptx \
  --work /app/work --output /app/output
```

完成逐页审查后运行 `audit`；当前 audit 无 errors 后运行 `stage-output` 复制已审计清单并生成路径骨架，补入真实 `uncertainty`/`change_records` 后运行 `finalize` 和 `validate-result --final`。

## 示意输出（不是已生成的正式案例结果）

- `/app/output/presentation.pptx`：4 页、可编辑标题/要点/讲稿，继承实际模板。
- `/app/output/evidence-map.json`：逐项证据定位、独立覆盖分母和逐页采用/暂缓记录。
- `/app/output/source-coverage.snapshot.json`：独立原文覆盖清单快照。
- `/app/output/speaker-notes.md`：与页面分离的讲稿。
- `/app/output/presentation.pdf` 和 4 张实际 PNG。
- `/app/output/render-version-record.json`：真实引擎、命令、退出码和哈希。
- `/app/output/result.json`：按实际 output_contract 投影，记录状态和限制。

如果实际布局、引文、hash 或 placeholder 不匹配，应修正输入映射或报告具体阻塞，不得用默认模板或虚构论文内容让示例“通过”。
