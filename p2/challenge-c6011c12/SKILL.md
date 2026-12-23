---
name: "series-figure-asset-style"
description: "Use when /input/case.json and task.md ask to unify, extend, or replace a series of scientific figures by reusing specified assets and one confirmed visual style while preserving original objects, layout, labels, numbers, units, and arrow relationships, calling a real image generate/edit tool, and delivering editable SVG/PNG, reusable asset-map/style configurations, and result.json. Do not use for caption or manuscript writing, data analysis without figure editing, a one-off illustration with no series or asset contract, or inventing scientific mechanisms absent from the inputs."
---

# Series scientific figures: preserve content, reuse assets and style

Deliver actual files, not drawing advice. The current `/input/case.json`, `/input/task.md`, and its `output_contract` override every example and default here.

## Start here

Hard constraints:

1. Build the scientific denominator from `/input` only, before any generation; never transcribe it from generated pixels.
2. Use an asset by declared identity and hash; visual similarity never authorizes substitution.
3. A real `generate_image` call plus its actual output hash is the only valid generation evidence; deterministic SVG composition is never generation.
4. Preserve every node, edge, orientation, label, number, unit, and condition-to-node binding; a closed `output_contract` accepts no extra fields.
5. Finish only after opening every final PNG and the series contact sheet; if no real tool exists, record `blocked/untested` instead of claiming completion.

Shortest executable path (saves a partial intake before any model call):

```bash
S=/skills/weekly-skill; W=/app/work; O=/app/output
mkdir -p "$W" "$O"
python3 "$S/scripts/serieskit.py" scan --input-dir /input --work "$W"
```

Pass when `$W/input-files.json` and `$W/case-snapshot.json` exist and `case_id` is found. Fail when the input lacks `case.json` or `task.md`: stop and report the missing input; do not invent a case. Read [references/schemas.md](references/schemas.md) and [references/review.md](references/review.md) before editing.

## 1. Lock the scientific denominator

1. Read `/input/case.json`, `/input/task.md`, every figure, object description, asset, and reference; check `environment/resources.yaml` and the exposed image-tool/renderer schemas.
2. Run the scan command above; read `$W/case-snapshot.json` and locate the single `output_contract`.
3. View the originals; write `$W/science-inventory.json` per [references/schemas.md](references/schemas.md). Lock node IDs, object identities and counts, specified `asset_id` and use counts, edge endpoints/directions, layout axis/orientation, every label/number/unit, condition-to-node associations, and immutable panels, legends, scale bars, or annotations. Include existing, replaced, and added figures in one denominator.

Pass: every figure has objects, edges, texts, orientation, outputs, requires, and source hashes; contract fields are exactly transcribed.
Fail: conflicting case text vs pixels -> record the conflict and do not guess; unreadable figure -> mark untested and stop dependent claims.

## 2. Confirm asset mapping and series style

1. Write `$W/asset-map.json` with stable `asset_id`, source path and SHA-256, semantic object/stage, variant, provenance, and generation record IDs.
2. Write `$W/style.json` from explicit case/reference rules: semantic object rendering, icons, colors, line/dash/width, arrow, font family/size/weight, background, panels, legends. Reference style wins over taste; "top-journal style" is not a requirement unless the case states it.
3. Copy final assets to `$O/assets/`, set relative `delivered_path`, and copy both configurations to `$O/asset-map.json` and `$O/style.json` (or case-specified paths).

Pass: same semantic/stage maps to the same `asset_id` across figures; new/replaced figures use the same `style_id`; delivered configs equal the validated sources.
Fail: look-alike asset or stale style -> stop and resolve from the case/reference before rendering.

## 3. Really generate or edit every figure

