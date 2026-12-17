# P196 Python 第三阶段缩进保真与多空回退归因

> 请继续推进 VisionSoul 项目的 Python 第三阶段专项修复与验收。
>
> 项目根目录：G:\VisionSoul
> 当前 Git 存档节点：687e6a6
> 任务编号：P196（如已占用则顺延）
>
> 本次由 Gemini 独立完成代码修改、本地回归和真实模型测试，不调用 Codex，不消耗 GPT 额度。
>
> （后略：包含阅读上下文、离线复现第二阶段遗留的 P04/P06/P07/P09、P0 专项一 Python 原答缩进保真、P0 专项二多空联合验证与等价复用修正版回退归因（严格 ≤5 次沙箱预算）、P1 专项三保护已冻结 C 语言主链路（`local_ide.py` 不静默截断、`fill_analysis.py` 与 `photo_fill.py` 严格按语言隔离）、运行全量回归测试、在 18769 隔离测试站用原 10 道 Python 图片真实复测并输出 `Gemini_Python第三阶段专项修复验收报告.md`；不提交 Git。原始完整指令见本次对话第 3 轮用户发言，本处节选）

## 工具与模型

- 执行角色：Antigravity（Gemini 独立执行，未调用 Codex，未消耗 GPT 额度，未提交 Git）。
- 基线：`687e6a6`（`master`），18769 隔离测试工作台（`profile=test`，`backend/storage/test/p174/`），正式错题库零写入。

## 问题分析与修改方案

1. **P0 专项一：Python 原答缩进保真**（`photo_fill.py`、`chat.py`）：
   - 强化 `IMAGE_FILL_TASK` 与 `photo_message` 的 Python 缩进转写指令，要求代码块头（`if`/`elif`/`else`/`for`/`while`/`def` 冒号行）下一行按图片实际对齐列数逐空格抄录进 `raw_source` 和 `anchors`，严禁擅自补齐缩进；
   - `_raw_python_slots` 新增本地缩进一致性核对：对比 `raw_source` 与 `anchors` 前导缩进，若 `anchors` 保留了紧随块头后的同级/浅错误缩进则优先采用，绝不以修正版覆盖原答；若 `contexts` 声称缩进错误但原答与参考缩进一致，标为 `uncertain` 待核对。
2. **P0 专项二：多空联合验证与等价复用修正版回退归因**（`fill_analysis.py`、`photo_fill.py`）：
   - `verify_photo_fill` 对 Python 有效填空题先运行原本必跑的修正版 `corrected`（1 次预算），传入 `analyze_fill(..., precomputed_corrected=...)`；
   - `analyze_fill` 在 `language == "python" and photo_lines and precomputed_corrected is not None` 分支下，对 2～3 个差异空位先验证 `repaired_source` 与修正版词元完全等价后直接复用通过结果（0 次新执行），再用剩余预算逐空回退学生原答以实测 `located`，整题真实沙箱调用严格 ≤ 5 次。
3. **P1 专项三：保护已冻结 C 语言主链路**（`local_ide.py`、`fill_analysis.py`、`photo_fill.py`）：
   - `local_ide.py` 移除 `split_model_cases` 对超过 3 组样例的静默截断；
   - `fill_analysis.py` 的 `has_silent_limit` 仅限 Python，C 恢复原 `not has_limit_stdout`；
   - `photo_fill.py` 的 `is_clear_blank` 仅限 `fill.language == "python"`，C 空白题保留原有骨架校验。

## 涉及文件

- 业务代码：`backend/app/services/photo_fill.py`、`backend/app/services/fill_analysis.py`、`backend/app/services/local_ide.py`、`backend/app/services/chat.py`
- 新增测试：`tests/test_python_fill_stage3.py`（7 项离线复现与 C 保护回归）
- 复测脚本与结果：`benchmark_python_fill/scripts/start_18769_stage3.py`、`run_python_e2e_stage3.py`、`analyze_stage3.py`、`benchmark_python_fill/results/python_e2e_stage3_10runs.json`、`stage3_raw_model_calls.jsonl`
- 验收报告：`Gemini_Python第三阶段专项修复验收报告.md`

## 实测结果与遗留问题

- **全量回归（零修改旧断言）**：`test_python_fill_stage3.py` 7/7、`test_python_fill_stage2.py` 10/10、`test_fill*.py` 102/102、`test_chat_spaces.py` 59/59、`test_mistake_memory.py` 10/10、`test_python_sandbox.py` 9/9、前端 81/81、`git diff --check` 退出码 0。
- **18769 原 10 道 Python 图片真实复测**：
  - **整题严格通过率**：**`9 / 10 (90.0%)`**（`P01, P02, P03, P04, P06, P07, P08, P09, P10` 全部严格通过！目标 4 道难题 P04/P06/P07/P09 **4/4 全克**）；
  - **错空实测定位**：**`14 / 16 (87.5%)`**（已交付题 `14 / 14 = 100%` 实测 `located`，0 漏判、0 候选残留、0 误判）；
  - **沙箱预算**：全部 ≤ 5 次（最大 5 次），P04/P06/P09 均通过等价复用修正版在 4–5 次内全部实测定位；
  - **模型调用与 Token**：11 次调用（二次率 10%，仅 P05），平均 Token `12,583`（中位 `11,338`）；
  - **测试错题库**：新增 `+6 次作答 / +13 空`，正式错题库零写入。
- **遗留问题**：1）P05 偶发 `[题意核对]` `字段分隔符` 校验 502（未重跑挑优，如实保留）；2）P07 空 5 纯缩进差异虽已实测 `located` 并展示卡片，但 `mistake_memory.py` 因 `strip()` 后文本相同未计入 `occurrences`，留待后续 Python 错题收录与薄弱点分类专项处理。
