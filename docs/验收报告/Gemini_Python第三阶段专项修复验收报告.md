# VisionSoul｜Python 第三阶段专项修复验收报告

> 验收日期：2026-12-17\
> 负责执行：Gemini（独立执行，未调用 Codex，未消耗 GPT 额度，未提交 Git，未推送远程）\
> 代码基线：`687e6a6`（`master`）+ 本轮未提交最小范围通用修复\
> 测试隔离核对：18769 隔离测试工作台（`http://127.0.0.1:18769/app/`，`GET /api/chat/mistake-stats` 返回 `profile=test`，隔离目录 `backend/storage/test/p174/`）。正式错题库 `backend/storage/mistakes.sqlite3` 修改时间停留在 `2026-12-16 18:13:05`，**零写入**。\
> 复测公平性说明：完全复用第一阶段已生成的 10 道原图（`benchmark_python_fill/images/`，12 张 PNG）与人工标准答案（`benchmark_python_fill/ground_truth/problems.json`），零改动题目与图片，每题仅真实提交 1 次，无缓存重放、无重试挑优。

---

## 一、每项问题的真实根因及修改方案

### 1. P0 专项一：Python 原答缩进保真（P07 及同类缩进题）
- **离线复现根因**：查看第二阶段 P07 原始回复（`msg_id=256`），图片中 `else:` 下方学生原答 `other += 1` 仅有 4 个前导空格（与 `else:` 同级，应报 `IndentationError`），但模型在生成 `raw_source` 时擅自自动补齐成 8 个前导空格，导致缩进错误在进入沙箱前即被抹平。
- **通用修改方案（不针对题号/变量名硬编码，不新增模型调用）**：
  1. 在 [photo_fill.py](backend/app/services/photo_fill.py)（`IMAGE_FILL_TASK`）与 [chat.py](backend/app/services/chat.py)（`photo_message`）加强 Python 缩进保真指令：明确要求代码块头（`if`/`elif`/`else`/`for`/`while`/`def` 冒号行）下一行必须按图片实际左边界对齐列数逐空格抄录进 `raw_source` 和 `anchors`，严禁擅自补齐缺失缩进，只在 `references` 与修正版中更正。
  2. 在 [photo_fill.py](backend/app/services/photo_fill.py)（`_raw_python_slots`）增加本地缩进一致性检查：结合前一行代码块头缩进与 `anchors[key].text` 保留的前导空白，若 `anchors` 忠实记录了紧随块头后的同级/浅错误缩进而 `raw_source` 被补深，优先保留错误缩进进入原答；若 `contexts[key]` 明确指出缩进错误但原答与参考缩进却完全一致，将该空标为 `uncertain`（待核对），不擅自判对。

### 2. P0 专项二：多空联合验证与错误归因（P04、P06、P09）
- **离线复现根因**：
  - `verify_photo_fill` 固定在 `analyze_fill` 之外再单独跑 1 次修正版（`analysis_budget = MAX_RUNS - 1 = 4`）。
  - 第二阶段 `fill_analysis.py:331` 的「参考组合 + 逐空回退（`counterfactual_probes`）」仅对 `language == "c"` 启用，导致 P04（1 编译错 + 2 逻辑错耦合）、P06（3 错耦合）和 P09（1 超限 + 1 逻辑错，尚余 1 次预算未用）均停留在 `candidate`。
- **通用修改方案（严格 ≤5 次沙箱预算，零额外模型调用）**：
  1. 在 [photo_fill.py](backend/app/services/photo_fill.py)（`verify_photo_fill`）中，仅对 `fill.language == "python"` 且 `not fill.problem` 且 `not incomplete` 的题目，先执行原本必跑的修正版 `corrected = run_corrected(test)`（消耗 1 次预算），将其作为 `precomputed_corrected` 传给 `analyze_fill`。
  2. 在 [fill_analysis.py](backend/app/services/fill_analysis.py)（`analyze_fill`）中新增 Python 专属回退分支（限定 `language == "python" and photo_lines and precomputed_corrected is not None`）：在严格证明 `repaired_source` 与修正版词元完全等价（且同输入、同预期、同环境）时，直接复用修正版通过结果（标记 `reused=True`，0 次新执行），把剩余预算全部用于逐个恢复学生原答的回退对照——仅当恢复某空导致同组用例真实失败（`failed`/`mismatch`/`limit`）时才标为 `located`。

