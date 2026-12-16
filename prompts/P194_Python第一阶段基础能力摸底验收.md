# P194 Python 第一阶段基础能力摸底验收

> 请继续 VisionSoul 项目的开发工作。
>
> 当前 C 语言图片识别与错题讲解主链路已经完成阶段性
> 验收并冻结，Git 基线为 6565623。
>
> 现在正式进入 Python 第一阶段基础能力摸底验收。
>
> 本轮只进行测试、数据收集与问题分析，暂时禁止修改
> 任何业务代码、Prompt 规则及正式配置。
>
> （后略：详细包含自拟 10 道 Python 基础题 P01–P10、覆盖 10 类 Python 特有错误、生成 4 白底单图 + 3 黑底单图 + 2 上下拆分双图 + 1 小字浅标号截图至 `benchmark_python_fill/`、在 18769 隔离测试工作台执行 10 题真实端到端测试、核对五个沙箱页签与个人错题库、生成 `Gemini_Python第一阶段基础摸底验收报告.md` 并等待 GPT 独立复查；原始完整指令见本次对话第 1 轮用户发言，本处节选）

## 工具与执行说明

- 执行角色与模型：Antigravity（Gemini 独立执行，未调用 Codex）。
- 代码基线：`6565623`（`master`）。本轮未修改任何业务代码、Prompt 规则、正式配置或旧测试断言，未提交 Git。
- 隔离环境：18769 隔离测试工作台（`.cache/P174-server.py`，`GET /api/chat/mistake-stats` 返回 `profile=test`，存储目录 `backend/storage/test/p174/`）；正式错题库 `backend/storage/mistakes.sqlite3` 零写入（mtime 保持 `2026-12-16 18:13:05`）。

## 实验构建与基准验证

1. 在 `benchmark_python_fill/scripts/build_dataset.py` 构造 10 道 Python 基础题（P01 完整题；P02–P07、P09 共 7 道错答填空题覆盖 10 类 Python 特有错误；P08 空白填空题；P10 全对填空题），通过本地 Python WASI 沙箱实测确认 10/10 标准答案 `passed`、7/7 错答题均触发预期错误（`failed`/`mismatch`/`limit`）、全对题 P10 原答 `passed`，固化至 `benchmark_python_fill/ground_truth/problems.json`。
2. 通过 `benchmark_python_fill/scripts/render_images.py` 渲染 12 张模拟真实 IDE/网页代码块 PNG 截图（4 白底单图、3 黑底单图、2 双图、1 小字浅标号）至 `benchmark_python_fill/images/`，不含任何正误标注与答案泄露。

## 端到端实测结果与核心发现

通过 `benchmark_python_fill/scripts/run_python_e2e.py` 带本地浏览器 `Origin: http://127.0.0.1:18769` 头向 18769 逐题真实提交 1 次（共 10 次任务提交、13 次模型调用，二次调用率 30%）：

- **交付与底层复用**：8/10 返回 HTTP 200（P01 因缺自测样例 502，P06 因题意核对清单 502）；已交付 8/8 均正确识别为 Python（`.py`）、拉起 Python IDLE 与桌面 `python_result_window.py`、生成四段整题讲解；修正版 WASI 沙箱通过 `7/10`（已交付 `7/8`，P07 因模型错算 `'Z9 z'` 空格数为 2 致 `mismatch`）；抽查 `/api/chat/sandbox-runs` 手动试跑 `4/4` 通过。
- **填空主链路 P0 级瓶颈**：
  1. `backend/app/services/photo_fill.py:1215` 写死 `raw = data.get("raw_source") if language == "c" else None`，导致 6/8 道有作答 Python 填空题（P02–P05, P07, P10）骨架被丢弃并报 `UNREADABLE`。
  2. 唯一避开该问题进入原答与修正版双跑的 P09，因 Python 缺少行尾整行提取及 `fill_analysis.py:331` 多空/超限逐空对照仅限 `language == "c"`，5 空全部标 `unverified`。
  3. P08 空白题未识别为未作答状态，触发二次调用并报 `原答转写待核对`。
  4. 静态核查确认 `mistake_stats.py:23` 与 `python_result_window.py:312` 会把 Python 整除运算符 `//` 误当 C 注释处理。
- **严格统计口径**：错空实测定位率 `0/16`，正确空误判 `0/24`，测试错题库新增收录 `0` 条（无误收），整题严格通过率 **`0/10`**。
- **未验证项如实标注**：桌面原生 Tkinter 窗口内五个页签的目视渲染与鼠标点击交互未通过自动化 GUI 验证，需人工目视抽查。

## 新增文件（均位于独立测试目录与根目录报告，无业务代码改动）

- `benchmark_python_fill/ground_truth/problems.json`
- `benchmark_python_fill/images/`（12 张模拟真实截图 PNG）
- `benchmark_python_fill/scripts/build_dataset.py`、`render_images.py`、`run_python_e2e.py`、`analyze_results.py`、`deep_diagnose.py`、`compute_metrics.py`
- `benchmark_python_fill/results/python_e2e_10runs.json`、`deep_diagnosis.json`
- `Gemini_Python第一阶段基础摸底验收报告.md`
- `prompts/P194_Python第一阶段基础能力摸底验收.md`