1. Inspect the exposed tool. Save the exact prompt under `$W/prompts/`, call the real `generate_image` agent tool with `file_path` and necessary `reference_images` within its actual limit, and save the raw output under `$W/generated/`.
2. Write `$W/generation-records/gen-<figure>-r<round>.json` from the observed call, then append it:

   ```bash
   python3 "$S/scripts/serieskit.py" record --record "$W/generation-records/gen-f01-r1.json" --log "$W/generation-log.jsonl"
   ```

   Pass: exits 0 and the log contains a `success` record whose output exists. Fail: do not write a success record before an output exists; keep failed calls and retry transient concurrency errors sequentially.
3. Produce one usable version of every figure before refinement; revise only reproducible content, asset, text, clipping, or style defects. A polished candidate that adds instruments, mirrors layout, or corrupts labels is rejected or locally repaired, with the reason recorded. Conserve 64 requests, 900 s, and 16,384 tokens per response.

If no real generate/edit tool exists: mark generation `blocked/untested` in `$W/status.json` and handoff, continue only independent mapping/SVG work, and omit `--require-generation` only for that explicitly partial check.

## 4. Compose editable SVG and render PNG

1. Write one `$W/figure-specs/FIGURE_ID.json` per inventory figure with locked nodes, bounds, edges, exact labels, `style_id`, and real generation record IDs.
2. Render each figure:

   ```bash
   python3 "$S/scripts/serieskit.py" render \
     --spec "$W/figure-specs/F01.json" --assets "$W/asset-map.json" --style "$W/style.json" \
     --output-svg "$O/figures/F01.svg" --output-png "$O/figures/F01.png" \
     --render-record "$W/render-records/F01.json"
   ```

   `render` is deterministic composition, **not image generation**.
   Pass: exits 0; PNG dimensions equal the canvas; the render record exists; the SVG contains real `<text>`, vector `<polyline>` connectors, and identifiable node groups.
   Fail: no renderer -> install CairoSVG or use `rsvg-convert`/Inkscape; ImageMagick only after a Unicode/arrow smoke test; if still impossible, mark rendering partial/blocked.

## 5. Verify science, style reuse, and render provenance

```bash
python3 "$S/scripts/serieskit.py" check \
  --inventory "$W/science-inventory.json" --assets "$W/asset-map.json" --style "$W/style.json" \
  --spec-dir "$W/figure-specs" --output-dir "$O" \
  --generation-log "$W/generation-log.jsonl" --require-generation \
  --render-record-dir "$W/render-records" \
  --report "$W/validation-report.json"
```

Pass: exit 0 and `$W/validation-report.json` has `"ok": true` and no errors; warnings about embedded raster assets are expected and must be disclosed. Fail: exit 1 -> read `errors`, fix the inventory/spec/source (never hand-edit the delivered SVG to silence it), rerender, and rerun; stale spec/SVG/PNG -> rerun `render`; exit 2 -> fix the command or path. The checker covers node sets/counts, asset bindings and usage, edge direction/geometry, exact text and condition binding, series style on labels/edges/background/arrow/editable shapes, embedded asset hashes, delivered files, generation records, and render-record hashes. It cannot establish that generated pixels contain no extra equipment.

## 6. Result contract, contact sheet, and visual review

1. Write `$O/result.json` with the exact `case_id` and contract fields; a closed contract gets no extra field. Validate:

   ```bash
   python3 "$S/scripts/serieskit.py" validate-result \
     --case /input/case.json --result "$O/result.json" \
     --schema "$W/result-contract.json" --report "$W/result-validation.json"
   ```

   Omit `--schema` only when the case `output_contract` is directly supported JSON Schema. Pass: exit 0 and `"ok": true`. Fail: move forbidden/extra fields to `$W` process files; fix `x-output-file` paths to existing absolute files.
2. Build the review sheet and open it:

   ```bash
   python3 "$S/scripts/serieskit.py" contact-sheet \
     --inventory "$W/science-inventory.json" --output-dir "$O" --output "$W/series-contact-sheet.png"
   ```

   Pass: exit 0 and the PNG exists. Fail: missing delivered PNG -> go back to step 4.
