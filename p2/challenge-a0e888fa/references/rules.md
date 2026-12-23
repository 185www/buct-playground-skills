# 规则接口与科学语义

本资源定义脚本实际支持的规则。任何规则均须来自当前案例的字典、workorder，或带原始来源定位的 Agent 转录；示例值仅属于 `examples/minimal/` 的合成材料。

## 1. 规则优先级与文件

1. 当前 `case.json` 中的 `output_contract` 决定 `result.json` 字段。
2. 当前 workorder 决定表、主键、保留顺序、目标表示与处理动作。
3. 数据字典及独立 `qc_rules`/`unit_rules` 提供字段语义、单位、缺失码与 QC 约束；workorder 中的重叠条款优先于字典。
4. `/app/work/agent_rules.json` 只补充原本不可机器读取的规则，不覆盖已有不同条款。必须有 `source_locator`；冲突写入 `review_required.json` 并阻止 success。
5. 不读取或等待 `quality-gold.md`，不依据文件名推断科学答案。

JSON、JSONL、CSV、TSV、XLSX 可作为数据表。字典/workorder 可为 JSON、YAML、CSV、TSV 或 XLSX；Markdown 等说明由 Agent 按 `run` 生成的 `agent_rules.skeleton.json` 转录为 `agent_rules.json`。YAML 需要 PyYAML，XLSX 需要 openpyxl；其余路径仅使用 Python 标准库。机器规则可用 `rules`、`data_dictionary`、`dictionary`、`cleaning_workorder`、`workorder` 嵌套包装；`fields`、`columns`、`metrics` 的字典或列表形式都会合并规范化。`rule_ref`/`$ref` 引用必须绑定到实际字段或 `rule_definitions`，否则 `rule_preflight.json` 明确为 failed，不能标 success。

## 2. 表与字段

最小 workorder：

```json
{
  "table": "data.csv",
  "missing_output": "NA",
  "primary_key": ["sample_id", "batch_id"],
  "fields": {"value": {"target_unit": "mg/L"}}
}
```

也可用 `tables` 列表逐表设置 `path`、`name`、`encoding`、`delimiter`、`rules`。顶层 `encoding`/`delimiter` 是读取声明，不是编码猜测。自动识别支持 UTF-8/UTF-8 BOM、带 BOM 的 UTF-16、GB18030 和 cp1252；旧编码自动选择使用连续高位字节启发式，所有尝试进入 provenance。对不典型混合编码应显式声明，不应依赖启发式。

字段规则放在 `fields`、`columns` 或 `metrics` 中。支持 `type: decimal|integer|date|datetime|string`，以及 `trim`、`normalize.case`、`text_map`/`encoding_map`。文本映射逐项保留原值、映射和来源；不执行通用乱码“修复”。

## 3. 缺失与无效值

```json
{
  "fields": {
    "value": {
      "type": "decimal",
      "missing_tokens": {
        "ND": "below_detection_limit",
        "-999": "invalid_source",
        "": "entry_missing",
        "NA": "not_measured"
      }
    }
  }
}
```

规范类别为 `not_measured`、`below_detection_limit`、`entry_missing`、`invalid_source`、`not_applicable`、`unclassified_missing`。也识别文档中常见同义拼写并归一到这些类别。空单元格默认是 `entry_missing`；`ND`、`-999` 等没有显式映射时保留原值并请求审查，不能因字段已有其他缺失映射而被改判为无效数值。真实数值 0 从不进入缺失计数。

缺失或无效源值只得到 `missing_output`（默认 `NA`）、类别、原因和审计，不计算均值，不插补，不以前值/后值填充。数值型 `missing_output`（如 `0`）与真实测量数值存在歧义：若实际嵌入记录合同允许 `null`，脚本改用显式 `null`，在 `missingness.csv` 和 change 记录中保留类别，并记录该表示调整；若合同不允许 `null`，则拒绝该表示，保留原值或待审转换值，写入 `rule_conflict` 并阻止 success。CSV 中 JSON `null` 对应空单元格，只有嵌入记录键和 missingness 明细共同构成完整缺失语义。无效化不代表删除原值：原始文本始终保留在 `raw_records.jsonl`、逐记录审计和 change 记录中。

## 4. 数值、单位与日期

```json
{
  "fields": {
    "value": {
      "type": "decimal",
      "unit_column": "value_unit",
      "target_unit": "mg/L",
      "conversions": [
        {"from_unit": "ug/L", "to_unit": "mg/L", "factor": "0.001", "offset": "0", "dimension": "mass/volume"}
      ]
    }
  }
}
```

数值以十进制解析，禁止 NaN/Infinity。JSON 规则、JSON 数据表和 `result_overrides.json` 的小数直接解析为 Decimal；YAML 浮点标签也从原始标量构造 Decimal，禁止先形成二进制 float。JSON 数字输出仍为数字而非加引号字符串，序列化遇到未转换的二进制 float 会明确失败。换算执行 `(source_value * factor) + offset`，记录原始数值文本、源/目标单位、量纲、方向、因子、偏移和公式。算术使用足够精度的精确十进制路径；反向换算只在倒数及偏移可有限精确表示时执行。mg/L、μg/mL、µg/mL 等等价单位先规范微符号，再核对质量/体积量纲和精确比例。已知 SI 关系与显式因子不一致时拒绝换算。ppm 等依赖密度或物种的定义不做自动换算。声明 `target_unit` 而源单位缺失时保留原值并转 partial。