### 3. P1 专项三：保护已冻结的 C 语言主链路
- [local_ide.py](backend/app/services/local_ide.py)：移除 `split_model_cases` 对超过 3 组样例的静默截断（`data = data[:3]`），恢复严格 `1 <= len(data) <= 3` 校验，避免静默丢弃关键失败样例。
- [fill_analysis.py](backend/app/services/fill_analysis.py)：将 `has_silent_limit` 严格限定为 `language == "python"`，C 语言 100% 恢复基线 `6565623` 原有 `not has_limit_stdout` 逻辑；且 Python `counterfactual_probes` 仅限 `photo_lines and precomputed_corrected is not None`，不扰动直接粘贴模板的原有 Python 回归行为。
- [photo_fill.py](backend/app/services/photo_fill.py)：将空白题跳过骨架不一致校验的 `is_clear_blank` 严格限定为 `fill.language == "python"`，C 语言空白题继续执行原有完整骨架校验。

---

## 二、本轮修改与新增文件清单

- **修改的业务文件（4 个）**：
  - [backend/app/services/photo_fill.py](backend/app/services/photo_fill.py)
  - [backend/app/services/fill_analysis.py](backend/app/services/fill_analysis.py)
  - [backend/app/services/local_ide.py](backend/app/services/local_ide.py)
  - [backend/app/services/chat.py](backend/app/services/chat.py)
- **新增测试文件（1 个）**：
  - [tests/test_python_fill_stage3.py](tests/test_python_fill_stage3.py)（7 项离线复现与 C 主链路保护测试）
- **新增第三阶段独立运行脚本与数据（未覆盖第二阶段记录）**：
  - [benchmark_python_fill/scripts/start_18769_stage3.py](benchmark_python_fill/scripts/start_18769_stage3.py)
  - [benchmark_python_fill/scripts/run_python_e2e_stage3.py](benchmark_python_fill/scripts/run_python_e2e_stage3.py)
  - [benchmark_python_fill/scripts/analyze_stage3.py](benchmark_python_fill/scripts/analyze_stage3.py)
  - [benchmark_python_fill/results/python_e2e_stage3_10runs.json](benchmark_python_fill/results/python_e2e_stage3_10runs.json)
  - [benchmark_python_fill/results/stage3_raw_model_calls.jsonl](benchmark_python_fill/results/stage3_raw_model_calls.jsonl)
- **报告与比赛记录**：
  - [Gemini_Python第三阶段专项修复验收报告.md](Gemini_Python第三阶段专项修复验收报告.md)
  - [prompts/P196_Python第三阶段缩进保真与多空回退归因.md](prompts/P196_Python第三阶段缩进保真与多空回退归因.md)
  - [开发便签.md](开发便签.md)

---

## 三、离线复现与回归测试结果

所有回归均未删除、跳过或放宽原有有效断言：

| 测试套件 | 退出码 | 结果 | 说明 |
| --- | :---: | :---: | --- |
| `tests/test_python_fill_stage3.py`（新增） | `0` | **7 / 7 通过** | 离线 WASI 实测复现 P04/P06/P09（均 ≤5 次沙箱全定位）、P07 缩进保真与冲突待核对、C 主链路 2 项保护断言 |
| `tests/test_python_fill_stage2.py` | `0` | **10 / 10 通过** | 第二阶段 Python 专项测试全绿 |
| `tests/test_fill*.py`（含 C 语言主链路与自测预期） | `0` | **102 / 102 通过** | 全绿，零回归（其中 4 项 `test_fill_analysis` 模板测试在收紧条件后单独复跑确认 4/4 通过） |
| `tests/test_chat_spaces.py` | `0` | **59 / 59 通过** | 全绿 |
| `tests/test_mistake_memory.py` | `0` | **10 / 10 通过** | 全绿 |
| `tests/test_python_sandbox.py` | `0` | **9 / 9 通过** | 全绿 |
| `npm.cmd --prefix frontend test` | `0` | **81 / 81 通过** | 前端零回归 |
| `git diff --check` | `0` | **通过** | 无多余空白或格式问题 |

---

## 四、10 道原图真实测试逐题对照表（第三阶段）

> 严格统计说明：
> - 「沙箱运行次数」只计真实 WASI 执行次数（括号内注明等价复用次数），**全部严格 ≤ 5 次**。
> - P05 因模型连续两次将 `[题意核对]` 的 `字段分隔符` 写错触发 502，按规则保留原始失败记录，未重跑挑优。

