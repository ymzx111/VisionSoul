# VisionSoul C 填空归因修复后复测

请在 `G:\VisionSoul` 当前工作区执行**只读验收与报告**，保留所有未提交修改，不改业务代码、标准答案、测试断言或正式错题库。本轮不用 GPT/Codex，也不调用 DeepSeek；这是离线代码归因回归，不能算真实图片识读准确率。

## 背景

上一轮 40 题、120 组离线结果为：整题严格通过 107/120，错空精确定位 227/240，正确空误判 0/360。之后修复了 3 个填空回归失败：多行输出恢复原有逐行定位；两个图片讲解模拟测试改为按实际组装代码返回结果。Codex 只抽查 2 题 6 组和定向用例，尚未对**这次修复后的版本**重跑全量。

## 请执行并记录退出码

```powershell
cd G:\VisionSoul
.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_fill*.py" -q
.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_mistake_memory.py" -q
.\.venv\Scripts\python.exe benchmark_c_fill\run_offline_benchmark.py
```

特别检查：之前失败的 `test_all_entries_preserve_independent_line_probes`、`test_photo_advice_distinguishes_corrected_result_from_counterfactual_probe` 两个测试方法（后者含两个子用例）必须通过；120 组每组沙箱试跑不超过 5 次；正确空误判保持 0；13 个仍缺独立证据的候选不能为提高分数而硬判。

## 交回报告

用简短表格写明：3 条命令的通过/失败和测试数；整题、错空定位、正确空误判的**分子/分母**；若与 107/120、227/240、0/360 不同，列出具体作答编号与原因。核实正式错题库未写入。请仅交报告，先不要扩大修复或运行在线识图。若测试失败，把失败日志和复现命令交回 Codex。