日期必须声明 `input_formats` 和 `output_format`；`ISO8601` 可显式使用。不猜测 `01/02/03`，不自行添加或转换时区，不自行规定有效位。XLSX 原生时间对象先记录为带单元格位置的 ISO 序列化 warning，再按字段规则处理。XLSX 数字单元格由 openpyxl 暴露为 IEEE double；读取器在进入 Decimal 前转成最短往返十进制文本，并在 warning 中记录转换单元格数，避免 Python 二进制 float 进入算术或 JSON 序列化。独立 verifier 在 openpyxl 可用时按相同规范化回读 XLSX 源单元格。

## 5. QC 与异常

```json
{
  "fields": {
    "value": {
      "type": "decimal",
      "qc": {"minimum": 0, "maximum": 1000, "soft_maximum": 100, "action": "flag_keep"}
    }
  }
}
```

硬边界为 `minimum/maximum`（或 `min/max`、`valid_range`），软诊断为 `soft_minimum/soft_maximum`。软越界一律 `flag_keep`，不得仅因统计位置删除真实观测。硬边界的明确动作支持：

- `flag_keep`：保留并标记；
- `review`：保留并产生未决审查；
- `invalid`/`mark_invalid`：该字段规范化为缺失表示，类别 `invalid_source`，不填补；
- `exclude`：按明确硬 QC 规则排除整条记录，保留排除原因和原始记录。

不得把上述硬规则语义套到软离群候选。独立 QC JSON 可采用 `{"qc_rules": {"value": {"maximum": 1000}}}`。

## 6. 重复与冲突

```json
{
  "primary_key": ["sample_id", "batch_id"],
  "duplicates": {
    "exact": "keep_first",
    "conflict": "review",
    "keep_order": [{"field": "_source_row", "order": "asc"}]
  },
  "near_duplicates": {"keys": ["sample_id"], "protected": ["batch_id", "timestamp"]}
}
```

`exact`/`conflict` 支持 `keep_first`、`keep`、`keep_ordered` 或 `review`。保留顺序支持字段名及 `_source_row`、`_source_path`，方向为 `asc`/`desc`；默认源记录顺序升序。精确重复比较包含清洗语义和缺失类别，而非只比较统一后的 `NA`。任何缺失、无效或未决主键分量都禁止自动排除。

`near_duplicates` 只生成审查候选；受保护批次、时间或其他来源语义不同则保留分离。近似相同不构成身份同一性证据。输出每组保留/排除对照。

需要 Agent 裁决时，在 `/app/work/decisions.json` 写：

```json
{
  "duplicates": [
    {
      "group_id": "DUP00001",
      "action": "keep_separate",
      "reason": "Actual workorder/source reason",
      "source_locator": "workorder.md lines 12-15"
    }
  ]
}
```

`action: keep` 还须给 `keep_record_id`。缺失/无效主键只允许 `keep_separate`，不能借人工补丁自动排除。修改规则或裁决后应完整重跑 `run`。

## 7. 非机器可读规则与任务特有合同字段

`agent_rules.json` 形式：

```json
{
  "source_locator": "workorder.md lines 3-18",
  "rules": {
    "table": "data.csv",
    "fields": {"value": {"type": "decimal", "target_unit": "mg/L"}}
  }
}
```

任务特有的统计、描述或可视化字段若出现在实际 `output_contract`，由 Agent 根据当前材料计算，并将结果写入 `/app/work/result_overrides.json`。合同支持 `properties`、直接字段字典、`fields` 字典/列表包装以及顶层字段列表；列表项用 `name`（或 `field`/`key`）、`schema`、`required` 表达。投影始终保持闭合键集、required、嵌套 required/type/additionalProperties 和原始 `case_id`。

`default` 和 `const` 不会自动生成分析结果；只有真实确定值或当前案例的显式 override 可以填值。不得覆盖 `case_id`、status、sources、uncertainty、change records、清洗记录或质量报告等确定字段；不得增加合同外字段。本 Skill 不把聚合表描述包装成总体推断或假设检验。

非数值 override 可直接写字段映射。**所有非核心数值（包括对象/数组内嵌套数值）必须使用 `values` + `evidence` 包装，孤立字面数值会被拒绝。** `recompute_path` 指向 `/app/output` 内独立 JSON 文件及 JSON Pointer；`code_path` 指向同目录非空 `.py` 或 `.sql` 实际复算代码。二者不能指向 `result.json` 或证据文件自身。标量省略 `value_path`；嵌套数值用 `bindings` 和相对该字段的 JSON Pointer：

```json
{
  "values": {"source_row_count": 11, "summary": {"value": 1.25}},
  "evidence": {
    "source_row_count": {"recompute_path": "analysis.json#/count", "code_path": "analysis.py"},
    "summary": {"bindings": [{"value_path": "/value", "recompute_path": "analysis.json#/summary_value", "code_path": "analysis.py"}]}
  }
}
```

清洗器和 verifier 都检查代码文件存在并重新读取独立 JSON 指针、比较精确数值；缺代码、自指或指针值不一致均不能 success。为避免执行任意代理代码，verifier 不重新运行该代码，代码语义仍须由 Agent 实际执行并保留运行依据；这项限制不构成任意分析正确性的证明。数值分析代码和来源说明应保存到 `/app/output`。