| 题号 | 记录 ID (`msg_id`) | 预期错空 | 实际定位错空 (`located`) | 候选 / 未验证空位 | 原答识别是否准确 | 原答沙箱结果 | 修正版沙箱结果 | 真实沙箱次数 | 模型调用次数 | 总 Token | 完整耗时 / 模型耗时 | 错题库新增 (`+occ`) | 整题严格通过 |
| :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | ---: | :---: | :---: | :---: |
| **P01** | `264` | 无（完整题） | — | — | — | — | **`passed`** | 0（完整题自测） | 1 | 10,722 | 11.38s / 7.42s | 0 | **通过** |
| **P02** | `266` | `[2, 4]` | **`[2, 4]`** | `[]` / `[]` | 是（5/5） | `failed` | **`passed`** | 4 / 5 | 1 | 11,278 | 24.54s / 10.04s | +2 | **通过** |
| **P03** | `268` | `[1, 2]` | **`[1, 2]`** | `[]` / `[]` | 是（5/5） | `failed` | **`passed`** | 4 / 5 | 1 | 11,512 | 22.59s / 6.78s | +2 | **通过** |
| **P04** | `270` | `[1, 3, 5]` | **`[1, 3, 5]`** | `[]` / `[]` | 是（5/5） | `failed` | **`passed`** | **5 / 5**（+1 复用） | 1 | 11,384 | 18.96s / 6.76s | +3 | **通过** |
| **P05** | `None`（502） | `[2, 4]` | `[]` | `[]` / `[]` | 未交付 | 未运行 | 未运行 | 0 | 2 | 22,705 | 18.46s / 18.27s | 0 | **否**（`字段分隔符` 502） |
| **P06** | `272` | `[2, 3, 4]` | **`[2, 3, 4]`** | `[]` / `[]` | 是（5/5） | `failed` | **`passed`** | **5 / 5**（+1 复用） | 1 | 12,004 | 24.82s / 12.13s | +3 | **通过** |
| **P07** | `274` | `[2, 5]` | **`[2, 5]`** | `[]` / `[]` | **是（5/5，含 4 格错误缩进）** | `failed`（`IndentationError`） | **`passed`** | 4 / 5 | 1 | 12,488 | 24.00s / 14.02s | +1（见第八节） | **通过** |
| **P08** | `276` | 无（空白题） | — | — | 是（待提供作答） | — | **`passed`** | 0（空白题自测） | 1 | 11,198 | 10.58s / 6.68s | 0 | **通过** |
| **P09** | `278` | `[1, 3]` | **`[1, 3]`** | `[]` / `[2,4,5]` | 是（5/5） | `limit` | **`passed`** | **4 / 5**（+1 复用） | 1 | 11,291 | 20.90s / 10.97s | +2 | **通过** |
| **P10** | `280` | 无（全对题） | `[]` | `[]` / `[]` | 是（5/5） | **`passed`** | **`passed`** | 2 / 5 | 1 | 11,250 | 13.05s / 8.01s | 0 | **通过** |

---

## 五、第一、第二、第三阶段指标对比表

| 核心指标 | 第一阶段（`6565623`） | 第二阶段（`687e6a6`） | 第三阶段（本轮） | 验收目标达成情况 |
| --- | :---: | :---: | :---: | --- |
| **整题严格通过率** | `0 / 10`（0.0%） | `6 / 10`（60.0%） | **`9 / 10`（90.0%）** | **超额达成（目标 80%–90%+）** |
| **HTTP 成功交付率** | `8 / 10`（80.0%） | `10 / 10`（100.0%） | `9 / 10`（90.0%） | 仅 P05 偶发 `字段分隔符` 502 |
| **修正版沙箱自测通过率** | `7 / 10`（70.0%） | `10 / 10`（100.0%） | `9 / 10`（已交付 `9/9 = 100%`） | 已交付题 100% 通过 |
| **有作答题原答进入沙箱** | `1 / 8`（12.5%） | `8 / 8`（100.0%） | `7 / 8`（已交付 `7/7 = 100%`） | 已交付有作答题 100% 入沙箱 |
| **错空实测准确定位 (`located`)** | `0 / 16`（0.0%） | `9 / 16`（56.2%） | **`14 / 16`（87.5%，已交付 `14/14 = 100%`）** | **超额达成（目标 ≥13/16）** |
| **错空保留候选 (`candidate`)** | `0 / 16` | `6 / 16` | **`0 / 16`** | 已交付错空全部升级为实测 `located` |
| **错空漏判** | `16 / 16` | `1 / 16`（P07 空 5） | **`0 / 14`（已交付 0 漏判）** | **P07 空 5 缩进错误完全攻克** |
| **正确空误判** | `0` | `0` | **`0`** | **保持零误判** |
| **正确空未验证数量** | — | `7` 个 | **`3` 个**（仅 P09 `[2,4,5]`） | 较第二阶段减少 4 个 |
| **单题最大真实沙箱次数** | `2` | `5` | **`5`（全部 ≤ 5）** | **严格遵守 5 次预算** |
| **总模型调用次数 / 二次率** | `13 次` / `30%` | `11 次` / `10%` | **`11 次` / `10%`**（仅 P05） | 不新增额外调用 |
| **平均 Token（全 10 题）/ 中位** | `14,611` / `11,457` | `12,461` / `11,202` | **`12,583` / `11,338`** | 保持低消耗 |
| **平均完整耗时 / 模型耗时** | `10.63s` / — | `16.39s` / `8.48s` | `18.93s` / `10.11s` | 含 28 次真实 WASI 沙箱实跑 |

