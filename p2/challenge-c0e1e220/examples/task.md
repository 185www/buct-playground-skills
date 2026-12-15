# 明确标注的最小合成示例

比较 treatment 与 control 的强度均值。主要分析采用独立两组、双侧 Welch t 框架，方向为 treatment − control，报告原尺度均值差及 95% CI、Hedges g、样本量和排除记录。`strength_mpa` 的单位是 MPa；record_id 只是导出行标识，不是重复测量 ID。完全相同的 R06 行用于演示默认保留和可追溯报告，80 MPa 是合法极端值而非自动删除依据。缺失强度不能当作 0。

本例不是 UCI 数据、正式案例、白板或预置正式答案。
