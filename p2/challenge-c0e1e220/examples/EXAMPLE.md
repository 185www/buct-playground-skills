# 最小合成调用示例（非正式案例）

`minimal.csv`、`case.json`、`task.md`、`analysis-plan.json` 和 `narrative.json` 均为人工构造的最小示例，不含 UCI 正式数据、组织方答案或白板。示例故意包含一个缺失强度、一组完全相同导出记录和一个合法极端值。

设 `$S` 为 Skill 安装目录。把 `examples/` 中上述五个输入文件复制到一个临时输入目录，并将 plan 放到工作目录后，运行：

```bash
python3 "$S/scripts/stat_workflow.py" inspect \
  --input "$EXAMPLE_INPUT" --work "$EXAMPLE_WORK" --output "$EXAMPLE_OUTPUT"
python3 "$S/scripts/stat_workflow.py" run \
  --input "$EXAMPLE_INPUT" --work "$EXAMPLE_WORK" --output "$EXAMPLE_OUTPUT" \
  --plan "$EXAMPLE_WORK/analysis-plan.json"
python3 "$S/scripts/stat_workflow.py" finalize \
  --input "$EXAMPLE_INPUT" --work "$EXAMPLE_WORK" --output "$EXAMPLE_OUTPUT" \
  --narrative "$EXAMPLE_INPUT/narrative.json"
python3 "$S/scripts/stat_workflow.py" validate \
  --input "$EXAMPLE_INPUT" --output "$EXAMPLE_OUTPUT"
```

开发环境对这份**合成示例**的实际一次运行得到：13 个原始行、12 个纳入行、1 个因缺失结局排除的行；control 有效 $n=7$，treatment 有效 $n=5$。完全重复记录默认保留，80 MPa 极端值未被自动删除。treatment−control 的均值差为 -11.5714286 MPa，Welch 95% CI [-37.7749929, 14.6321357]，$t=-1.0782921$、$df=6.0522701$、$p=0.3219923$，Hedges $g=-0.4860581$。`validate` 返回 `valid=true`，最终状态为 `complete`。

这些数字只用于演示输出结构和复核流程，不是任何科研结论、正式案例答案或平台成绩。输出另含 `report.md`、真实 PNG、来源快照/哈希、行级 CSV、实际代码、plan 和环境版本。示例中的“complete”仅表示该合成计划已完成且合同已解析，不表示数据具有实际工程代表性。