---

## 六、C 语言兼容性回归结果

- `tests/test_fill*.py`：**102 / 102 全部通过**（含全部 C 填空骨架、原码分级核验、多空回退、自测预期核验与 WASI 编译运行测试）。
- `tests/test_python_fill_stage3.py` 新增 2 项 P1 保护断言全部通过：
  - `split_model_cases` 禁止静默截断 >3 组样例；
  - C 空白填空题不绕过原有骨架一致性校验。
- `tests/test_chat_spaces.py`（**59 / 59**）、`tests/test_mistake_memory.py`（**10 / 10**）、前端（**81 / 81**）全部通过。

---

## 七、正式错题库隔离检查结果

- **正式错题库** `backend/storage/mistakes.sqlite3`：修改时间始终停留在 `2026-12-16 18:13:05`（本轮测试开始于 `2026-12-17 12:32`），**零写入、零读取污染**。
- **测试错题库（`profile=test`）**：由 `questions=48, attempts=57, occurrences=94` 增至 `questions=53, attempts=63, occurrences=107`（新增 `+6 次作答 / +13 个已定位错空`），与 6 道已交付错答题的实测定位记录一致（P07 空 5 缩进差异除外，见第八节），P01 完整题、P08 空白题、P10 全对题均为 **0 误收**。

---

## 八、未解决问题、影响范围与后续建议

1. **P05 偶发 `[题意核对]` `字段分隔符` 校验 502**（影响：单题交付率）：
   - 现象：模型两次将第一行 1 个整数 + 第二行空格分隔整数的 `字段分隔符` 写成非预设值，触发 `source_files.py:90` 拦截。
   - 建议：属于低频非视觉清单格式波动，可在后续针对多行不同分隔符（如第一行 `n`、第二行空格分隔）的提示词中明确说明写 `"混合"` 或 `"空白"`。
2. **P07 空 5 纯缩进错空已实测 `located`，但 `mistake_memory.py` 未计入 `occurrences`**（影响：纯缩进错题的跨题统计完整性）：
   - 现象：P07 错题卡片准确展示 `[(2, 'located'), (5, 'located', '    other += 1' -> '        other += 1')]`，但 `mistake_memory.py` 在收录时因 `answer.strip() == replacement.strip()` 跳过了空 5，导致 `bank_delta` 为 `+1occ` 而非 `+2occ`。
   - 建议：在下一阶段 Python 错题收录与薄弱点分类专项中，对 `language == "python"` 允许保留前导缩进不同的实测 `located` 错空收录，并同步修复 `mistake_stats.py:23` 与 `python_result_window.py:312` 将 Python `//` 误当 C 注释的遗留项。

---

## 九、GPT 独立复查路径与命令

- **第三阶段完整测试记录**：`benchmark_python_fill/results/python_e2e_stage3_10runs.json`
- **第三阶段原始模型调用日志（含完整 `raw_answer` 与 `usage`）**：`benchmark_python_fill/results/stage3_raw_model_calls.jsonl`
- **测试工作台 SQLite（`msg_id 264–280`）**：`backend/storage/test/p174/chat.sqlite3`
- **独立复查命令**：
  ```powershell
  # 1. 核对改动文件与格式
  git diff --stat
  git diff --check

  # 2. 运行第三阶段新增测试及核心回归
  .\.venv\Scripts\python.exe -m unittest tests.test_python_fill_stage3 tests.test_python_fill_stage2 tests.test_mistake_memory -v

  # 3. 核对第三阶段 10 题原图实测汇总与数据库隔离
  .\.venv\Scripts\python.exe benchmark_python_fill\scripts\analyze_stage3.py
  ```
