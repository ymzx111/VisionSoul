# VisionSoul C 填空题全量回归任务

基线：`master` 上的 `benchmark_c_fill/` 是 40 题、120 组模拟作答的离线题库。Codex 已修复 C 题多空共享输出行时的归因：参考组合先通过，再逐空退回原答；仅退回后实测失败的空标为“已定位”，总沙箱预算仍是 5 次。请在当前工作区继续，保留已有未提交修改。

## 请执行

1. 在 `G:\VisionSoul` 运行：
   ```powershell
   .\.venv\Scripts\python.exe benchmark_c_fill\run_offline_benchmark.py
   ```
   对比交接报告的旧基线：整题严格通过 `45/120`、错空定位 `89/240`、正确空误判 `0/360`。记录新分子/分母、A/B/C 三组结果、未通过的题号与原因。不要只报百分比。
2. 运行相关回归：
   ```powershell
   .\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_fill*.py" -q
   .\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_mistake_memory.py" -q
   ```
   若测试有失败，先区分旧断言与真实回归；不要为了抬高通过率修改题目标准答案或判分口径。
3. 随机抽查至少 3 组 B/C 多空题，核对每个 `located` 都有对应的“参考组合通过 → 单空回退失败”沙箱证据；核对 `candidate`、`unverified` 没被硬判。检查每组 `runs_count <= 5`、0 次模型调用、测试库与正式库隔离。

## 边界与交付

- 此任务是**离线模板与模拟识图返回**验收，不得把结果称为真实在线图片识别准确率。当前真实图片低细节首读、按需高清复核流程保持原样。
- 不调用 DeepSeek 或其他在线识图接口；若后续要测在线图片，请另列真实样本、调用次数与成本再执行。
- 输出一个简短报告：命令与退出码、前后指标、失败题号及可复现步骤、是否动到正式错题库。把结果交回 Codex 处理真实缺陷。
