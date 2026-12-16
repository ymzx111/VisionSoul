# P195 Python 第二阶段骨架与交付专项修复

> 请继续 VisionSoul 项目的 Python 第二阶段专项修复。
>
> GPT 已经独立复查了你提交的 Python 第一阶段摸底报告、
> 原始实验数据、服务器错误日志及实际业务代码。
>
> 当前确认 Python 代码生成、语言识别、WASI 沙箱和整题讲解
> 已有可复用基础，主要阻塞问题集中在 Python 填空题骨架、
> 原答提取和交付链路。
>
> 本次仅进行 Python 第二阶段修复，不扩大无关修改范围。
>
> （后略：包含核查 GPT 独立复查指出的 P02/P03 片段对齐、P04/P05/P07/P10 `raw_source` 忽略、P09 首用例输出+次用例超限及粒度错位、`deep_diagnose.py` 签名修正；P0 实现 Python 专属原码解析与原答/参考粒度对齐；P1 修复 P08 空白题识别与 P01/P06 502 交付中断；先补离线回归测试并跑通全部后端/前端回归；重启 18769 用原 10 道 Python 图片真实复测并输出 `Gemini_Python第二阶段骨架修复验收报告.md`；暂不提交 Git。原始完整指令见本次对话第 2 轮用户发言，本处节选）

## 工具与模型

- 执行角色：Antigravity（Gemini 独立执行，未调用 Codex，未提交 Git，未推送远程）。
- 基线：`6565623`（`master`），18769 隔离测试工作台（`profile=test`，`backend/storage/test/p174/`），正式错题库零写入。

## 问题分析与修改方案

1. **P0 — Python 专属 `raw_source` 解析与原答/参考粒度对齐**（`backend/app/services/photo_fill.py`）：
   - 放开 `parse_photo_fill` 对 Python `raw_source` 的支持，新增 `_raw_python_slots`、`_python_line_tokens`（优先 `tokenize`，语法错回退正则）、`_wrap_python_ref`、`_is_python_blank_placeholder`（严格区分空白下划线与合法 `pass`），跳过字符串/f-string 内部并保护 `//` 整除运算符；
   - `_recover_end_labels` 增加 Python 行尾片段/冒号差异安全整行提升（解决 P02 ①、P03 ⑤）；
   - 新增 `_align_python_statements` 统一行内片段原答与整行参考粒度，并支持缩进差异复现；
   - `_same_solution` 归一化 Python 尾换行，消除 `(NEWLINE, '\n') != (NEWLINE, '')` 假冲突。
2. **P0 — P09 超限单空对照修复**（`backend/app/services/fill_analysis.py`）：
   - 将 `has_limit_stdout` 修正为 `has_silent_limit`（存在无输出超限用例即触发 `limit_probes`，不再被前置正常输出用例阻断）。
3. **P1 — 空白填空题识别与 502 交付中断修复**（`photo_fill.py`、`local_ide.py`、`source_files.py`、`chat.py`）：
   - 明确空白题（`not fill.answers and not fill.uncertain`）在 `skeleton_problem` 与 `extract_photo_fill` 不再误报「原答转写待核对」或触发二次调用；
   - `local_ide.py` 兼容 `{"cases": [...]}` 并强化缺输入自测样例重试提示；`source_files.py` 扩展 `SAMPLE_EVIDENCE` 兼容带图号/题图前缀；`chat.py` 将 `visionsoul-cases` 提示扩展到 Python `input()` 完整题与填空题。
4. **测试诊断脚本修复**：修正 `benchmark_python_fill/scripts/deep_diagnose.py` 中 `extract_photo_fill(txt)` 签名。

## 涉及文件

- 业务代码：`backend/app/services/photo_fill.py`、`backend/app/services/fill_analysis.py`、`backend/app/services/local_ide.py`、`backend/app/services/source_files.py`、`backend/app/services/chat.py`
- 新增测试：`tests/test_python_fill_stage2.py`（10 项离线回归）
- 复测与报告：`benchmark_python_fill/scripts/start_18769_stage2.py`、`run_python_e2e_stage2.py`、`analyze_stage2.py`、`deep_diagnose.py`、`benchmark_python_fill/results/python_e2e_stage2_10runs.json`、`stage2_raw_model_calls.jsonl`、`Gemini_Python第二阶段骨架修复验收报告.md`

## 实测结果与遗留问题

- **全量离线回归**：`test_python_fill_stage2.py` 10/10、`test_fill*.py` 102/102、`test_chat_spaces.py` 59/59、`test_mistake_memory.py` 10/10、`test_python_sandbox.py` 9/9、前端 81/81、`git diff --check` 退出码 0。
- **18769 原 10 道 Python 图片真实复测（每题 1 次，无重试挑优）**：
  - HTTP 交付 `10/10`（第一阶段 `8/10`）、Python 识别 `10/10`、填空骨架还原 `9/9`（第一阶段 `1/9`）、有作答原答进入 WASI 沙箱 `8/8`（第一阶段 `1/8`）、原答语义还原 `39/40`、修正版沙箱通过 `10/10`（第一阶段 `7/10`）；
  - 错空实测定位 `9/16`（56.2%）、总召回 `15/16`（93.8%）、已验证正确空误判 `0/24`、测试错题库精准收录 `6 题 / 9 空`（全为 `language="python"` 且 0 误收）；
  - 整题严格通过率从 `0/10` 提升至 **`6/10`**（P01, P02, P03, P05, P08, P10）；
  - 总模型调用 `11` 次（二次率 `10%`），平均 Token `12,461`（较第一阶段下降 `14.7%`）。
- **遗留问题（留待 Python 第三阶段）**：P04/P06/P09 多空耦合归因（需将参考组合回退扩展到 Python）、P07 空 5 黑底双图缩进被模型提前补齐、以及 `mistake_stats.py` / `python_result_window.py` 的 `//` 误当注释与 Python 薄弱点细分类；桌面原生 Tkinter 五页签目视交互待人工抽查。