3. Open every original beside its final PNG, then the full contact sheet. Record per-figure objects/assets/topology/orientation/text/rendering/editability and per-series drawing/icon/palette/line/font checks in `$W/visual-review.md` (table in [references/review.md](references/review.md)). Any concrete defect gets a minimal fix and reruns of steps 4–6.

## 常见失败与处理

| 症状 | 原因 | 处理 |
|---|---|---|
| `object/node omission or addition`, `layout orientation changed`, `source changed` | spec 由生成图而非原图转录，或模型/基线发生漂移 | 重看原图修正 inventory/spec，重新渲染并重跑 check；不得放宽 inventory |
| `asset generation record not found`, `generated source hash mismatch`, `no real generate/edit record linked` | 记录未追加、输出被覆盖或引用了不存在的记录 | 用真实输出与哈希重新运行 `record`；不要手写哈希或假记录 |
| `render record spec/SVG/PNG hash mismatch` | 渲染后改了 spec/SVG/PNG，交付物已过期 | 重新执行 `render` 再跑 check；不要手改 render record |
| `file not found`, `delivered asset missing`, `missing reusable configuration artifact` | 路径用错或未复制到 `$O` | 使用运行时绝对路径，复制资产与 `asset-map.json`/`style.json` 到 `$O` |
| `no SVG renderer` 或 PNG 缺字/箭头异常 | 缺 CairoSVG，或直接回退 ImageMagick | 安装 CairoSVG 或用 rsvg-convert/Inkscape；ImageMagick 仅在 Unicode/箭头冒烟测试后使用 |
| `bitmap wrapper is not an editable SVG` | 只发了一张包在 SVG 里的位图 | 用 `render` 生成真实 `<text>`、矢量连线与节点组；位图嵌入须披露 |
| `forbidden additional property` 或 result 校验失败 | 闭合合同多了 status/sources 等字段 | 删除额外字段，把过程状态放 `$W` 文件 |
| `HTTP 429` 或工具瞬时失败 | 并发限流或工具异常 | 顺序重试并保留失败记录；仍无真实工具则标 blocked/untested |
| 目检发现新增设备、错字、遮挡或风格漂移 | 模型像素漂移或陈旧像素 | 拒绝或局部修复（mask + 矢量覆盖），重渲染并重跑步骤 4–6 |

## 收尾检查清单

- [ ] `science-inventory.json` 在生成前从输入转录，覆盖所有已有/替换/新增图。
- [ ] 每幅图的 spec 都绑定真实 `generation_record_ids`（除非已明确标记 generation blocked）。
- [ ] `check --require-generation --render-record-dir` 退出码 0，报告 `errors` 为空。
- [ ] SVG 的标签/连线/节点组是可编辑元素；嵌入位图与限制已披露。
- [ ] `validate-result` 退出码 0，`case_id` 与 `output_contract` 精确匹配，闭合合同无额外字段。
- [ ] `$O/asset-map.json`、`$O/style.json` 与验证源一致，最终资产已复制且 SHA-256 匹配。
- [ ] 已实际打开每幅原图、最终 PNG 和系列联系表，并写入 `visual-review.md`。
- [ ] 没有占位符、原图直接复制、缺图或未执行的生成/审查声明。

检查通过只说明上述规则通过，不等于科学正确；非目标设备的漂移只能靠原图对照和联系表目检发现。

## 不要做

- 不要用“看起来相似”的素材替换指定资产，也不要因美观交换样品、合并相似节点或翻转布局。
- 不要在真实输出存在前写 `success` 生成记录，不要把确定性 `render` 说成模型生图。
- 不要用位图 SVG 包装冒充可编辑 SVG，也不要用 `check` 通过替代目检。
- 不要在闭合 `result.json` 里加 `status`、`sources`、`uncertainty`、`change_records`。
- 不要在没有生图能力时声称已完成生成、审查或结果闭合。
